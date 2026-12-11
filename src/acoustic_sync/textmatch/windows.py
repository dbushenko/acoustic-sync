"""Window partitioning of transcript segments for stage 2 (R-012).

Windows are the unit of text comparison. Their boundaries snap to transcript
segment boundaries so every window has trustworthy ``start_s``/``end_s`` in
the source time scale (seconds from the start of the reference, R-003).
Adjacent windows overlap by at least ``overlap_seconds`` whenever the segment
boundaries allow it; with sparse boundaries the overlap can only be as large
as the boundary grid permits (documented deviation, covered by tests).
"""
from bisect import bisect_right
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Window:
    """One comparison window bound to its source and time interval."""
    media_id: str
    index: int
    start_s: float
    end_s: float


def _validate_time(value, name):
    if type(value) is bool or type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")


def build_windows(segments, media_id, window_seconds, overlap_seconds=0.0):
    """Split transcript ``segments`` into fixed-length windows.

    ``segments`` is an iterable of objects with ``start_s``/``end_s`` seconds
    (e.g. :class:`acoustic_sync.asr.base.Segment`). ``window_seconds`` is the
    nominal window length; ``overlap_seconds`` (``0 <= overlap < window``) is
    the minimal overlap between adjacent windows. Empty input yields no
    windows. Every returned window's bounds are segment boundaries.
    """
    _validate_time(window_seconds, "window_seconds")
    _validate_time(overlap_seconds, "overlap_seconds")
    if window_seconds <= 0:
        raise ValueError("window_seconds must be positive")
    if overlap_seconds < 0 or overlap_seconds >= window_seconds:
        raise ValueError("overlap_seconds must satisfy 0 <= overlap < window_seconds")
    if type(media_id) is not str or not media_id:
        raise ValueError("media_id must be a non-empty string")

    bounds = set()
    for segment in segments:
        start = float(segment.start_s)
        end = float(segment.end_s)
        if not (math.isfinite(start) and math.isfinite(end)) or start < 0 or start > end:
            raise ValueError("segment times must be finite, nonnegative and start <= end")
        bounds.add(start)
        bounds.add(end)
    ordered = sorted(bounds)
    if not ordered:
        return []

    windows = []
    count = len(ordered)
    i = 0
    index = 0
    while i < count:
        start = ordered[i]
        # First boundary at least window_seconds away -> the window end.
        j = i + 1
        while j < count and ordered[j] - start < window_seconds:
            j += 1
        end = ordered[j] if j < count else ordered[count - 1]
        windows.append(Window(media_id, index, start, end))
        index += 1
        if j >= count:
            break  # the last boundary is covered; nothing left to window
        # Next window starts at the latest boundary <= end - overlap.
        k = bisect_right(ordered, end - overlap_seconds) - 1
        if k <= i:
            # No boundary in (start, end - overlap]: the boundary grid is
            # too sparse to honour the configured overlap; take the next
            # boundary to guarantee progress.
            k = i + 1
        i = k
    return windows