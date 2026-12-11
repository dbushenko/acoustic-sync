"""t07: narrowing the acoustic search with stage-2 text pairs (R-018..R-021)."""
import numpy as np
import pytest
from acoustic_sync.config import Config
from acoustic_sync.contracts import atomic_json
from acoustic_sync.matching import engine
from acoustic_sync.matching.engine import match
from acoustic_sync.matching.narrowing import pair_windows, unconfirmed_rejections
from tests.fixtures.audio import recording, write_wav, manifest_for


def text_pair(a_id, a_start_s, b_id, b_start_s, similarity=0.9):
    return {"a_id": a_id, "a_start_s": a_start_s, "a_end_s": a_start_s + 2.0,
            "b_id": b_id, "b_start_s": b_start_s, "b_end_s": b_start_s + 2.0,
            "similarity": similarity, "metric": "test"}


@pytest.fixture
def sources(tmp_path):
    """media-0/master1 identical, media-2 unrelated, media-3 a 3s-delayed clip of media-0."""
    rate = 22050
    x = recording(22, rate)
    paths = [tmp_path / name for name in ("master0.wav", "master1.wav", "unrelated.wav", "clip.wav")]
    write_wav(paths[0], x, rate)
    write_wav(paths[1], x, rate)
    write_wav(paths[2], recording(5, rate, seed=6), rate)
    write_wav(paths[3], x[round(3*rate):round(10*rate)], rate)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths, rate))
    return manifest, paths


def test_narrowing_limits_indexed_streams_and_matches(sources, tmp_path):
    manifest, _ = sources
    full = match(manifest, tmp_path / "full.json", Config())
    narrowed = match(manifest, tmp_path / "narrow.json", Config(),
                     text_pairs=[text_pair("media-0", 5.0, "media-1", 5.0)])
    assert len(narrowed["groups"]) == 1
    assert {m["media_id"] for m in narrowed["groups"][0]["members"]} == {"media-0", "media-1"}
    # The full search fingerprints every reference stream; narrowing fingerprints only participants.
    assert narrowed["statistics"]["reference_streams"] == 2 < full["statistics"]["reference_streams"] == 4
    assert narrowed["statistics"]["fingerprints"] < full["statistics"]["fingerprints"]
    # No record for a source pair outside the artifact.
    assert not [m for m in narrowed["matches"]
                if {m["a_id"], m["b_id"]} & {"media-2", "media-3"}]
    assert {m["media_id"] for m in narrowed["unmatched_clips"]} == {"media-2", "media-3"}
    # The text-named identical pair is still accepted by the unchanged gates.
    assert any(m["accepted"] for m in narrowed["matches"])


def test_narrowing_bounds_refined_windows(sources, tmp_path, monkeypatch):
    manifest, _ = sources
    calls = []
    real_refine = engine.refine

    def counting_refine(candidate, ref, other, sample_rate, cancel, frame_seconds):
        calls.append((ref["media_id"], other["media_id"], candidate["offset_samples"]))
        return real_refine(candidate, ref, other, sample_rate, cancel, frame_seconds)

    monkeypatch.setattr(engine, "refine", counting_refine)
    full = match(manifest, tmp_path / "full.json", Config())
    full_calls = list(calls)
    calls.clear()
    pad = round(2.0 * 22050)
    # A pair naming media-0 and media-3 with a 3s text-implied delay must keep
    # refinement inside +/-pad of the predicted offset only.
    narrowed = match(manifest, tmp_path / "narrow.json", Config(),
                     text_pairs=[text_pair("media-3", 0.0, "media-0", 3.0)])
    narrowed_calls = list(calls)
    assert narrowed_calls, "refinement must still run for the text-named pair"
    assert len(narrowed_calls) <= len(full_calls)
    assert all({a, b} == {"media-0", "media-3"} for a, b, _ in narrowed_calls)
    assert any({a, b} == {"media-0", "media-3"} for a, b, _ in full_calls)
    # centre of (a_start - b_start) * rate = (0 - 3) * rate; orientation (media-3 -> media-0)
    # sees the negation, and every checked candidate stays within the pad window.
    assert all(abs(offset + round(3.0 * 22050)) <= pad for _, _, offset in narrowed_calls)
    assert narrowed["statistics"]["fingerprints"] < full["statistics"]["fingerprints"]


def test_misaligned_text_pair_is_recorded_as_rejected(sources, tmp_path):
    manifest, _ = sources
    # media-0 and media-2 are acoustically unrelated; the text pair wrongly claims
    # they correspond. The pair must surface as a rejected match, never vanish.
    result = match(manifest, tmp_path / "s.json", Config(),
                   text_pairs=[text_pair("media-0", 5.0, "media-2", 10.0)])
    records = [m for m in result["matches"] if {m["a_id"], m["b_id"]} == {"media-0", "media-2"}]
    assert records and all(not m["accepted"] for m in records)
    assert all(m["reason"] for m in records)
    assert not result["groups"]
    # Only the text-named pair was searched; every other source stays unmatched.
    assert {m["media_id"] for m in result["unmatched_clips"]} == {"media-0", "media-1", "media-2", "media-3"}


