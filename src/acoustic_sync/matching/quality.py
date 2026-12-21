"""Simple speech-band activity profiles and quality-ranked verification windows.

The profile is intentionally lightweight: a short-time FFT per frame yields
band energy relative to the file's own noise floor, a spectral flatness
penalty for steady hums/tones and a clipping penalty. No machine learning is
involved and the profile is computed once per extracted reference.
"""
from dataclasses import dataclass
import wave

import numpy as np
from scipy.fft import next_fast_len

from acoustic_sync.runtime import Cancellation

SPEECH_BAND_HZ = (200.0, 4000.0)
FRAME_SECONDS = 0.25
HOP_SECONDS = 0.1
# A segment is considered to contain speech when at least this many candidate
# window positions score at or above the threshold. Used only to choose a
# local verification segment.
SPEECH_MIN_QUALITY = 0.15
SPEECH_MIN_POSITIONS = 5


@dataclass(frozen=True)
class ActivityProfile:
    hop_samples: int
    frame_samples: int
    quality: np.ndarray


def build_activity_profile(path: str, sample_rate: int, cancel: Cancellation | None = None) -> ActivityProfile:
    """Return a compact 0..1 speech/activity profile for a reference WAV."""
    cancel = cancel or Cancellation()
    hop = max(1, round(HOP_SECONDS * sample_rate))
    frame = max(hop, round(FRAME_SECONDS * sample_rate))
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getframerate() != sample_rate:
            raise ValueError("Activity profile input must be mono PCM16 at the manifest sample rate")
        total = wav.getnframes()
        if total <= 0:
            return ActivityProfile(hop, frame, np.zeros(0, dtype=np.float32))
        count = max(1, int(np.ceil(total / hop)))
        energy = np.zeros(count, dtype=np.float64)
        flatness = np.ones(count, dtype=np.float64)
        clipped = np.zeros(count, dtype=np.float64)
        nfft = next_fast_len(frame)
        frequencies = np.fft.rfftfreq(nfft, 1.0 / sample_rate)
        low, high = SPEECH_BAND_HZ
        band = (frequencies >= low) & (frequencies <= high)
        if not np.any(band):
            band = np.ones_like(frequencies, dtype=bool)
        window = np.hanning(frame).astype(np.float64)
        block = 256
        base = 0
        while base < count:
            cancel.check()
            size = min(block, count - base)
            start = base * hop
            span = (size - 1) * hop + frame
            wav.setpos(start)
            raw = wav.readframes(span)
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            if len(samples) < span:
                samples = np.pad(samples, (0, span - len(samples)))
            indices = np.arange(size)[:, None] * hop + np.arange(frame)[None, :]
            frames = samples[indices]
            clipped[base:base + size] = np.mean(np.abs(frames) >= (32767.0 / 32768.0), axis=1)
            spectrum = np.fft.rfft(frames.astype(np.float64) * window, n=nfft, axis=1)
            power = np.abs(spectrum[:, band]) ** 2
            mean_power = np.mean(power, axis=1)
            flatness[base:base + size] = (
                np.exp(np.mean(np.log(power + 1e-20), axis=1)) / np.maximum(mean_power, 1e-20))
            energy[base:base + size] = np.sum(power, axis=1)
            base += size
    decibels = 10.0 * np.log10(energy + 1e-20)
    floor = np.percentile(decibels, 20)
    energy_score = np.clip((decibels - floor - 3.0) / 24.0, 0.0, 1.0)
    # Speech is broadband; steady hums and pure motor tones have very low
    # spectral flatness. Pure white hiss is also a poor correlation source.
    tonal_score = np.clip((flatness - 0.004) / 0.06, 0.0, 1.0)
    hiss_score = np.clip((0.98 - flatness) / 0.18, 0.0, 1.0)
    spectral_score = np.minimum(tonal_score, hiss_score)
    clipping_score = 1.0 - np.clip(clipped / 0.05, 0.0, 1.0)
    quality = np.clip(energy_score * spectral_score * clipping_score, 0.0, 1.0)
    return ActivityProfile(hop, frame, quality.astype(np.float32))


def quality_for_starts(profile: ActivityProfile | None, starts, window_samples: int) -> np.ndarray:
    """Best profile quality around the centre of each window."""
    starts = np.asarray(starts, dtype=np.float64)
    if starts.size == 0:
        return np.zeros(0, dtype=np.float64)
    if profile is None or profile.quality.size == 0:
        return np.ones(starts.size, dtype=np.float64)
    quality = profile.quality.astype(np.float64)
    centres = starts + (window_samples - profile.frame_samples) / 2.0
    index = np.rint(centres / profile.hop_samples).astype(np.int64)
    span = max(1, int(np.ceil(window_samples / profile.hop_samples / 2.0)))
    best = np.zeros(starts.size, dtype=np.float64)
    for offset in range(-span, span + 1):
        np.maximum(best, quality[np.clip(index + offset, 0, quality.size - 1)], out=best)
    return best


