CC ?= gcc
CFLAGS = -std=c99 -Wall -Wextra -Werror -pedantic -I../../driver -I.

TARGETS = test_frame_pool test_queue test_tx_core

all: $(TARGETS)

test_frame_pool: test_frame_pool.c ../../driver/frame_pool.c
	$(CC) $(CFLAGS) -o $@ $^

test_queue: test_queue.c ../../driver/queue.c
	$(CC) $(CFLAGS) -o $@ $^

test_tx_core: test_tx_core.c mock_sja1000.c ../../driver/can_tx_core.c ../../driver/frame_pool.c ../../driver/queue.c
	$(CC) $(CFLAGS) -o $@ $^

test: all
	./test_frame_pool
	./test_queue
	./test_tx_core

clean:
	rm -f $(TARGETS) *.exe *.o
