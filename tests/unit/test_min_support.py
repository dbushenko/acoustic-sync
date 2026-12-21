"""min_support gate, skipped-candidate diagnostics and statistics."""
from copy import deepcopy
import inspect

import pytest

from acoustic_sync.config import Config, DEFAULT_MIN_SUPPORT
from acoustic_sync.contracts import atomic_json, validate
from acoustic_sync.matching import tasks
from acoustic_sync.matching.confidence import confidence
from acoustic_sync.matching.engine import match
from tests.fixtures.audio import manifest_for, recording, write_wav

RATE = 22050
CANDIDATE_KEYS = {"a_stream", "b_stream", "offset_samples", "support", "span_seconds",
                  "anchor_first", "anchor_last", "anchor_positions", "alternative_support"}
SKIPPED_FORBIDDEN = {"overlap_seconds", "overlap_start_samples", "overlap_end_samples",
                     "verification_windows", "correlation", "offset_spread_seconds",
                     "uncertainty_seconds", "verification_coverage", "drift_ppm",
                     "window_offsets_samples", "raw_window_offsets_samples", "score_components"}


def candidate(**overrides):
    base = {"a_stream": 0, "b_stream": 0, "offset_samples": 512, "support": 8,
            "span_seconds": 10.0, "anchor_first": 0, "anchor_last": 1000,
            "anchor_positions": [0, 512, 1000], "alternative_support": 2}
    base.update(overrides)
    return base


def full_evidence(cand):
    return {"verified": True, "reason": "verified", "offset_samples": cand["offset_samples"],
            "overlap_seconds": 5.0, "overlap_start_samples": 0, "overlap_end_samples": 110250,
            "verification_windows": 3, "correlation": 0.4, "offset_spread_seconds": 0.01,
            "uncertainty_seconds": 0.005, "verification_coverage": 1.0, "drift_ppm": 0.0,
            "window_offsets_samples": [cand["offset_samples"]],
            "raw_window_offsets_samples": [cand["offset_samples"]]}


def run_reference(monkeypatch, candidates_list, *, min_support=8, sample_rate=RATE,
                  min_overlap=1.0, confidence_threshold=70.0, refine_result=None,
                  refine_side_effect=None, cancel_path=None):
    payload = {"stream_id": 0, "references": [
        {"media_id": "media-0", "stream_index": 0},
        {"media_id": "media-1", "stream_index": 1}],
        "sample_rate": sample_rate, "frame_seconds": 0.04,
        "min_overlap": min_overlap, "confidence_threshold": confidence_threshold,
        "min_support": min_support, "cancel_path": cancel_path}
    calls = []

    def fake_refine(cand, ref, other, rate, cancel, frame_seconds):
        calls.append(cand)
        if refine_side_effect is not None:
            refine_side_effect()
        if refine_result is not None:
            return refine_result(cand)
        return full_evidence(cand)

    monkeypatch.setattr(tasks, "candidates",
                        lambda index, stream_id, rate, cancel: list(candidates_list))
    monkeypatch.setattr(tasks, "refine", fake_refine)
    monkeypatch.setattr(tasks, "_READONLY_INDEX", object())
    return tasks.match_reference(payload), calls


@pytest.mark.parametrize("min_support,support,refined", [
    (4, 4, True), (4, 3, False),
    (5, 4, False), (5, 5, True),
    (7, 7, True), (8, 7, False), (8, 8, True), (8, 9, True),
    (9, 8, False), (9, 9, True),
    (100000, 99999, False), (100000, 100000, True),
])
def test_refine_is_called_only_at_or_above_min_support(monkeypatch, min_support, support, refined):
    result, calls = run_reference(monkeypatch, [candidate(support=support)],
                                  min_support=min_support)
    assert len(calls) == (1 if refined else 0)
    assert len(result["records"]) == 1
    assert result["skipped_low_support_candidates"] == (0 if refined else 1)
    evidence = result["records"][0]["evidence"]
    assert ("verification_skipped" in evidence) is not refined


