"""Independent Python reference model for timed CAN bus and SJA1000 scheduling."""

from .simulator import (
    BusConfig,
    CanFrame,
    Policy,
    RefModelSimulator,
    Submission,
    TraceEventType,
    TraceRecord,
)
from .timing import (
    StuffingMode,
    arbitration_bits,
    frame_duration_ns,
    frame_total_bits,
    worst_case_frame_bits,
)

__all__ = [
    "BusConfig",
    "CanFrame",
    "Policy",
    "RefModelSimulator",
    "StuffingMode",
    "Submission",
    "TraceEventType",
    "TraceRecord",
    "arbitration_bits",
    "frame_duration_ns",
    "frame_total_bits",
    "worst_case_frame_bits",
]
