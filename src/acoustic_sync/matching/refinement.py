"""Verify shortlisted offsets using bounded local FFT correlation windows."""
import wave
import numpy as np
from scipy import signal
from acoustic_sync.runtime import Cancellation
from .quality import (SPEECH_MIN_POSITIONS, SPEECH_MIN_QUALITY, ActivityProfile,
                      combined_quality, select_verification_positions)

LOCAL_MIN_OVERLAP_SECONDS = 120.0
LOCAL_SEGMENT_SECONDS = 60.0


def _read(path, start, count):
    with wave.open(path, "rb") as wav:
        if start < 0 or start+count > wav.getnframes():
            return None
        wav.setpos(start)
        x = np.frombuffer(wav.readframes(count), dtype="<i2").astype(np.float64)
    if len(x) != count:
        return None
    # A gentle pre-emphasis suppresses rumble and improves acoustic-room matching.
    return signal.lfilter([1, -0.95], [1], x)


def _correlate_windows(a, b, starts, delta, ao, bo, window, radius, cancel):
    """Return (offset, position, correlation) for each usable window."""
    estimates = []
    correlations = []
    positions = []
    for position in starts:
        cancel.check()
        # Search A around the expected location of a fixed B window.
        x = _read(a["wav_path"], position-ao-radius, window+2*radius)
        y = _read(b["wav_path"], position-delta-bo, window)
        if x is None or y is None:
            continue
        y -= np.mean(y)
        energy_y = float(np.sum(y * y))
        if energy_y < 1e-8:
            continue
        numerator = signal.correlate(x, y, mode="valid", method="fft")
        sums = np.concatenate(([0.0], np.cumsum(x)))
        sums2 = np.concatenate(([0.0], np.cumsum(x*x)))
        energy_x = sums2[window:]-sums2[:-window] - (sums[window:]-sums[:-window])**2/window
        denominator = np.sqrt(np.maximum(energy_x * energy_y, 1e-15))
        normalized = np.abs(numerator/denominator)
        peak = int(np.argmax(normalized))
        score = float(min(1, normalized[peak]))
        if score >= 0.10 and 1 < peak < 2*radius-1:
            estimates.append(delta + peak-radius)
            correlations.append(score)
            positions.append(position)
    return estimates, positions, correlations


def summarize_verification(estimates, positions, correlations, sample_rate, frame_seconds,
                           overlap_low, overlap_high, region_low, region_high, window, selected):
    """Build evidence from valid windows, trimming one extreme at each end."""
    overlap = (overlap_high - overlap_low) / sample_rate
    if len(estimates) < 3:
        return {"verified": False, "reason": "weak_local_verification", "overlap_seconds": overlap,
                "overlap_start_samples": overlap_low, "overlap_end_samples": overlap_high,
                "verification_windows": len(estimates),
                "verified_interval_start_samples": region_low,
                "verified_interval_end_samples": region_high,
                "verified_interval_start_seconds": region_low / sample_rate,
                "verified_interval_end_seconds": region_high / sample_rate,
                "window_start_positions": list(selected)}
    raw = sorted(zip(estimates, positions, correlations), key=lambda item: item[0])
    if len(raw) >= 5:
        dropped = [raw[0][0], raw[-1][0]]
        retained = raw[1:-1]
    else:
        dropped = []
        retained = raw
    retained_offsets = [int(item[0]) for item in retained]
    retained_positions = [int(item[1]) for item in retained]
    retained_correlations = [float(item[2]) for item in retained]
    raw_offsets = [int(item[0]) for item in raw]
    raw_spread = float((max(raw_offsets) - min(raw_offsets)) / sample_rate)
    spread = float((max(retained_offsets) - min(retained_offsets)) / sample_rate)
    median = int(np.median(retained_offsets))
    coverage = (max(retained_positions) - min(retained_positions) + window) / max(1, region_high - region_low)
    drift_ppm = 0.0
    if max(retained_positions) != min(retained_positions):
        # Ordinary least-squares slope via centered sums avoids a BLAS/LAPACK
        # call for this tiny diagnostic and keeps worker processes from
        # oversubscribing BLAS threads when matching runs in parallel.
        x = np.asarray(retained_positions, dtype=np.float64)
        y = np.asarray(retained_offsets, dtype=np.float64)
        x -= x.mean()
        y -= y.mean()
        denominator = np.sum(x * x)
        if denominator:
            drift_ppm = float((np.sum(x * y) / denominator) * 1e6)
    reason = "clock_drift_or_inconsistent_offset" if spread > frame_seconds else "verified"
    return {"verified": reason == "verified", "reason": reason, "offset_samples": median,
            "overlap_seconds": overlap, "overlap_start_samples": overlap_low,
            "overlap_end_samples": overlap_high, "verification_windows": len(raw),
            "retained_windows": len(retained), "correlation": float(np.median(retained_correlations)),
            "offset_spread_seconds": spread, "trimmed_offset_spread_seconds": spread,
            "raw_offset_spread_seconds": raw_spread, "dropped_offset_samples": dropped,
            "uncertainty_seconds": max(1/sample_rate, spread/2),
            "verification_coverage": min(1.0, coverage), "drift_ppm": drift_ppm,
            "window_offsets_samples": retained_offsets, "raw_window_offsets_samples": raw_offsets,
            "verified_interval_start_samples": region_low,
            "verified_interval_end_samples": region_high,
            "verified_interval_start_seconds": region_low / sample_rate,
            "verified_interval_end_seconds": region_high / sample_rate,
            "window_start_positions": list(selected)}