def test_skipped_record_shape_and_confidence_not_called(monkeypatch):
    cand = candidate(support=7, offset_samples=1234, alternative_support=3, b_stream=1)
    result, calls = run_reference(monkeypatch, [cand], min_support=8)
    assert calls == []
    record = result["records"][0]
    assert set(record) == {"a_id", "b_id", "a_stream", "b_stream", "offset_samples",
                           "confidence", "accepted", "reason", "evidence", "offset_seconds"}
    assert record["a_id"] == "media-0" and record["b_id"] == "media-1"
    assert record["a_stream"] == 0 and record["b_stream"] == 1
    assert record["offset_samples"] == 1234
    assert record["confidence"] == 0.0 and record["accepted"] is False
    assert record["reason"] == "insufficient_evidence"
    assert record["offset_seconds"] == 1234 / RATE
    assert set(record["evidence"]) == CANDIDATE_KEYS | {
        "verified", "reason", "verification_skipped"}
    assert record["evidence"]["a_stream"] == cand["a_stream"]
    assert record["evidence"]["b_stream"] == cand["b_stream"]
    assert record["evidence"]["offset_samples"] == 1234
    assert record["evidence"]["support"] == 7
    assert record["evidence"]["span_seconds"] == cand["span_seconds"]
    assert record["evidence"]["anchor_positions"] == cand["anchor_positions"]
    assert record["evidence"]["alternative_support"] == 3
    assert record["evidence"]["verified"] is False
    assert record["evidence"]["reason"] == "insufficient_evidence"
    assert record["evidence"]["verification_skipped"] is True
    assert not SKIPPED_FORBIDDEN & set(record["evidence"])
    assert result["skipped_low_support_candidates"] == 1


