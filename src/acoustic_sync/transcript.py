"""Deterministic time-scale helpers for stage-1 transcript artifacts (R-003)."""
import math


def segment_start_samples(start_s, origin_samples, sample_rate):
    """Translate reference-relative segment seconds to a source-scale sample index.

    Segment ``start_s`` is seconds from the start of the corresponding reference; the
    reference begins at ``origin_samples`` of the source, and ``sample_rate`` is the
    manifest rate every reference must use. The mapping is integer arithmetic
    (``origin_samples + round(start_s * sample_rate)``), so it is deterministic and
    independent of run order. ``origin_samples`` may be negative, matching the manifest.
    """
    if type(start_s) is bool or type(start_s) not in (int, float) or not math.isfinite(start_s) or start_s < 0:
        raise ValueError("start_s must be a finite nonnegative number")
    if type(origin_samples) is not int:
        raise ValueError("origin_samples must be an integer")
    if type(sample_rate) is not int or sample_rate <= 0:
        raise ValueError("sample_rate must be a positive integer")
    return origin_samples + round(start_s * sample_rate)