def _local_segment(low, high, sample_rate, window, radius, profile_a, profile_b,
                   delta, ao, bo):
    """Return the first full 60 s segment with enough two-sided speech activity."""
    segment = round(LOCAL_SEGMENT_SECONDS * sample_rate)
    for start in range(low, high - segment + 1, segment):
        check = np.arange(start + radius, start + segment - window - radius + 1,
                          max(1, window), dtype=np.int64)
        if check.size == 0:
            continue
        scores = combined_quality(profile_a, profile_b, check, window, ao, bo, delta)
        if int(np.count_nonzero(scores >= SPEECH_MIN_QUALITY)) >= SPEECH_MIN_POSITIONS:
            return start, start + segment
    return None


def refine(candidate: dict, a: dict, b: dict, sample_rate: int, cancel: Cancellation,
           frame_seconds: float, profile_a: ActivityProfile | None = None,
           profile_b: ActivityProfile | None = None) -> dict:
    """offset = start(b)-start(a); WAV positions account for stream origins."""
    delta = candidate["offset_samples"]
    with wave.open(a["wav_path"], "rb") as wav:
        an = wav.getnframes()
    with wave.open(b["wav_path"], "rb") as wav:
        bn = wav.getnframes()
    ao, bo = a["origin_samples"], b["origin_samples"]
    low = max(ao, delta + bo)
    high = min(ao + an, delta + bo + bn)
    overlap = (high-low)/sample_rate
    radius = round(0.12 * sample_rate)
    window = min(round(0.5 * sample_rate), high-low-2*radius)
    if window < sample_rate // 4:
        return {"verified": False, "reason": "insufficient_overlap", "overlap_seconds": max(0, overlap)}
    anchors = candidate.get("anchor_positions")
    starts = select_verification_positions(
        anchors, profile_a, profile_b, low=low, high=high, window=window, radius=radius,
        delta=delta, origin_a=ao, origin_b=bo)
    estimates, positions, correlations = _correlate_windows(
        a, b, starts, delta, ao, bo, window, radius, cancel)
    result = summarize_verification(estimates, positions, correlations, sample_rate, frame_seconds,
                                    low, high, low, high, window, starts)
    if (result["reason"] == "clock_drift_or_inconsistent_offset"
            and overlap >= LOCAL_MIN_OVERLAP_SECONDS
            and profile_a is not None and profile_b is not None):
        segment = _local_segment(low, high, sample_rate, window, radius,
                                 profile_a, profile_b, delta, ao, bo)
        if segment is None:
            return result
        local_low, local_high = segment
        local_starts = select_verification_positions(
            anchors, profile_a, profile_b, low=local_low, high=local_high, window=window,
            radius=radius, delta=delta, origin_a=ao, origin_b=bo)
        local_estimates, local_positions, local_correlations = _correlate_windows(
            a, b, local_starts, delta, ao, bo, window, radius, cancel)
        local = summarize_verification(local_estimates, local_positions, local_correlations,
                                       sample_rate, frame_seconds, low, high,
                                       local_low, local_high, window, local_starts)
        if local["verified"]:
            local["reason"] = "verified_local"
            local["local_only"] = True
            local["global_offset_spread_seconds"] = result["offset_spread_seconds"]
            local["global_reason"] = result["reason"]
            return local
    return result
