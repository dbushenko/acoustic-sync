"""Stage-1 ASR boundary tests: interface, deterministic double, LRU cache (t02)."""
import json
import sys

import pytest
from jsonschema import ValidationError

from acoustic_sync.asr import (ENGINE_FAKE, FakeTranscriber, TranscriptCache,
                               Transcriber, cache_key, create_transcriber,
                               make_document, warn_unexpected_language)
from acoustic_sync.config import Config
from acoustic_sync.contracts import VERSION


def entry(media_id="a", language="ru", text="привет", start_s=0.0, end_s=1.0, model="small"):
    return {"media_id": media_id, "file_path": f"/media/{media_id}.wav", "language": language,
            "engine": ENGINE_FAKE, "model": model, "device": "cpu", "sample_rate": 22050,
            "origin_samples": 0, "stream_index": 0, "duration_seconds": end_s,
            "segments": [{"start_s": start_s, "end_s": end_s, "text": text}],
            "statistics": {"segment_count": 1, "word_count": 0, "elapsed_seconds": 0.5}}


def document(media_id="a", **kwargs):
    return {"schema_version": VERSION, "transcripts": [entry(media_id, **kwargs)]}


# --- cache key (R-005) ---------------------------------------------------

def test_cache_key_is_deterministic():
    args = ("/media/a.wav", 1234, 5678, 22050, "faster-whisper", "small", "ru")
    assert cache_key(*args) == cache_key(*args)
    assert len(cache_key(*args)) == 64


@pytest.mark.parametrize("index", range(8))
def test_cache_key_changes_with_every_component(index):
    args = ["/media/a.wav", 1234, 5678, 22050, "faster-whisper", "small", "ru", VERSION]
    changed = list(args)
    changed[index] = f"{args[index]}-x" if isinstance(args[index], str) else args[index] + 1
    assert cache_key(*args) != cache_key(*changed)


# --- cache behaviour (R-005, R-006) ---------------------------------------

def test_cache_hit_returns_validated_document(tmp_path):
    cache = TranscriptCache(tmp_path / "cache")
    doc = document()
    assert cache.put(cache_key("a", 1, 1, 22050, "e", "small", "ru"), doc) is True
    assert cache.get(cache_key("a", 1, 1, 22050, "e", "small", "ru")) == doc
    assert (cache.hits, cache.misses) == (1, 0)


def test_cache_miss_before_put_and_after_key_change(tmp_path):
    cache = TranscriptCache(tmp_path / "cache")
    key = cache_key("a", 1, 1, 22050, "e", "small", "ru")
    assert cache.get(key) is None
    cache.put(key, document())
    # Any component change must miss (path, size, mtime, rate, engine, model, language).
    assert cache.get(cache_key("b", 1, 1, 22050, "e", "small", "ru")) is None
    assert cache.get(cache_key("a", 2, 1, 22050, "e", "small", "ru")) is None
    assert cache.get(cache_key("a", 1, 2, 22050, "e", "small", "ru")) is None
    assert cache.get(cache_key("a", 1, 1, 11025, "e", "small", "ru")) is None
    assert cache.get(cache_key("a", 1, 1, 22050, "e", "small", "en")) is None
    assert cache.get(key) is not None  # original key still hits
    assert (cache.hits, cache.misses) == (1, 6)


def test_cache_evicts_lru_until_total_within_limit(tmp_path):
    cache = TranscriptCache(tmp_path / "cache", limit_bytes=0)
    keys = []
    for index in range(4):
        key = cache_key(f"m{index}", 100 + index, index, 22050, "e", "small", "ru")
        keys.append(key)
        cache.put(key, document(f"m{index}", text="x" * 100))  # uniform entry size
    entry_size = cache._entry_path(keys[0]).stat().st_size
    assert cache.total_bytes() == 4 * entry_size
    # Make m0 the least recently used, then cap the cache at three entries.
    import os
    os.utime(cache._entry_path(keys[0]), (0, 0))
    cache.limit_bytes = 3 * entry_size
    cache._evict()
    assert cache.total_bytes() == 3 * entry_size
    assert cache.get(keys[0]) is None  # oldest evicted
    assert cache.get(keys[3]) is not None  # newest kept


def test_cache_limit_zero_is_unlimited(tmp_path):
    cache = TranscriptCache(tmp_path / "cache", limit_bytes=0)
    for index in range(20):
        cache.put(cache_key(f"m{index}", index, index, 22050, "e", "small", "ru"),
                  document(f"m{index}"))
    assert cache.total_bytes() > 0
    assert len(list((tmp_path / "cache").glob("*.json"))) == 20


