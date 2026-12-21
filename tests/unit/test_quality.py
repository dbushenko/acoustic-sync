"""Activity-profile, quality-ranked window selection and drift-fallback tests."""
import math

import numpy as np
import pytest
from scipy.signal import butter, resample_poly, sosfilt

from acoustic_sync.matching.confidence import confidence
from acoustic_sync.matching.quality import (
    ActivityProfile, build_activity_profile, combined_quality, select_verification_positions)
from acoustic_sync.matching.refinement import refine, summarize_verification
from acoustic_sync.runtime import Cancellation
from tests.fixtures.audio import speechlike, write_wav

RATE = 22050
FRAME_SECONDS = 1 / (30000 / 1001)


def profile(quality):
    return ActivityProfile(hop_samples=round(0.1 * RATE), frame_samples=round(0.25 * RATE),
                           quality=np.asarray(quality, dtype=np.float32))


def signal_filter(x, rate):
    return sosfilt(butter(3, [300, 3000], btype="bandpass", fs=rate, output="sos"), x)


def test_activity_profile_ranks_speech_over_silence_and_tones(tmp_path):
    rate = RATE
    audio = np.zeros(20 * rate)
    audio[3 * rate:8 * rate] = speechlike(5, rate, seed=3)
    t = np.arange(8 * rate) / rate
    audio[8 * rate:16 * rate] = 0.2 * np.sin(2 * np.pi * 440 * t)
    path = tmp_path / "mix.wav"
    write_wav(path, audio, rate)
    result = build_activity_profile(str(path), rate)
    quality = result.quality
    assert result.hop_samples == round(0.1 * rate)
    assert result.frame_samples == round(0.25 * rate)
    assert len(quality) == math.ceil(20 * rate / result.hop_samples)
    assert np.all((quality >= 0) & (quality <= 1))

    def region(start, end):
        return quality[int(start / 0.1):int(end / 0.1)]

    assert region(0, 2.5).mean() < 0.02
    assert region(3.5, 7.5).mean() > 0.2
    assert region(12, 15).mean() < 0.05
    assert region(3.5, 7.5).mean() > 4 * region(12, 15).mean()


def test_activity_profile_prefers_speech_over_steady_background_noise(tmp_path):
    rate = RATE
    rng = np.random.default_rng(31)
    background = signal_filter(rng.normal(0, 0.012, 20 * rate), rate)
    speech = speechlike(10, rate, seed=5)
    audio = background.copy()
    audio[5 * rate:15 * rate] += 0.6 * speech
    path = tmp_path / "noisy.wav"
    write_wav(path, audio, rate)
    quality = build_activity_profile(str(path), rate).quality
    noise_only = quality[int(0.5 / 0.1):int(4.0 / 0.1)]
    speech_region = quality[int(5.5 / 0.1):int(14.5 / 0.1)]
    assert noise_only.mean() < 0.3
    assert speech_region.mean() > noise_only.mean() + 0.2


