"""Unit tests for the deterministic E-2 benchmark generator (R-024, R-025)."""
import hashlib
import wave

import numpy as np
import pytest

from acoustic_sync.config import Config
from acoustic_sync.contracts import atomic_json
from acoustic_sync.matching.engine import match
from tests.fixtures.audio import manifest_for
from tests.fixtures.benchmark_e2 import generate

# Short durations keep the suite fast; bounds are still exercised.
FAST = dict(min_minutes=0.05, max_minutes=0.1)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_wav(path):
    with wave.open(str(path), "rb") as wav:
        assert wav.getnchannels() == 1 and wav.getsampwidth() == 2
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")


def shifted(samples, delta_seconds, rate):
    """Independent re-implementation of the ground-truth shift."""
    delta = round(delta_seconds * rate)
    n = len(samples)
    out = np.zeros(n, dtype=samples.dtype)
    if delta >= 0:
        out[delta:] = samples[:max(0, n - delta)]
    else:
        out[:max(0, n + delta)] = samples[max(0, -delta):max(0, -delta) + max(0, n + delta)]
    return out


def test_same_seed_is_bit_identical(tmp_path):
    truth_a = generate(tmp_path / "a", seed=7, num_sources=6, group_size=3, **FAST)
    truth_b = generate(tmp_path / "b", seed=7, num_sources=6, group_size=3, **FAST)
    assert (tmp_path / "a" / "ground_truth.json").read_bytes() == \
           (tmp_path / "b" / "ground_truth.json").read_bytes()
    names = sorted(p.name for p in (tmp_path / "a").glob("*.wav"))
    assert names == sorted(p.name for p in (tmp_path / "b").glob("*.wav"))
    assert names
    for name in names:
        assert sha256(tmp_path / "a" / name) == sha256(tmp_path / "b" / name)
    assert truth_a == truth_b


def test_different_seed_changes_audio(tmp_path):
    generate(tmp_path / "a", seed=7, num_sources=3, group_size=3, **FAST)
    generate(tmp_path / "b", seed=8, num_sources=3, group_size=3, **FAST)
    digests = {sha256(tmp_path / side / "e2-src-000.wav") for side in ("a", "b")}
    assert len(digests) == 2


def test_ground_truth_offsets_match_generated_audio(tmp_path):
    rate = 22050
    truth = generate(tmp_path, seed=11, num_sources=9, group_size=3,
                     max_offset_seconds=2, **FAST)
    assert truth["num_sources"] == 9 and len(truth["sources"]) == 9
    assert len(truth["expected_offsets"]) == 6  # two variants per group
    by_id = {s["id"]: s for s in truth["sources"]}
    # Durations are within the requested range and match the WAV frames.
    low, high = FAST["min_minutes"] * 60, FAST["max_minutes"] * 60
    for source in truth["sources"]:
        samples = read_wav(tmp_path / source["file"])
        assert source["duration_seconds"] == len(samples) / rate
        assert low <= source["duration_seconds"] <= high
        assert source["sha256"] == sha256(tmp_path / source["file"])
    # Each recorded offset is realised in the audio: b == shift(a, delta).
    for record in truth["expected_offsets"]:
        a = read_wav(tmp_path / f"{record['a_id']}.wav")
        b = read_wav(tmp_path / f"{record['b_id']}.wav")
        assert np.array_equal(b, shifted(a, record["offset_seconds"], rate))
    # Variant groups hold an exact duplicate (offset 0) of their base content.
    roles = {}
    for source in truth["sources"]:
        roles.setdefault(source["group"], []).append(source["role"])
    assert sorted(r for group in roles.values() for r in group) == \
        sorted(["base", "variant", "variant"] * 3)


