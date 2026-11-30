"""Independent discrete-event Python reference model of SJA1000 + CAN bus.

Kept strictly independent of the C driver/simulation implementations so it can
act as an orthogonal reference model for L1 verification and paired policy runs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import heapq
from typing import Dict, List, Optional, Tuple

from .timing import StuffingMode, arbitration_duration_ns, frame_duration_ns


class Policy(str, Enum):
    FIFO = "FIFO"
    PRIO = "PRIO"
    PRIO_ABORT = "PRIO_ABORT"


class TraceEventType(str, Enum):
    EV_QUEUE_SUBMIT = "EV_QUEUE_SUBMIT"
    EV_HW_LOAD = "EV_HW_LOAD"
    EV_BUS_ARB_START = "EV_BUS_ARB_START"
    EV_BUS_ARB_LOST = "EV_BUS_ARB_LOST"
    EV_ABORT_ISSUED = "EV_ABORT_ISSUED"
    EV_ABORT_RESOLVED_CLEAN = "EV_ABORT_RESOLVED_CLEAN"
    EV_ABORT_RESOLVED_LATE = "EV_ABORT_RESOLVED_LATE"
    EV_TX_ACK = "EV_TX_ACK"


@dataclass(frozen=True)
class CanFrame:
    can_id: int
    dlc: int
    payload: bytes = b""
    extended: bool = False
    rtr: bool = False

    def __post_init__(self) -> None:
        max_id = 0x1FFFFFFF if self.extended else 0x7FF
        if self.can_id < 0 or self.can_id > max_id:
            raise ValueError(f"CAN ID {self.can_id:#x} out of range")
        if self.dlc < 0 or self.dlc > 8:
            raise ValueError(f"DLC {self.dlc} out of range [0, 8]")


@dataclass(frozen=True)
class Submission:
    msg_uid: str
    node_id: int  # 0 = DUT SJA1000 driver; >0 = ideal background bus station
    release_ns: int
    frame: CanFrame
    deadline_ns: Optional[int] = None


@dataclass(frozen=True)
class TraceRecord:
    seq: int
    timestamp_ns: int
    event: TraceEventType
    msg_uid: str
    node_id: int
    can_id: int
    detail: str = ""


@dataclass(frozen=True)
class BusConfig:
    bitrate_bps: int = 500_000
    stuffing_mode: StuffingMode = StuffingMode.WORST_CASE_DAVIS_2007
    driver_overhead_ns: int = 0
    abort_issue_delay_ns: int = 0
    queue_capacity: int = 64


@dataclass
class _QueuedEntry:
    sub: Submission
    arrival_seq: int


@dataclass
class _ActiveTx:
    node_id: int
    entry: _QueuedEntry
    arb_start_ns: int
    arb_end_ns: int
    tx_end_ns: int
    is_dut: bool
    arb_resolved: bool = False
    won_bus: bool = False


class RefModelSimulator:
    """Discrete-event simulator comparing FIFO, PRIO, and PRIO_ABORT on a single-buffer SJA1000."""

    def __init__(self, policy: Policy, config: Optional[BusConfig] = None) -> None:
        self.policy = policy
        self.config = config or BusConfig()
        self._event_seq = 0
        self._trace_seq = 0
        self._arrival_seq = 0
        self._ev_heap: List[Tuple[int, int, str, object]] = []

        # DUT state (node 0)
        self._dut_fifo: List[_QueuedEntry] = []
        self._dut_prio: List[Tuple[int, int, _QueuedEntry]] = []
        self._dut_hw: Optional[_QueuedEntry] = None
        self._dut_abort_pending: bool = False
        self._dut_hw_state: str = "IDLE"  # IDLE, PENDING, ARBITRATING, ON_BUS

        # Background stations (node_id > 0): per-node pending queue
        self._bg_pending: Dict[int, List[_QueuedEntry]] = {}

        # Bus state
        self._bus_busy: bool = False
        self._bus_owner: Optional[_ActiveTx] = None
        self._arb_contenders: List[_ActiveTx] = []
        self._trace: List[TraceRecord] = []

        # Counters
        self.aborts_issued = 0
        self.aborts_clean = 0
        self.aborts_late = 0
        self.arb_losses = 0
        self.dropped_on_full = 0

    def _emit(
        self,
        timestamp_ns: int,
        event: TraceEventType,
        msg_uid: str,
        node_id: int,
        can_id: int,
        detail: str = "",
    ) -> None:
        self._trace.append(
            TraceRecord(
                seq=self._trace_seq,
                timestamp_ns=timestamp_ns,
                event=event,
                msg_uid=msg_uid,
                node_id=node_id,
                can_id=can_id,
                detail=detail,
            )
        )
        self._trace_seq += 1

    def _schedule(self, at_ns: int, kind: str, payload: object) -> None:
        heapq.heappush(self._ev_heap, (at_ns, self._event_seq, kind, payload))
        self._event_seq += 1

    def _dut_queue_len(self) -> int:
        return len(self._dut_fifo) if self.policy == Policy.FIFO else len(self._dut_prio)

    def _dut_push_queue(self, entry: _QueuedEntry) -> bool:
        if self._dut_queue_len() >= self.config.queue_capacity:
            self.dropped_on_full += 1
            return False
        if self.policy == Policy.FIFO:
            self._dut_fifo.append(entry)
        else:
            heapq.heappush(
                self._dut_prio,
                (entry.sub.frame.can_id, entry.arrival_seq, entry),
            )
        return True

    def _dut_pop_queue(self) -> Optional[_QueuedEntry]:
        if self.policy == Policy.FIFO:
            return self._dut_fifo.pop(0) if self._dut_fifo else None
        if not self._dut_prio:
            return None
        _, _, entry = heapq.heappop(self._dut_prio)
        return entry

    def _load_dut_hw(self, entry: _QueuedEntry, now_ns: int) -> None:
        self._dut_hw = entry
        self._dut_abort_pending = False
        self._dut_hw_state = "PENDING"
        self._emit(
            now_ns,
            TraceEventType.EV_HW_LOAD,
            entry.sub.msg_uid,
            0,
            entry.sub.frame.can_id,
        )

    def _try_start_bus_round(self, now_ns: int) -> None:
        if self._bus_busy:
            return

        contenders: List[_ActiveTx] = []
        if self._dut_hw is not None and self._dut_hw_state == "PENDING":
            f = self._dut_hw.sub.frame
            arb_ns = arbitration_duration_ns(self.config.bitrate_bps, extended=f.extended)
            dur_ns = frame_duration_ns(
                f.dlc,
                self.config.bitrate_bps,
                extended=f.extended,
                stuffing_mode=self.config.stuffing_mode,
            )
            self._dut_hw_state = "ARBITRATING"
            self._emit(
                now_ns,
                TraceEventType.EV_BUS_ARB_START,
                self._dut_hw.sub.msg_uid,
                0,
                f.can_id,
            )
            contenders.append(
                _ActiveTx(
                    node_id=0,
                    entry=self._dut_hw,
                    arb_start_ns=now_ns,
                    arb_end_ns=now_ns + arb_ns,
                    tx_end_ns=now_ns + dur_ns,
                    is_dut=True,
                )
            )

        for nid, queue in sorted(self._bg_pending.items()):
            if not queue:
                continue
            entry = queue[0]
            f = entry.sub.frame
            arb_ns = arbitration_duration_ns(self.config.bitrate_bps, extended=f.extended)
            dur_ns = frame_duration_ns(
                f.dlc,
                self.config.bitrate_bps,
                extended=f.extended,
                stuffing_mode=self.config.stuffing_mode,
            )
            self._emit(
                now_ns,
                TraceEventType.EV_BUS_ARB_START,
                entry.sub.msg_uid,
                nid,
                f.can_id,
            )
            contenders.append(
                _ActiveTx(
                    node_id=nid,
                    entry=entry,
                    arb_start_ns=now_ns,
                    arb_end_ns=now_ns + arb_ns,
                    tx_end_ns=now_ns + dur_ns,
                    is_dut=False,
                )
            )

        if not contenders:
            return

        self._bus_busy = True
        self._arb_contenders = contenders
        winner = min(contenders, key=lambda c: (c.entry.sub.frame.can_id, c.node_id))
        winner.won_bus = True
        self._bus_owner = winner
        # Arbitration resolves at winner's arbitration end
        self._schedule(winner.arb_end_ns, "ARB_RESOLVE", winner)

    def _on_submit(self, sub: Submission, now_ns: int) -> None:
        entry = _QueuedEntry(sub=sub, arrival_seq=self._arrival_seq)
        self._arrival_seq += 1

        if sub.node_id != 0:
            self._emit(
                now_ns,
                TraceEventType.EV_QUEUE_SUBMIT,
                sub.msg_uid,
                sub.node_id,
                sub.frame.can_id,
            )
            self._bg_pending.setdefault(sub.node_id, []).append(entry)
            return

        self._emit(
            now_ns,
            TraceEventType.EV_QUEUE_SUBMIT,
            sub.msg_uid,
            0,
            sub.frame.can_id,
        )

        if self._dut_hw is None:
            load_ns = now_ns + self.config.driver_overhead_ns
            if load_ns == now_ns:
                self._load_dut_hw(entry, now_ns)
            else:
                if not self._dut_push_queue(entry):
                    return
                self._schedule(load_ns, "DUT_DISPATCH", None)
            return

        if not self._dut_push_queue(entry):
            return

        if (
            self.policy == Policy.PRIO_ABORT
            and not self._dut_abort_pending
            and sub.frame.can_id < self._dut_hw.sub.frame.can_id
        ):
            self._schedule(now_ns + self.config.abort_issue_delay_ns, "DUT_ABORT_ISSUE", None)

    def _on_dut_abort_issue(self, now_ns: int) -> None:
        if self._dut_hw is None or self._dut_abort_pending:
            return
        self._dut_abort_pending = True
        self.aborts_issued += 1
        self._emit(
            now_ns,
            TraceEventType.EV_ABORT_ISSUED,
            self._dut_hw.sub.msg_uid,
            0,
            self._dut_hw.sub.frame.can_id,
        )
        if self._dut_hw_state == "PENDING":
            aborted = self._dut_hw
            self._dut_hw = None
            self._dut_abort_pending = False
            self._dut_hw_state = "IDLE"
            self.aborts_clean += 1
            self._emit(
                now_ns,
                TraceEventType.EV_ABORT_RESOLVED_CLEAN,
                aborted.sub.msg_uid,
                0,
                aborted.sub.frame.can_id,
                detail="bus_idle_before_sof",
            )
            self._dut_push_queue(aborted)
            self._dut_dispatch_next(now_ns)

    def _dut_dispatch_next(self, now_ns: int) -> None:
        if self._dut_hw is not None:
            return
        nxt = self._dut_pop_queue()
        if nxt is not None:
            self._load_dut_hw(nxt, now_ns)

    def _on_arb_resolve(self, winner: _ActiveTx, now_ns: int) -> None:
        if self._bus_owner is not winner:
            return

        for c in self._arb_contenders:
            if c is winner:
                if c.is_dut:
                    self._dut_hw_state = "ON_BUS"
            elif c.is_dut:
                self.arb_losses += 1
                self._emit(
                    now_ns,
                    TraceEventType.EV_BUS_ARB_LOST,
                    c.entry.sub.msg_uid,
                    0,
                    c.entry.sub.frame.can_id,
                )
                if self._dut_abort_pending and self._dut_hw is c.entry:
                    aborted = self._dut_hw
                    self._dut_hw = None
                    self._dut_abort_pending = False
                    self._dut_hw_state = "IDLE"
                    self.aborts_clean += 1
                    self._emit(
                        now_ns,
                        TraceEventType.EV_ABORT_RESOLVED_CLEAN,
                        aborted.sub.msg_uid,
                        0,
                        aborted.sub.frame.can_id,
                        detail="arb_lost_suppressed",
                    )
                    self._dut_push_queue(aborted)
                    self._dut_dispatch_next(now_ns)
                else:
                    self._dut_hw_state = "PENDING"
            else:
                self._emit(
                    now_ns,
                    TraceEventType.EV_BUS_ARB_LOST,
                    c.entry.sub.msg_uid,
                    c.node_id,
                    c.entry.sub.frame.can_id,
                )

        self._arb_contenders = []
        self._schedule(winner.tx_end_ns, "TX_COMPLETE", winner)

    def _on_tx_complete(self, winner: _ActiveTx, now_ns: int) -> None:
        if self._bus_owner is not winner:
            return

        self._bus_busy = False
        self._bus_owner = None

        self._emit(
            now_ns,
            TraceEventType.EV_TX_ACK,
            winner.entry.sub.msg_uid,
            winner.node_id,
            winner.entry.sub.frame.can_id,
        )

        if winner.is_dut:
            if self._dut_abort_pending:
                self.aborts_late += 1
                self._emit(
                    now_ns,
                    TraceEventType.EV_ABORT_RESOLVED_LATE,
                    winner.entry.sub.msg_uid,
                    0,
                    winner.entry.sub.frame.can_id,
                )
            self._dut_hw = None
            self._dut_abort_pending = False
            self._dut_hw_state = "IDLE"
            self._dut_dispatch_next(now_ns)
        else:
            q = self._bg_pending.get(winner.node_id, [])
            if q and q[0] is winner.entry:
                q.pop(0)

    def run(self, submissions: List[Submission]) -> List[TraceRecord]:
        """Run discrete-event simulation over all submissions and return ordered trace."""
        for sub in submissions:
            self._schedule(sub.release_ns, "SUBMIT", sub)

        while self._ev_heap:
            now_ns = self._ev_heap[0][0]
            while self._ev_heap and self._ev_heap[0][0] == now_ns:
                _, _, kind, payload = heapq.heappop(self._ev_heap)
                if kind == "SUBMIT":
                    self._on_submit(payload, now_ns)  # type: ignore[arg-type]
                elif kind == "DUT_DISPATCH":
                    self._dut_dispatch_next(now_ns)
                elif kind == "DUT_ABORT_ISSUE":
                    self._on_dut_abort_issue(now_ns)
                elif kind == "ARB_RESOLVE":
                    self._on_arb_resolve(payload, now_ns)  # type: ignore[arg-type]
                elif kind == "TX_COMPLETE":
                    self._on_tx_complete(payload, now_ns)  # type: ignore[arg-type]
            self._try_start_bus_round(now_ns)

        return list(self._trace)