def test_window_selection_ranks_quality_but_covers_every_zone():
    rate = RATE
    low, high = 0, 30 * rate
    window = round(0.5 * rate)
    radius = round(0.12 * rate)
    quality = np.zeros(30 * 10, dtype=np.float32)
    quality[100:180] = 1.0  # informative 10..18 s
    p = profile(quality)
    starts = select_verification_positions(
        [], p, p, low=low, high=high, window=window, radius=radius,
        delta=0, origin_a=0, origin_b=0)
    assert len(starts) == 15
    assert starts == sorted(set(starts))
    assert all(low + radius <= start <= high - window - radius for start in starts)
    zone_width = (high - low) / 15
    assert {int((start - low) // zone_width) for start in starts} == set(range(15))
    scores = combined_quality(p, p, np.asarray(starts), window, 0, 0, 0)
    for start, score in zip(starts, scores):
        centre = start + window / 2
        if 10 * rate <= centre <= 18 * rate:
            assert score > 0.99
    # The quiet zones are still represented, just not preferred.
    assert sum(score < 0.5 for score in scores) >= 7


def test_window_selection_uses_anchors_only_when_profiles_are_unavailable():
    rate = RATE
    window = round(0.5 * rate)
    radius = round(0.12 * rate)
    low, high = 0, 30 * rate
    anchors = [round(3.1 * rate), round(21.4 * rate)]
    starts = select_verification_positions(
        anchors, None, None, low=low, high=high, window=window, radius=radius,
        delta=0, origin_a=0, origin_b=0)
    # No grid windows are injected into unanchored zones without quality data.
    assert starts == sorted(anchors)

    short = select_verification_positions(
        [], None, None, low=0, high=3 * rate, window=window, radius=radius,
        delta=0, origin_a=0, origin_b=0)
    assert len(short) <= 6
    assert short == sorted(set(short))


def test_clustered_anchors_keep_anchor_windows_and_quiet_grid_zones_are_skipped():
    rate = RATE
    low, high = 0, 30 * rate
    window = round(0.5 * rate)
    radius = round(0.12 * rate)
    # Two anchors share zone 2; the first has lower quality.
    anchors = [round(4.5 * rate), round(5.25 * rate), round(21.4 * rate)]
    quality = np.zeros(30 * 10, dtype=np.float32)
    frame = round(0.25 * rate)
    hop = round(0.1 * rate)

    def mark(start, value):
        index = round((start + (window - frame) / 2) / hop)
        quality[max(0, index - 2):index + 3] = value

    mark(round(4.5 * rate), 0.3)
    mark(round(5.25 * rate), 0.9)
    mark(round(21.4 * rate), 0.7)
    p = profile(quality)
    starts = select_verification_positions(
        anchors, p, p, low=low, high=high, window=window, radius=radius,
        delta=0, origin_a=0, origin_b=0)
    assert starts == sorted([round(5.25 * rate), round(21.4 * rate)])

    # A clearly informative unanchored zone may contribute one grid window.
    quality[int(10.5 / 0.1):int(12.0 / 0.1)] = 0.8
    starts = select_verification_positions(
        anchors, p, p, low=low, high=high, window=window, radius=radius,
        delta=0, origin_a=0, origin_b=0)
    assert round(5.25 * rate) in starts and round(21.4 * rate) in starts
    assert any(10 * rate <= start < 12 * rate for start in starts)
    assert round(4.5 * rate) not in starts


def test_summarize_trims_one_extreme_from_each_end_only_with_five_estimates():
    trimmed = summarize_verification(
        [0, 100, 110, 105, 1000], [0, 100, 200, 300, 400], [0.2] * 5, 1000, 0.04,
        0, 1000, 0, 1000, 10, [0, 100, 200, 300, 400])
    assert trimmed["verified"]
    assert trimmed["dropped_offset_samples"] == [0, 1000]
    assert trimmed["window_offsets_samples"] == [100, 105, 110]
    assert trimmed["verification_windows"] == 5
    assert trimmed["retained_windows"] == 3
    assert trimmed["raw_offset_spread_seconds"] == 1.0
    assert trimmed["offset_spread_seconds"] == 0.01

    untrimmed = summarize_verification(
        [0, 100, 110, 1000], [0, 100, 200, 300], [0.2] * 4, 1000, 0.04,
        0, 1000, 0, 1000, 10, [0, 100, 200, 300])
    assert not untrimmed["verified"]
    assert untrimmed["reason"] == "clock_drift_or_inconsistent_offset"
    assert untrimmed["dropped_offset_samples"] == []
    assert untrimmed["retained_windows"] == 4
    assert untrimmed["raw_offset_spread_seconds"] == untrimmed["offset_spread_seconds"] == 1.0


def test_summary_marks_trimmed_outlier_case_verified_and_confidence_uses_trimmed_spread():
    estimates = [-86000, -85500, -85400, -85450, -85000]
    positions = [0, 100, 200, 300, 400]
    evidence = summarize_verification(
        estimates, positions, [0.2] * 5, RATE, FRAME_SECONDS,
        0, RATE * 100, 0, RATE * 100, 11025, positions)
    assert evidence["verified"]
    assert evidence["reason"] == "verified"
    assert evidence["dropped_offset_samples"] == [-86000, -85000]
    assert evidence["window_offsets_samples"] == [-85500, -85450, -85400]
    assert evidence["raw_offset_spread_seconds"] > FRAME_SECONDS
    assert evidence["offset_spread_seconds"] == evidence["trimmed_offset_spread_seconds"]
    assert evidence["offset_spread_seconds"] <= FRAME_SECONDS
    candidate = {"support": 64, "span_seconds": 99, "alternative_support": 10}
    score, reason = confidence(candidate, evidence, 1.0)
    assert reason == "verified"
    assert evidence["score_components"]["consistency"] == pytest.approx(
        15 * math.exp(-evidence["offset_spread_seconds"] / 0.015))
    assert score >= 70


def test_refinement_accepts_long_recording_locally_when_global_offset_drifts(tmp_path):
    x = speechlike(130, RATE, seed=11)
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    write_wav(a, x, RATE)
    write_wav(b, resample_poly(x, 2501, 2500), RATE)
    profile_a = build_activity_profile(str(a), RATE)
    profile_b = build_activity_profile(str(b), RATE)
    source = {"wav_path": str(a), "origin_samples": 0}
    target = {"wav_path": str(b), "origin_samples": 0}
    candidate = {"offset_samples": 0}
    result = refine(candidate, source, target, RATE, Cancellation(), FRAME_SECONDS,
                    profile_a=profile_a, profile_b=profile_b)
    assert result["verified"]
    assert result["reason"] == "verified_local"
    assert result["local_only"]
    assert result["global_reason"] == "clock_drift_or_inconsistent_offset"
    assert result["global_offset_spread_seconds"] > FRAME_SECONDS
    assert result["offset_spread_seconds"] <= FRAME_SECONDS
    assert result["verified_interval_start_samples"] == 0
    assert result["verified_interval_end_samples"] == round(60 * RATE)
    assert abs(result["offset_samples"]) <= RATE * 0.05

    # Without activity profiles the same long drift must not pass the global check.
    global_only = refine(candidate, source, target, RATE, Cancellation(), FRAME_SECONDS)
    assert not global_only["verified"]
    assert global_only["reason"] == "clock_drift_or_inconsistent_offset"
    assert "local_only" not in global_only


def test_refinement_does_not_use_local_fallback_for_short_clip(tmp_path):
    x = speechlike(40, RATE, seed=23)
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    write_wav(a, x, RATE)
    write_wav(b, resample_poly(x, 1002, 1000), RATE)
    profile_a = build_activity_profile(str(a), RATE)
    profile_b = build_activity_profile(str(b), RATE)
    result = refine({"offset_samples": 0}, {"wav_path": str(a), "origin_samples": 0},
                    {"wav_path": str(b), "origin_samples": 0}, RATE, Cancellation(),
                    FRAME_SECONDS, profile_a=profile_a, profile_b=profile_b)
    assert not result["verified"]
    assert result["reason"] == "clock_drift_or_inconsistent_offset"
    assert "local_only" not in result