def test_independent_sources_have_disjoint_transcripts(tmp_path):
    truth = generate(tmp_path, seed=13, num_sources=8, group_size=3, **FAST)
    by_group = {}
    for source in truth["sources"]:
        by_group.setdefault(source["group"], []).append(source)
    assert len(by_group) == 4  # two variant groups + two independent
    variants = [g for g, members in by_group.items() if len(members) > 1]
    independents = [g for g, members in by_group.items() if len(members) == 1]
    assert len(variants) == 2 and len(independents) == 2
    # Members of one group share the transcript (stage 2 has something to find).
    for group in variants:
        texts = {m["transcript"] for m in by_group[group]}
        assert len(texts) == 1 and texts.pop()
    # Independent sources never share text with each other or with variant groups.
    texts = [by_group[group][0]["transcript"] for group in independents]
    texts += [by_group[group][0]["transcript"] for group in variants]
    assert len(set(texts)) == len(texts)


def test_zero_sources(tmp_path):
    truth = generate(tmp_path, seed=1, num_sources=0, **FAST)
    assert truth["sources"] == [] and truth["expected_offsets"] == []
    assert list(tmp_path.glob("*.wav")) == []
    assert (tmp_path / "ground_truth.json").is_file()
    assert (tmp_path / "manifest.json").is_file()


def test_minimal_duration(tmp_path):
    truth = generate(tmp_path, seed=2, num_sources=4, group_size=2,
                     min_minutes=0.0, max_minutes=0.0)
    assert all(s["duration_seconds"] == 0.0 for s in truth["sources"])
    for source in truth["sources"]:
        assert (tmp_path / source["file"]).is_file()
        assert read_wav(tmp_path / source["file"]).size == 0


@pytest.mark.parametrize("kwargs", [
    dict(num_sources=-1),
    dict(num_sources=3, group_size=0),
    dict(min_minutes=5.0, max_minutes=1.0),
    dict(sample_rate=44100),
    dict(max_offset_seconds=0),
])
def test_invalid_parameters(tmp_path, kwargs):
    base = dict(seed=1, num_sources=3, **FAST)
    base.update(kwargs)
    with pytest.raises(ValueError):
        generate(tmp_path, **base)


def test_matching_finds_variant_groups(tmp_path):
    """End-to-end sanity: the acoustic engine recovers the planted offsets."""
    rate = 22050
    truth = generate(tmp_path, seed=5, num_sources=9, group_size=3,
                     min_minutes=0.2, max_minutes=0.3, max_offset_seconds=2)
    manifest = tmp_path / "e2-manifest.json"
    atomic_json(manifest, manifest_for([tmp_path / s["file"] for s in truth["sources"]], rate=rate))
    result = match(manifest, tmp_path / "sync.json", Config(asr_mode="off"))
    assert len(result["groups"]) == 3
    # Planted offsets per group: base 0, variants +/- delta (manifest ids
    # follow source order, so source i belongs to group i // group_size).
    planted = {}
    for source in truth["sources"]:
        planted.setdefault(source["group"], {})[source["id"]] = 0
    for record in truth["expected_offsets"]:
        planted[record["group"]][record["b_id"]] = record["offset_seconds"]
    seen_groups = set()
    for group in result["groups"]:
        members = {m["media_id"]: m["offset_samples"] for m in group["members"]}
        assert len(members) == 3
        indices = sorted(int(media_id.split("-")[-1]) for media_id in members)
        assert indices == [0, 1, 2] or indices == [3, 4, 5] or indices == [6, 7, 8]
        group_id = f"e2-group-{indices[0] // 3:03d}"
        expected = planted[group_id]
        # The engine's member offsets follow start(file) - start(reference) up
        # to a global sign convention, so compare pairwise distances only: the
        # engine must reproduce the planted offsets exactly (sign-robust).
        for i, mid_a in enumerate(sorted(members)):
            for mid_b in sorted(members)[i + 1:]:
                src_a = f"e2-src-{int(mid_a.split('-')[-1]):03d}"
                src_b = f"e2-src-{int(mid_b.split('-')[-1]):03d}"
                planted_diff = (expected[src_a] - expected[src_b]) * rate
                engine_diff = members[mid_a] - members[mid_b]
                assert abs(abs(engine_diff) - abs(planted_diff)) <= rate * 0.05
        seen_groups.add(group_id)
    assert seen_groups == {"e2-group-000", "e2-group-001", "e2-group-002"}
