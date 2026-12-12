#include "queue.h"

/* ========================================================================= */
/* FIFO Queue Implementation                                                 */
/* ========================================================================= */

can_status_t can_fifo_init(can_fifo_queue_t *q,
                           can_frame_t     **slot_buffer,
                           size_t            capacity)
{
    if (q == NULL || slot_buffer == NULL || capacity == 0) {
        return CAN_STATUS_ERR_INVALID;
    }

    q->slots = slot_buffer;
    q->capacity = capacity;
    q->head = 0;
    q->tail = 0;
    q->count = 0;

    for (size_t i = 0; i < capacity; i++) {
        q->slots[i] = NULL;
    }

    return CAN_STATUS_OK;
}

can_status_t can_fifo_push(can_fifo_queue_t *q, can_frame_t *frame)
{
    if (q == NULL || frame == NULL || q->slots == NULL) {
        return CAN_STATUS_ERR_INVALID;
    }

    if (q->count >= q->capacity) {
        return CAN_STATUS_ERR_FULL;
    }

    q->slots[q->tail] = frame;
    q->tail = (q->tail + 1 < q->capacity) ? (q->tail + 1) : 0;
    q->count++;

    return CAN_STATUS_OK;
}

can_frame_t *can_fifo_pop(can_fifo_queue_t *q)
{
    if (q == NULL || q->slots == NULL || q->count == 0) {
        return NULL;
    }

    can_frame_t *frame = q->slots[q->head];
    q->slots[q->head] = NULL;
    q->head = (q->head + 1 < q->capacity) ? (q->head + 1) : 0;
    q->count--;

    return frame;
}

can_frame_t *can_fifo_peek(const can_fifo_queue_t *q)
{
    if (q == NULL || q->slots == NULL || q->count == 0) {
        return NULL;
    }

    return q->slots[q->head];
}

size_t can_fifo_get_count(const can_fifo_queue_t *q)
{
    return (q != NULL) ? q->count : 0;
}

size_t can_fifo_get_capacity(const can_fifo_queue_t *q)
{
    return (q != NULL) ? q->capacity : 0;
}

bool can_fifo_is_empty(const can_fifo_queue_t *q)
{
    return (q != NULL) && (q->count == 0);
}

bool can_fifo_is_full(const can_fifo_queue_t *q)
{
    return (q != NULL) && (q->count >= q->capacity);
}


/* ========================================================================= */
/* Priority Queue Implementation (Binary Min-Heap)                           */
/* ========================================================================= */

uint32_t can_frame_arb_key(const can_frame_t *frame)
{
    if (frame == NULL) {
        return UINT32_MAX;
    }

    bool eff = (frame->flags & CAN_FLAG_EXTENDED) != 0u;
    bool rtr = (frame->flags & CAN_FLAG_RTR) != 0u;
    uint32_t id = frame->can_id & (eff ? 0x1FFFFFFFu : 0x7FFu);
    uint32_t base_id = eff ? ((id >> 18) & 0x7FFu) : id;
    uint32_t key = (base_id << 21);

    if (!eff) {
        if (rtr) {
            key |= (1u << 20);
        }
    } else {
        uint32_t ext_id = id & 0x3FFFFu;
        key |= (1u << 20) | (1u << 19) | (ext_id << 1) | (rtr ? 1u : 0u);
    }

    return key;
}

int can_frame_prio_cmp(const can_frame_t *a, const can_frame_t *b)
{
    if (a == b) {
        return 0;
    }
    if (a == NULL) {
        return 1;
    }
    if (b == NULL) {
        return -1;
    }

    uint32_t ka = can_frame_arb_key(a);
    uint32_t kb = can_frame_arb_key(b);

    if (ka < kb) {
        return -1;
    }
    if (ka > kb) {
        return 1;
    }
    return 0;
}

static inline bool is_higher_priority(const can_prio_node_t *a, const can_prio_node_t *b)
{
    int cmp = can_frame_prio_cmp(a->frame, b->frame);
    if (cmp < 0) {
        return true;
    }
    if (cmp == 0) {
        /* Preserves FIFO arrival sequence on equal arbitration priority */
        return a->seq < b->seq;
    }
    return false;
}

