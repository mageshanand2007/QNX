"""ISO 11898-1 CAN frame bit-length and integer-nanosecond timing helpers."""

from enum import Enum


class StuffingMode(str, Enum):
    """Explicit bit-stuffing model selector (TOOLS_AND_TECHNOLOGIES.md §5.2)."""

    WORST_CASE_DAVIS_2007 = "worst_case_davis_2007"
    UNSTUFFED_NOMINAL = "unstuffed_nominal"


def worst_case_frame_bits(dlc: int, extended: bool = False) -> int:
    """Return worst-case CAN frame length in bits including 3-bit IFS (Davis et al. 2007).

    Standard (11-bit ID): 47 + 8*dlc + floor((34 + 8*dlc - 1) / 4)
    Extended (29-bit ID): 67 + 8*dlc + floor((54 + 8*dlc - 1) / 4)
    """
    if dlc < 0 or dlc > 8:
        raise ValueError(f"CAN DLC must be in [0, 8], got {dlc}")
    if extended:
        stuffable = 54 + (8 * dlc)
        return 67 + (8 * dlc) + ((stuffable - 1) // 4)
    stuffable = 34 + (8 * dlc)
    return 47 + (8 * dlc) + ((stuffable - 1) // 4)


def frame_total_bits(
    dlc: int,
    extended: bool = False,
    stuffing_mode: StuffingMode = StuffingMode.WORST_CASE_DAVIS_2007,
) -> int:
    """Return frame bit count including 3-bit IFS for the selected stuffing mode."""
    if dlc < 0 or dlc > 8:
        raise ValueError(f"CAN DLC must be in [0, 8], got {dlc}")
    if stuffing_mode == StuffingMode.WORST_CASE_DAVIS_2007:
        return worst_case_frame_bits(dlc, extended=extended)
    if stuffing_mode == StuffingMode.UNSTUFFED_NOMINAL:
        return (67 if extended else 47) + (8 * dlc)
    raise ValueError(f"Unsupported stuffing mode: {stuffing_mode}")


def arbitration_bits(extended: bool = False) -> int:
    """Return SOF + arbitration field bit count before control/data phase."""
    return 33 if extended else 13


def frame_duration_ns(
    dlc: int,
    bitrate_bps: int,
    extended: bool = False,
    stuffing_mode: StuffingMode = StuffingMode.WORST_CASE_DAVIS_2007,
) -> int:
    """Compute ceiling integer-nanosecond frame transmission duration."""
    if bitrate_bps <= 0:
        raise ValueError(f"bitrate_bps must be positive, got {bitrate_bps}")
    bits = frame_total_bits(dlc, extended=extended, stuffing_mode=stuffing_mode)
    return ((bits * 1_000_000_000) + bitrate_bps - 1) // bitrate_bps


def arbitration_duration_ns(bitrate_bps: int, extended: bool = False) -> int:
    """Compute ceiling integer-nanosecond arbitration window duration."""
    if bitrate_bps <= 0:
        raise ValueError(f"bitrate_bps must be positive, got {bitrate_bps}")
    bits = arbitration_bits(extended=extended)
    return ((bits * 1_000_000_000) + bitrate_bps - 1) // bitrate_bps