def test_boundary_window_beyond_duration_is_not_checked(sources, tmp_path, monkeypatch):
    manifest, _ = sources
    calls = []
    real_refine = engine.refine
    monkeypatch.setattr(engine, "refine",
                        lambda *a, **k: calls.append(a) or real_refine(*a, **k))
    # b_start_s=50s exceeds media-3's duration; the window around the wrong
    # prediction absorbs every real candidate, so refinement never runs.
    result = match(manifest, tmp_path / "s.json", Config(),
                   text_pairs=[text_pair("media-0", 0.0, "media-3", 50.0)])
    assert not calls
    assert not result["groups"]
    records = [m for m in result["matches"] if {m["a_id"], m["b_id"]} == {"media-0", "media-3"}]
    assert records and all(not m["accepted"] for m in records)


def test_empty_text_pairs_preserve_full_search(sources, tmp_path):
    manifest, _ = sources
    full = match(manifest, tmp_path / "a.json", Config())
    for pairs in ([], None):
        empty = match(manifest, tmp_path / "b.json", Config(), text_pairs=pairs)
        assert empty["matches"] == full["matches"]
        assert empty["groups"] == full["groups"]
        assert empty["unmatched_clips"] == full["unmatched_clips"]
        assert empty["statistics"]["fingerprints"] == full["statistics"]["fingerprints"]


def test_narrowed_matching_is_deterministic(sources, tmp_path):
    manifest, _ = sources
    pairs = [text_pair("media-0", 5.0, "media-1", 5.0), text_pair("media-0", 0.0, "media-3", 3.0)]
    first = match(manifest, tmp_path / "a.json", Config(), text_pairs=pairs)
    second = match(manifest, tmp_path / "b.json", Config(), text_pairs=pairs)
    assert first["matches"] == second["matches"]
    assert first["groups"] == second["groups"]


def test_acoustic_fallback_restores_full_search(sources, tmp_path):
    manifest, _ = sources
    pairs = [text_pair("media-0", 5.0, "media-1", 5.0)]
    full = match(manifest, tmp_path / "full.json", Config())
    fallback = match(manifest, tmp_path / "fb.json", Config(acoustic_fallback=True), text_pairs=pairs)
    assert fallback["statistics"]["reference_streams"] == full["statistics"]["reference_streams"] == 4
    assert fallback["statistics"]["fingerprints"] == full["statistics"]["fingerprints"]
    # Sources without text matches still get the full, un-narrowed search.
    assert fallback["groups"] == full["groups"]
    assert {m["media_id"] for m in fallback["unmatched_clips"]} == {"media-2"}


def test_text_similarity_does_not_affect_confidence(sources, tmp_path):
    manifest, _ = sources
    pairs = [text_pair("media-0", 5.0, "media-1", 5.0, similarity=0.99)]
    low = match(manifest, tmp_path / "a.json", Config(),
                text_pairs=[text_pair("media-0", 5.0, "media-1", 5.0, similarity=0.01)])
    high = match(manifest, tmp_path / "b.json", Config(), text_pairs=pairs)
    assert low["matches"] == high["matches"]
    assert low["groups"] == high["groups"]


def test_lowering_threshold_does_not_cancel_gates(tmp_path):
    rate = 22050
    phrase = recording(5, rate)
    paths = [tmp_path / "repeated.wav", tmp_path / "excerpt.wav"]
    write_wav(paths[0], np.tile(phrase, 4), rate)
    write_wav(paths[1], phrase[rate:4*rate], rate)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths, rate))
    result = match(manifest, tmp_path / "s.json", Config(confidence_threshold=0),
                   text_pairs=[text_pair("media-0", 0.0, "media-1", 0.0)])
    assert not result["groups"]
    assert len(result["unmatched_clips"]) == 2


def test_pair_windows_orientation_and_sign():
    windows = pair_windows([{"a_id": "A", "b_id": "B", "a_start_s": 5.0, "b_start_s": 3.0}], 1000, 1.0)
    assert windows[("A", "B")] == [(1000, 3000)]
    assert windows[("B", "A")] == [(-3000, -1000)]
    # Self-pairs are forbidden by the artifact contract and ignored.
    assert pair_windows([{"a_id": "A", "b_id": "A", "a_start_s": 0.0, "b_start_s": 0.0}], 1000, 1.0) == {}
    # Zero pad collapses the window to the predicted offset.
    zero = pair_windows([{"a_id": "A", "b_id": "B", "a_start_s": 2.0, "b_start_s": 0.0}], 1000, 0.0)
    assert zero[("A", "B")] == [(2000, 2000)]


def test_unconfirmed_rejections_only_for_unconfirmed_pairs():
    pairs = [{"a_id": "A", "b_id": "B", "a_start_s": 0.0, "b_start_s": 1.0},
             {"a_id": "C", "b_id": "D", "a_start_s": 0.0, "b_start_s": 0.0}]
    matches = [{"a_id": "C", "b_id": "D", "accepted": False, "confidence": 0}]
    rejections = unconfirmed_rejections(pairs, matches, 1000)
    assert [r["a_id"] for r in rejections] == ["A"]
    assert rejections[0]["accepted"] is False and rejections[0]["reason"]
    assert rejections[0]["offset_samples"] == -1000


def test_config_validates_text_pad_seconds():
    assert Config(text_pad_seconds=0).text_pad_seconds == 0
    assert Config(text_pad_seconds=5).text_pad_seconds == 5
    assert Config(text_pad_seconds=2.5).text_pad_seconds == 2.5
    for bad in (-1, True, "2.0", None, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            Config(text_pad_seconds=bad)