can_status_t can_prio_init(can_prio_queue_t *q,
                           can_prio_node_t  *node_buffer,
                           size_t            capacity)
{
    if (q == NULL || node_buffer == NULL || capacity == 0) {
        return CAN_STATUS_ERR_INVALID;
    }

    q->nodes = node_buffer;
    q->capacity = capacity;
    q->count = 0;
    q->next_seq = 0;

    for (size_t i = 0; i < capacity; i++) {
        q->nodes[i].frame = NULL;
        q->nodes[i].seq = 0;
    }

    return CAN_STATUS_OK;
}

can_status_t can_prio_push_with_seq(can_prio_queue_t *q,
                                    can_frame_t     *frame,
                                    uint64_t         seq)
{
    if (q == NULL || frame == NULL || q->nodes == NULL) {
        return CAN_STATUS_ERR_INVALID;
    }

    if (q->count >= q->capacity) {
        return CAN_STATUS_ERR_FULL;
    }

    size_t idx = q->count;
    q->nodes[idx].frame = frame;
    q->nodes[idx].seq = seq;

    /* Heapify up */
    while (idx > 0) {
        size_t parent = (idx - 1) / 2;
        if (is_higher_priority(&q->nodes[idx], &q->nodes[parent])) {
            can_prio_node_t tmp = q->nodes[idx];
            q->nodes[idx] = q->nodes[parent];
            q->nodes[parent] = tmp;
            idx = parent;
        } else {
            break;
        }
    }

    q->count++;
    return CAN_STATUS_OK;
}

can_status_t can_prio_push(can_prio_queue_t *q, can_frame_t *frame)
{
    if (q == NULL) {
        return CAN_STATUS_ERR_INVALID;
    }
    uint64_t seq = q->next_seq++;
    return can_prio_push_with_seq(q, frame, seq);
}

can_frame_t *can_prio_pop_with_seq(can_prio_queue_t *q, uint64_t *out_seq)
{
    if (q == NULL || q->nodes == NULL || q->count == 0) {
        return NULL;
    }

    can_frame_t *top_frame = q->nodes[0].frame;
    if (out_seq != NULL) {
        *out_seq = q->nodes[0].seq;
    }

    q->count--;
    if (q->count > 0) {
        q->nodes[0] = q->nodes[q->count];
        q->nodes[q->count].frame = NULL;
        q->nodes[q->count].seq = 0;

        /* Heapify down */
        size_t idx = 0;
        while (true) {
            size_t left = (2 * idx) + 1;
            size_t right = (2 * idx) + 2;
            size_t best = idx;

            if (left < q->count && is_higher_priority(&q->nodes[left], &q->nodes[best])) {
                best = left;
            }
            if (right < q->count && is_higher_priority(&q->nodes[right], &q->nodes[best])) {
                best = right;
            }

            if (best != idx) {
                can_prio_node_t tmp = q->nodes[idx];
                q->nodes[idx] = q->nodes[best];
                q->nodes[best] = tmp;
                idx = best;
            } else {
                break;
            }
        }
    } else {
        q->nodes[0].frame = NULL;
        q->nodes[0].seq = 0;
    }

    return top_frame;
}

can_frame_t *can_prio_pop(can_prio_queue_t *q)
{
    return can_prio_pop_with_seq(q, NULL);
}

can_frame_t *can_prio_peek_with_seq(const can_prio_queue_t *q, uint64_t *out_seq)
{
    if (q == NULL || q->nodes == NULL || q->count == 0) {
        return NULL;
    }

    if (out_seq != NULL) {
        *out_seq = q->nodes[0].seq;
    }
    return q->nodes[0].frame;
}

can_frame_t *can_prio_peek(const can_prio_queue_t *q)
{
    return can_prio_peek_with_seq(q, NULL);
}

size_t can_prio_get_count(const can_prio_queue_t *q)
{
    return (q != NULL) ? q->count : 0;
}

size_t can_prio_get_capacity(const can_prio_queue_t *q)
{
    return (q != NULL) ? q->capacity : 0;
}

bool can_prio_is_empty(const can_prio_queue_t *q)
{
    return (q != NULL) && (q->count == 0);
}

bool can_prio_is_full(const can_prio_queue_t *q)
{
    return (q != NULL) && (q->count >= q->capacity);
}