def test_skipped_candidate_never_calls_confidence(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("confidence() must not run for skipped candidates")

    monkeypatch.setattr(tasks, "confidence", fail)
    result, calls = run_reference(monkeypatch, [candidate(support=4)], min_support=8)
    assert calls == []
    assert result["skipped_low_support_candidates"] == 1
    assert "score_components" not in result["records"][0]["evidence"]


def test_checked_record_keeps_previous_fields_and_no_skip_marker(monkeypatch):
    result, calls = run_reference(monkeypatch, [candidate(support=8)], min_support=8)
    assert len(calls) == 1
    record = result["records"][0]
    assert record["reason"] == "verified"
    assert record["accepted"] is True
    evidence = record["evidence"]
    assert "verification_skipped" not in evidence
    assert evidence["verified"] is True
    assert "score_components" in evidence
    assert evidence["overlap_seconds"] == 5.0
    assert evidence["verification_windows"] == 3
    assert result["skipped_low_support_candidates"] == 0


def test_checked_insufficient_evidence_is_not_counted_as_skipped(monkeypatch):
    def weak(cand):
        return {"verified": True, "reason": "verified", "offset_samples": 600,
                "overlap_seconds": 0.2, "overlap_start_samples": 0, "overlap_end_samples": 4000,
                "verification_windows": 2, "correlation": 0.4, "offset_spread_seconds": 0.01,
                "uncertainty_seconds": 0.005, "verification_coverage": 0.5, "drift_ppm": 0.0,
                "window_offsets_samples": [600], "raw_window_offsets_samples": [600]}

    result, calls = run_reference(monkeypatch, [candidate(support=8)], min_support=8,
                                  min_overlap=1.0, refine_result=weak)
    assert len(calls) == 1
    record = result["records"][0]
    assert record["reason"] == "insufficient_evidence"
    assert record["accepted"] is False
    assert record["evidence"]["overlap_seconds"] == 0.2
    assert record["evidence"]["verification_windows"] == 2
    assert "score_components" in record["evidence"]
    assert "verification_skipped" not in record["evidence"]
    assert result["skipped_low_support_candidates"] == 0

    # The span gate rejects a verified candidate even when overlap is sufficient.
    result, calls = run_reference(monkeypatch, [candidate(support=8, span_seconds=0.5)],
                                  min_support=8, min_overlap=1.0)
    assert len(calls) == 1
    record = result["records"][0]
    assert record["reason"] == "insufficient_evidence"
    assert record["accepted"] is False
    assert record["confidence"] <= 49
    assert record["evidence"]["overlap_seconds"] == 5.0
    assert record["evidence"]["verification_windows"] == 3
    assert "score_components" in record["evidence"]
    assert "verification_skipped" not in record["evidence"]
    assert result["skipped_low_support_candidates"] == 0


def test_min_overlap_and_zero_threshold_do_not_bypass_gate(monkeypatch):
    for overrides in ({"min_overlap": 0.001}, {"confidence_threshold": 0.0}):
        result, calls = run_reference(monkeypatch, [candidate(support=7)], min_support=8,
                                      **overrides)
        assert calls == []
        record = result["records"][0]
        assert record["accepted"] is False
        assert record["reason"] == "insufficient_evidence"
        assert result["skipped_low_support_candidates"] == 1


def test_mixed_pair_keeps_alternative_support_and_skips_weak(monkeypatch):
    strong = candidate(support=9, b_stream=1, offset_samples=512, alternative_support=5)
    weak = candidate(support=5, b_stream=1, offset_samples=1024, alternative_support=9)
    result, calls = run_reference(monkeypatch, [strong, weak], min_support=8)
    assert [c["support"] for c in calls] == [9]
    assert [r["evidence"]["support"] for r in result["records"]] == [9, 5]
    assert result["records"][0]["evidence"]["alternative_support"] == 5
    assert result["records"][1]["evidence"]["alternative_support"] == 9
    assert "verification_skipped" not in result["records"][0]["evidence"]
    assert result["records"][1]["evidence"]["verification_skipped"] is True
    assert result["skipped_low_support_candidates"] == 1
    # Order of records follows candidates() order.
    assert result["records"][0]["offset_samples"] == 512
    assert result["records"][1]["offset_samples"] == 1024


def test_only_weak_pair_never_refines(monkeypatch):
    result, calls = run_reference(monkeypatch, [candidate(support=4), candidate(support=7)],
                                  min_support=8)
    assert calls == []
    assert len(result["records"]) == 2
    assert all(not r["accepted"] for r in result["records"])
    assert all(r["evidence"]["verification_skipped"] for r in result["records"])
    assert result["skipped_low_support_candidates"] == 2


def test_empty_recalculation_uses_final_support(monkeypatch):
    cand = candidate(support=7, anchor_positions=[])
    result, calls = run_reference(monkeypatch, [cand], min_support=8)
    assert calls == []
    assert result["skipped_low_support_candidates"] == 1
    assert result["records"][0]["evidence"]["anchor_positions"] == []
    result, calls = run_reference(monkeypatch, [cand], min_support=7)
    assert len(calls) == 1
    assert result["skipped_low_support_candidates"] == 0


@pytest.mark.parametrize("sample_rate", [11025, 22050])
def test_offset_seconds_follow_sample_rate(monkeypatch, sample_rate):
    result, calls = run_reference(monkeypatch, [candidate(support=4, offset_samples=2048)],
                                  min_support=8, sample_rate=sample_rate)
    assert calls == []
    record = result["records"][0]
    assert record["offset_samples"] == 2048
    assert record["evidence"]["offset_samples"] == 2048
    assert record["offset_seconds"] == 2048 / sample_rate


def test_cancel_check_between_candidates_is_kept(tmp_path, monkeypatch):
    from acoustic_sync.runtime import Cancelled

    cancel_file = tmp_path / "cancel"
    result_holder = {}

    def cancel_after_first():
        cancel_file.write_text("stop")

    with pytest.raises(Cancelled):
        run_reference(monkeypatch, [candidate(support=9), candidate(support=9)],
                      min_support=8, cancel_path=str(cancel_file),
                      refine_side_effect=cancel_after_first)
    assert cancel_file.exists()


def test_confidence_default_and_explicit_min_support():
    assert inspect.signature(confidence).parameters["min_support"].default == DEFAULT_MIN_SUPPORT
    verification = {"verified": True, "reason": "verified", "overlap_seconds": 5.0,
                    "correlation": 0.4, "offset_spread_seconds": 0.01,
                    "verification_coverage": 1.0}
    weak = candidate(support=7, alternative_support=1)
    score, reason = confidence(weak, dict(verification))
    assert reason == "insufficient_evidence"
    assert score <= 49
    score, reason = confidence(weak, dict(verification), min_support=7)
    assert reason == "verified"
    strong = candidate(support=8, alternative_support=1)
    score, reason = confidence(strong, dict(verification))
    assert reason == "verified"
    score, reason = confidence(strong, dict(verification), min_support=9)
    assert reason == "insufficient_evidence"
    # Existing parameters and their order are preserved.
    parameters = list(inspect.signature(confidence).parameters)
    assert parameters == ["candidate", "verification", "minimum_overlap", "min_support"]


def test_support_gate_uses_parameter_not_literal():
    source = inspect.getsource(confidence)
    assert "support < min_support" in source
    assert "support < 8" not in source
    tasks_source = inspect.getsource(tasks.match_reference)
    assert 'candidate["support"] < min_support' in tasks_source
    assert "min_support=min_support" in tasks_source


def fake_candidates_from_supports(supports):
    def fake(index, stream_id, sample_rate, cancel):
        if stream_id != 1:
            return []
        return [candidate(support=support, offset_samples=512, alternative_support=0)
                for support in supports]
    return fake


@pytest.mark.parametrize("min_support,skipped,accepted", [
    (4, 0, 4), (5, 1, 3), (8, 2, 2), (9, 3, 1), (100000, 4, 0),
])
def test_engine_thresholds_statistics_and_schema(tmp_path, monkeypatch, min_support, skipped,
                                                  accepted):
    rate = RATE
    x = recording(3)
    paths = [tmp_path / "a.wav", tmp_path / "b.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths))
    monkeypatch.setattr(tasks, "candidates", fake_candidates_from_supports([4, 5, 8, 9]))
    monkeypatch.setattr(tasks, "refine", lambda cand, ref, other, r, cancel, fs: full_evidence(cand))
    config = Config(workers=1, fingerprint_cache_enabled=True,
                    fingerprint_cache_dir=str(tmp_path / "cache"), min_support=min_support,
                    confidence_threshold=70)
    sync = match(manifest, tmp_path / f"sync-{min_support}.json", config)
    assert sync["schema_version"] == "1.0"
    assert sync["config"]["min_support"] == min_support
    assert sync["statistics"]["skipped_low_support_candidates"] == skipped
    assert len(sync["matches"]) == 4
    skipped_records = [m for m in sync["matches"] if m["evidence"].get("verification_skipped")]
    assert len(skipped_records) == skipped
    assert sync["statistics"]["accepted_matches"] == accepted
    for record in skipped_records:
        assert record["accepted"] is False and record["confidence"] == 0.0
        assert record["reason"] == "insufficient_evidence"
        assert not SKIPPED_FORBIDDEN & set(record["evidence"])
    for record in sync["matches"]:
        if not record["evidence"].get("verification_skipped"):
            assert "score_components" in record["evidence"]
    validate(sync, "sync_map")


def test_engine_payload_carries_min_support_and_default_statistics(tmp_path, monkeypatch):
    from acoustic_sync.matching import engine as engine_module

    rate = RATE
    x = recording(4)
    paths = [tmp_path / "a.wav", tmp_path / "b.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[rate:rate + 2 * rate] * 0.6)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths))
    captured = []
    original = engine_module.run_tasks

    def recording_run(function, payloads, workers, cancel, on_result=None, initializer=None,
                      initargs=()):
        payloads = list(payloads)
        if function is engine_module.match_reference:
            captured.extend(payloads)
        return original(function, payloads, 1, cancel, on_result)

    monkeypatch.setattr(engine_module, "run_tasks", recording_run)
    sync = match(manifest, tmp_path / "sync.json",
                 Config(workers=1, fingerprint_cache_enabled=False))
    assert captured and all(p["min_support"] == 8 for p in captured)
    assert all("confidence_threshold" in p and "min_overlap" in p for p in captured)
    assert sync["statistics"]["skipped_low_support_candidates"] == 0
    assert sync["config"]["min_support"] == 8
    # A manifest fixture without a config block is accepted (old artifact compatibility).
    assert "config" not in manifest_for(paths)


def test_parallel_serial_identical_with_counter(tmp_path):
    rate = RATE
    x = recording(14)
    paths = [tmp_path / "master.wav", tmp_path / "clip-a.wav", tmp_path / "clip-b.wav",
             tmp_path / "unrelated.wav", tmp_path / "weak.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[round(2.1 * rate):round(8.1 * rate)] * 0.55)
    write_wav(paths[2], x[round(6.2 * rate):round(12.2 * rate)] * 0.6)
    write_wav(paths[3], recording(4, seed=6))
    write_wav(paths[4], x[round(2.1 * rate):round(2.6 * rate)] * 0.55)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths))
    serial = match(manifest, tmp_path / "serial.json",
                   Config(workers=1, fingerprint_cache_enabled=False, min_support=8))
    parallel = match(manifest, tmp_path / "parallel.json",
                     Config(workers=2, fingerprint_cache_enabled=False, min_support=8))
    assert serial["matches"] == parallel["matches"]
    assert serial["groups"] == parallel["groups"]
    assert serial["unmatched_clips"] == parallel["unmatched_clips"]
    assert (serial["statistics"]["skipped_low_support_candidates"]
            == parallel["statistics"]["skipped_low_support_candidates"])
    assert serial["statistics"]["skipped_low_support_candidates"] == 1
    assert serial["statistics"]["skipped_low_support_candidates"] == sum(
        1 for m in serial["matches"] if m["evidence"].get("verification_skipped"))


def test_cache_and_threshold_independence(tmp_path):
    rate = RATE
    x = recording(10)
    paths = [tmp_path / "master.wav", tmp_path / "clip.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[round(3.0 * rate):round(9.0 * rate)] * 0.55)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths))
    cache_dir = tmp_path / "cache"

    def config(min_support):
        return Config(workers=1, fingerprint_cache_dir=str(cache_dir), min_support=min_support)

    cold = match(manifest, tmp_path / "cold.json", config(8))
    keys = sorted(p.name for p in cache_dir.glob("*.npz"))
    assert len(keys) == 2
    warm = match(manifest, tmp_path / "warm.json", config(8))
    assert warm["statistics"]["fingerprint_cache_hits"] == 2
    assert warm["statistics"]["fingerprint_cache_misses"] == 0
    assert warm["matches"] == cold["matches"]
    assert (warm["statistics"]["skipped_low_support_candidates"]
            == cold["statistics"]["skipped_low_support_candidates"])
    strict = match(manifest, tmp_path / "strict.json", config(100000))
    assert sorted(p.name for p in cache_dir.glob("*.npz")) == keys
    assert strict["statistics"]["fingerprint_cache_hits"] == 2
    assert strict["statistics"]["skipped_low_support_candidates"] == len(strict["matches"])
    assert all(m["evidence"]["verification_skipped"] for m in strict["matches"])
    candidate_fields = CANDIDATE_KEYS - {"offset_samples"}
    assert [{k: v for k, v in m["evidence"].items() if k in candidate_fields}
            for m in strict["matches"]] == [
        {k: v for k, v in m["evidence"].items() if k in candidate_fields}
        for m in cold["matches"]]
    # The skipped record keeps the voted (bucket-aligned) offset; checked
    # records keep the refined offset.
    assert all(m["offset_samples"] % 512 == 0 for m in strict["matches"])


def test_min_support_four_keeps_full_diagnostics(tmp_path):
    rate = RATE
    x = recording(10)
    paths = [tmp_path / "master.wav", tmp_path / "clip.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[round(2.0 * rate):round(8.0 * rate)] * 0.55)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths))
    sync = match(manifest, tmp_path / "sync.json",
                 Config(workers=1, fingerprint_cache_enabled=False, min_support=4))
    assert sync["statistics"]["skipped_low_support_candidates"] == 0
    assert sync["matches"]
    for record in sync["matches"]:
        assert "verification_skipped" not in record["evidence"]
        assert "overlap_seconds" in record["evidence"]
        assert "verification_windows" in record["evidence"]
    assert sync["groups"]


def test_old_sync_map_without_new_fields_still_valid(tmp_path):
    rate = RATE
    x = recording(6)
    paths = [tmp_path / "a.wav", tmp_path / "b.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[rate:rate + 3 * rate] * 0.6)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths))
    sync = match(manifest, tmp_path / "sync.json",
                 Config(workers=1, fingerprint_cache_enabled=False))
    legacy = deepcopy(sync)
    del legacy["config"]["min_support"]
    del legacy["statistics"]["skipped_low_support_candidates"]
    for record in legacy["matches"]:
        record["evidence"].pop("verification_skipped", None)
    assert legacy["schema_version"] == "1.0"
    validate(legacy, "sync_map")