def combined_quality(profile_a: ActivityProfile | None, profile_b: ActivityProfile | None,
                     starts, window_samples: int, origin_a: int, origin_b: int,
                     delta: int) -> np.ndarray:
    """Quality of both aligned signals; the weaker side determines the score."""
    starts = np.asarray(starts, dtype=np.float64)
    quality_a = quality_for_starts(profile_a, starts - origin_a, window_samples)
    quality_b = quality_for_starts(profile_b, starts - delta - origin_b, window_samples)
    return np.minimum(quality_a, quality_b)


def select_verification_positions(anchors, profile_a: ActivityProfile | None,
                                  profile_b: ActivityProfile | None, *,
                                  low: int, high: int, window: int, radius: int,
                                  delta: int, origin_a: int, origin_b: int,
                                  max_zones: int = 15) -> list[int]:
    """Choose at most one quality-ranked window start per equal overlap zone.

    Fingerprint anchors are the primary candidates.  A zone that contains any
    anchor chooses among its anchors.  A zone without anchors is sampled from
    the uniform grid only when both activity profiles clearly indicate speech;
    otherwise it is omitted, so quiet regions cannot add junk estimates.  With
    no usable anchors at all the uniform grid is used, preserving the old
    fallback behaviour for callers without fingerprint anchors.
    """
    start_min = low + radius
    start_max = high - window - radius
    if start_max < start_min:
        return []
    overlap = high - low
    zones = max(1, min(max_zones, int(overlap // max(1, window))))
    zone_width = overlap / zones
    step = max(1, window)
    grid = list(range(start_min, start_max + 1, step))
    if not grid or grid[-1] != start_max:
        grid.append(start_max)
    usable_anchors = sorted({int(anchor) for anchor in anchors or []
                             if start_min <= int(anchor) <= start_max})
    has_quality = profile_a is not None and profile_b is not None

    def zone_of(value):
        return int(min(max(int(np.floor((value - low) / zone_width)), 0), zones - 1))

    def centre(zone):
        return low + (zone + 0.5) * zone_width

    if usable_anchors:
        anchor_values = np.array(usable_anchors, dtype=np.int64)
        anchor_scores = (combined_quality(profile_a, profile_b, anchor_values, window,
                                          origin_a, origin_b, delta)
                         if has_quality else np.ones(anchor_values.size, dtype=np.float64))
        anchors_by_zone = {}
        for value, score in zip(usable_anchors, anchor_scores):
            anchors_by_zone.setdefault(zone_of(value), []).append((value, float(score)))
        grid_by_zone = {}
        if has_quality:
            grid_values = np.array(grid, dtype=np.int64)
            grid_scores = combined_quality(profile_a, profile_b, grid_values, window,
                                           origin_a, origin_b, delta)
            for value, score in zip(grid, grid_scores):
                grid_by_zone.setdefault(zone_of(value), []).append((int(value), float(score)))
        selected = []
        for zone in range(zones):
            anchored = anchors_by_zone.get(zone)
            if anchored:
                best = min(anchored, key=lambda item: (-item[1], abs(item[0] - centre(zone))))
                selected.append(best[0])
            elif has_quality:
                sampled = grid_by_zone.get(zone)
                if sampled:
                    best = min(sampled, key=lambda item: (-item[1], abs(item[0] - centre(zone))))
                    if best[1] >= SPEECH_MIN_QUALITY:
                        selected.append(best[0])
        return sorted(set(selected))

    # No usable anchor positions: keep the uniform grid with one window per
    # zone and a centre fallback, exactly as before.
    starts = np.array(sorted(set(grid)), dtype=np.int64)
    scores = combined_quality(profile_a, profile_b, starts, window, origin_a, origin_b, delta)
    zone_index = np.clip(np.floor((starts - low) / zone_width).astype(np.int64), 0, zones - 1)
    selected = []
    for zone in range(zones):
        members = np.flatnonzero(zone_index == zone)
        if members.size:
            best = min(members, key=lambda index: (
                -float(scores[index]), abs(int(starts[index]) - centre(zone))))
            selected.append(int(starts[best]))
        else:
            centre_start = int(round(centre(zone) - window / 2.0))
            selected.append(int(min(max(centre_start, start_min), start_max)))
    return sorted(set(selected))