def test_cache_disabled_never_stores_or_reads(tmp_path):
    cache = TranscriptCache(tmp_path / "cache", enabled=False)
    key = cache_key("a", 1, 1, 22050, "e", "small", "ru")
    assert cache.put(key, document()) is False
    assert cache.get(key) is None
    assert not (tmp_path / "cache").exists()


def test_cache_corrupt_entry_is_a_miss_and_gets_removed(tmp_path):
    cache = TranscriptCache(tmp_path / "cache")
    key = cache_key("a", 1, 1, 22050, "e", "small", "ru")
    path = cache._entry_path(key)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert cache.get(key) is None
    assert not path.exists()


def test_cache_put_rejects_invalid_document(tmp_path):
    cache = TranscriptCache(tmp_path / "cache")
    bad = document()
    bad["transcripts"][0]["segments"][0]["start_s"] = -1.0
    with pytest.raises(ValidationError):
        cache.put(cache_key("a", 1, 1, 22050, "e", "small", "ru"), bad)
    assert cache.total_bytes() == 0


def test_clear_cache_removes_only_entries(tmp_path):
    cache = TranscriptCache(tmp_path / "cache")
    cache.put(cache_key("a", 1, 1, 22050, "e", "small", "ru"), document("a"))
    cache.put(cache_key("b", 2, 2, 22050, "e", "small", "ru"), document("b"))
    (tmp_path / "cache" / "keep.txt").write_text("media", encoding="utf-8")
    assert cache.clear() == 2
    assert cache.get(cache_key("a", 1, 1, 22050, "e", "small", "ru")) is None
    assert (tmp_path / "cache" / "keep.txt").exists()  # non-cache files untouched


def test_cache_survives_run_directories(tmp_path):
    # The cache lives outside the per-run temporary directory, so removing the
    # run directory (cleanup_temp) must not evict stored transcripts.
    cache = TranscriptCache(tmp_path / "persistent-cache")
    cache.put(cache_key("a", 1, 1, 22050, "e", "small", "ru"), document())
    run_dir = tmp_path / "tmp_audio" / "run-1"
    run_dir.mkdir(parents=True)
    (run_dir / "ref.wav").write_bytes(b"RIFF....")
    import shutil
    shutil.rmtree(run_dir)
    assert cache.get(cache_key("a", 1, 1, 22050, "e", "small", "ru")) is not None


# --- ASR interface and double (R-008, R-010, R-030) -------------------------

def test_transcriber_is_abstract():
    with pytest.raises(TypeError):
        Transcriber()


def test_fake_transcriber_is_deterministic_and_counted():
    double = FakeTranscriber()
    first = double.transcribe("/media/a.wav")
    second = double.transcribe("/media/a.wav")
    assert first == second  # R-010: identical text and timings
    assert double.calls == 2
    assert first.language == "ru"
    assert first.duration_seconds == 2.0
    assert [(s.start_s, s.end_s, s.text) for s in first.segments] == [(0.0, 1.0, "привет мир"), (1.0, 2.0, "привет мир")]


def test_fake_transcriber_words_and_validation():
    double = FakeTranscriber(with_words=True, segment_count=1)
    result = double.transcribe("x.wav")
    assert result.segments[0].words[0].text == "привет мир"
    with pytest.raises(ValueError):
        FakeTranscriber(segment_count=-1)


def test_create_transcriber_modes():
    assert create_transcriber(Config(asr_mode="off")) is None
    with pytest.raises(ValueError):
        create_transcriber(Config(asr_mode="nope"))


def test_importing_asr_does_not_require_faster_whisper(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # simulate absence
    import importlib
    import acoustic_sync.asr as asr_pkg
    importlib.reload(asr_pkg)
    assert create_transcriber(Config(asr_mode="off")) is None
    from acoustic_sync.asr.faster_whisper_backend import FasterWhisperTranscriber
    with pytest.raises(ImportError, match="faster-whisper"):
        FasterWhisperTranscriber()


def test_unexpected_language_warns_but_does_not_raise(caplog):
    import logging
    with caplog.at_level(logging.WARNING, logger="acoustic_sync.asr"):
        warn_unexpected_language("de")
        warn_unexpected_language("ru")
        warn_unexpected_language("auto")
    assert len(caplog.records) == 1
    assert "de" in caplog.records[0].getMessage()


def test_default_cache_dir_is_outside_run_temp():
    import os
    from acoustic_sync.config import DEFAULT_CACHE_DIR
    assert DEFAULT_CACHE_DIR.endswith(os.path.join(".acoustic-sync-cache", "transcripts"))
    assert "tmp_audio" not in DEFAULT_CACHE_DIR
