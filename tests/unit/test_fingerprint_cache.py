"""Persistent fingerprint cache behavior and engine reuse."""
from dataclasses import asdict
import os

import numpy as np
import pytest

from acoustic_sync.config import Config
from acoustic_sync.contracts import atomic_json
from acoustic_sync.matching.cache import (
    FingerprintCache, fingerprint_cache_key, read_fingerprints, write_fingerprints,
)
from acoustic_sync.matching.engine import match
from acoustic_sync.matching.fingerprints import settings_for_sample_rate
from tests.fixtures.audio import manifest_for, recording, write_wav


RATE = 22050


def key(parts):
    return fingerprint_cache_key(**parts)


def test_cache_key_is_deterministic_and_covers_inputs(tmp_path):
    path = tmp_path / "source.wav"
    settings = settings_for_sample_rate(RATE)
    base = {"source_path": path, "size": 123, "mtime_ns": 456, "stream_index": 0,
            "sample_rate": RATE, "settings": settings}
    value = key(base)
    assert len(value) == 64
    assert value == key(dict(base))
    assert value == key({**base, "settings": asdict(settings)})
    assert value != key({**base, "size": 124})
    assert value != key({**base, "mtime_ns": 457})
    assert value != key({**base, "stream_index": 1})
    assert value != key({**base, "sample_rate": 11025,
                         "settings": settings_for_sample_rate(11025)})
    changed = {**asdict(settings), "fanout": settings.fanout + 1}
    assert value != key({**base, "settings": changed})


def test_cache_roundtrip_corruption_and_disabled(tmp_path):
    cache = FingerprintCache(tmp_path / "cache")
    digest = "a" * 64
    hashes = np.array([11, 22, 33], dtype=np.int64)
    times = np.array([100, 200, 300], dtype=np.int64)
    assert cache.put(digest, hashes, times)
    first = cache.get(digest)
    assert first is not None
    assert np.array_equal(first[0], hashes)
    assert np.array_equal(first[1], times)
    assert cache.hits == 1

    path = cache.entry_path(digest)
    path.write_bytes(b"not a numpy archive")
    assert cache.get(digest) is None
    assert not path.exists()
    assert cache.misses == 1

    disabled = FingerprintCache(tmp_path / "disabled", enabled=False)
    assert disabled.get(digest) is None
    assert disabled.put(digest, hashes, times) is False
    assert not (tmp_path / "disabled").exists()


def test_cache_evict_removes_only_stale_temporary_writes(tmp_path):
    cache = FingerprintCache(tmp_path / "cache")
    cache.cache_dir.mkdir(parents=True)
    stale = cache.cache_dir / f".{'e' * 64}.npz.orphan.tmp"
    fresh = cache.cache_dir / f".{'f' * 64}.npz.active.tmp"
    stale.write_bytes(b"partial old write")
    fresh.write_bytes(b"partial active write")
    os.utime(stale, (1, 1))
    cache.evict()
    assert not stale.exists()
    assert fresh.exists()


def test_cache_rejects_corrupt_metadata_and_negative_values(tmp_path):
    path = tmp_path / "entry.npz"
    digest = "b" * 64
    write_fingerprints(path, digest, [1, 2], [3, 4])
    hashes, times = read_fingerprints(path, digest)
    assert hashes.tolist() == [1, 2]
    assert times.tolist() == [3, 4]
    with pytest.raises(ValueError):
        read_fingerprints(path, "c" * 64)
    with pytest.raises(ValueError):
        write_fingerprints(tmp_path / "bad.npz", digest, [-1], [1])
    with pytest.raises(ValueError):
        write_fingerprints(tmp_path / "bad.npz", digest, [1], [1, 2])


def test_cache_evicts_oldest_entries_to_limit(tmp_path):
    cache = FingerprintCache(tmp_path / "cache")
    digests = [str(i) * 64 for i in range(3)]
    for index, digest in enumerate(digests):
        assert cache.put(digest, np.array([index], dtype=np.int64), np.array([index], dtype=np.int64))
        path = cache.entry_path(digest)
        os.utime(path, (1_000_000_000 + index * 100, 1_000_000_000 + index * 100))
    entry_size = cache.entry_path(digests[0]).stat().st_size
    cache.limit_bytes = entry_size * 2
    removed = cache.evict()
    assert removed == 1
    assert not cache.entry_path(digests[0]).exists()
    assert cache.total_bytes() <= cache.limit_bytes

    unrelated = cache.cache_dir / "notes.npz"
    unrelated.write_bytes(b"not a fingerprint cache entry")
    assert cache.clear() == 2
    assert unrelated.exists()
    assert cache.total_bytes() == 0


def test_engine_reuses_and_recomputes_fingerprint_cache(tmp_path):
    x = recording(14)
    paths = [tmp_path / "master.wav", tmp_path / "clip.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[round(3.1 * RATE):round(10.1 * RATE)] * 0.55)
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths))
    cache_dir = tmp_path / "cache"
    config = Config(workers=2, fingerprint_cache_dir=str(cache_dir))

    first = match(manifest, tmp_path / "first.json", config)
    assert first["statistics"]["fingerprint_cache_hits"] == 0
    assert first["statistics"]["fingerprint_cache_misses"] == 2
    assert len(list(cache_dir.glob("*.npz"))) == 2

    second = match(manifest, tmp_path / "second.json", config)
    assert second["statistics"]["fingerprint_cache_hits"] == 2
    assert second["statistics"]["fingerprint_cache_misses"] == 0
    assert second["groups"] == first["groups"]
    assert second["unmatched_clips"] == first["unmatched_clips"]

    # A corrupt entry is removed and recomputed without changing the result.
    settings = asdict(settings_for_sample_rate(RATE))
    digest = fingerprint_cache_key(paths[0], paths[0].stat().st_size,
                                   paths[0].stat().st_mtime_ns, 0, RATE, settings)
    next(cache_dir.glob(f"{digest}.npz")).write_bytes(b"broken")
    third = match(manifest, tmp_path / "third.json", config)
    assert third["statistics"]["fingerprint_cache_hits"] == 1
    assert third["statistics"]["fingerprint_cache_misses"] == 1
    assert third["groups"] == first["groups"]


def test_cli_cache_flags_and_clear_cache(tmp_path):
    from acoustic_sync.cli import main, parser
    cache = FingerprintCache(tmp_path / "cache")
    digest = "d" * 64
    cache.put(digest, np.array([1], dtype=np.int64), np.array([2], dtype=np.int64))
    args = parser().parse_args(["match", "--manifest", "manifest.json", "--sync_map", "map.json",
                                "--fingerprint-cache-dir", str(tmp_path / "elsewhere"),
                                "--no-fingerprint-cache"])
    assert args.fingerprint_cache_enabled is False
    assert args.fingerprint_cache_dir == tmp_path / "elsewhere"
    assert main(["clear-cache", "--fingerprint-cache-dir", str(tmp_path / "cache")]) == 0
    assert cache.total_bytes() == 0
