"""Unit tests for the t11 measurement harness (tests/fixtures/t11_benchmark.py).

These keep the measurement harness itself honest: the oracle transcriber must
map reference WAVs back to ground-truth sources and encode the true offsets in
the segment timing, and ``evaluate`` must be sign-robust (QA t10-qa-1).
"""
from __future__ import annotations

import wave

import pytest

from tests.fixtures.benchmark_e2 import generate
from tests.fixtures.t11_benchmark import OracleTranscriber, evaluate

FAST = dict(min_minutes=0.05, max_minutes=0.1)


@pytest.fixture(scope="module")
def small_e2(tmp_path_factory):
    directory = tmp_path_factory.mktemp("t11-e2")
    truth = generate(directory, seed=101, num_sources=6, group_size=3,
                     max_offset_seconds=1, **FAST)
    return directory, truth


def test_oracle_maps_reference_payload_to_ground_truth(small_e2):
    directory, truth = small_e2
    oracle = OracleTranscriber(directory, truth)
    for source in truth["sources"]:
        result = oracle.transcribe(directory / source["file"])
        assert result.segments
        assert result.segments[0].text == source["transcript"]
        assert result.language == "ru"
    assert oracle.calls == len(truth["sources"])


def test_oracle_timing_encodes_true_offsets(small_e2):
    directory, truth = small_e2
    oracle = OracleTranscriber(directory, truth)
    starts = {}
    for source in truth["sources"]:
        result = oracle.transcribe(directory / source["file"])
        starts[source["id"]] = result.segments[0].start_s
    # Every start is non-negative (pairs validation) and pairwise differences
    # equal the true generation offsets.
    assert min(starts.values()) >= 0
    for record in truth["expected_offsets"]:
        delta = starts[record["b_id"]] - starts[record["a_id"]]
        assert abs(delta - record["offset_seconds"]) < 1e-6


def test_oracle_rejects_unknown_audio(small_e2, tmp_path):
    directory, truth = small_e2
    oracle = OracleTranscriber(directory, truth)
    foreign = tmp_path / "foreign.wav"
    with wave.open(str(foreign), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(22050)
        handle.writeframes(b"\x00\x00" * 22050)  # 1 s of silence
    with pytest.raises(LookupError):
        oracle.transcribe(foreign)


def test_evaluate_is_sign_robust_and_complete(small_e2):
    """End-to-end: pipeline + oracle must recover every expected offset.

    The comparison is sign-robust by design (QA t10-qa-1: the engine's
    offset_samples sign is inverted versus the docs convention).
    """
    from acoustic_sync.config import Config
    from acoustic_sync.pipeline import run

    directory, truth = small_e2
    config = Config(cache_dir=str(directory / "cache"), asr_mode="faster-whisper")
    report = run(directory, directory / "timeline.xml", config,
                  transcriber=OracleTranscriber(directory, truth))
    assert report["status"] in ("completed", "partial")
    import json
    sync = json.loads((directory / "sync_map.json").read_text(encoding="utf-8"))
    metrics = evaluate(sync, truth, tolerance_seconds=1.0)
    assert metrics["found_offsets"] == len(truth["expected_offsets"])
    assert metrics["correct_within_tolerance_abs"] == len(truth["expected_offsets"])
    assert metrics["max_abs_error_seconds"] <= 1.0
    assert metrics["groups_recovered"] == metrics["groups_expected"]
    assert metrics["false_cross_group_pairs"] == 0