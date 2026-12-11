"""Stage-1 transcription integration (t03): coverage, isolation, cancellation, cache."""
import json
import shutil

import pytest

from acoustic_sync.asr import ENGINE_FAKE, FakeTranscriber, TranscriptCache
from acoustic_sync.asr.stage import transcribe_stage
from acoustic_sync.config import Config
from acoustic_sync.contracts import VERSION, validate
from acoustic_sync.pipeline import run
from acoustic_sync.runtime import Cancelled, Cancellation
from tests.fixtures.audio import write_wav


def make_config(tmp_path, **overrides):
    overrides.setdefault("asr_mode", "off")  # keep tests free of the real backend
    return Config(cache_dir=str(tmp_path / "cache"), **overrides)


def source_entry(identity, path, stream_count=1):
    stat = path.stat()
    references = [{"id": f"{identity}:{i}", "stream_index": i, "wav_path": str(path.resolve()),
                   "sample_rate": 22050, "origin_samples": 0} for i in range(stream_count)]
    return {"id": identity, "file_path": str(path.resolve()), "relative_path": path.name,
            "status": "ready", "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
            "references": references}


def write_sources(tmp_path, names=(), streams=None):
    paths = {}
    for name in names:
        stream_count = (streams or {}).get(name, 1)
        path = tmp_path / "input" / name
        write_wav(path, [0.0] * 100)
        paths[name] = path
    return paths


class FailingOn(FakeTranscriber):
    """Raises for specific reference paths to exercise R-007 isolation."""

    def __init__(self, fail_paths, **kwargs):
        super().__init__(**kwargs)
        self.fail_paths = {str(p) for p in fail_paths}

    def transcribe(self, audio_path):
        if str(audio_path) in self.fail_paths:
            raise RuntimeError("corrupt reference")
        return super().transcribe(audio_path)


class CancellingOnFirst(FakeTranscriber):
    def __init__(self, cancel, **kwargs):
        super().__init__(**kwargs)
        self._cancel = cancel

    def transcribe(self, audio_path):
        self._cancel.cancel()
        return super().transcribe(audio_path)


# --- coverage and progress (R-001) -----------------------------------------

def test_transcribe_covers_every_source_with_references(tmp_path):
    paths = write_sources(tmp_path, ["a.wav", "b.wav"])
    manifest = {"media": [source_entry("media-0", paths["a.wav"]),
                          source_entry("media-1", paths["b.wav"], stream_count=2),
                          {"id": "media-2", "file_path": "/gone.wav", "relative_path": "gone.wav",
                           "status": "error", "size": 0, "mtime_ns": 0, "references": []},
                          {"id": "media-3", "file_path": "/silent.wav", "relative_path": "silent.wav",
                           "status": "no_audio", "size": 0, "mtime_ns": 0, "references": []}]}
    double = FakeTranscriber(language="ru", text="привет мир", segment_count=2, with_words=True)
    cache = TranscriptCache(tmp_path / "cache")
    seen = []
    summary = transcribe_stage(manifest, make_config(tmp_path), double, cache,
                               progress=lambda stage, completed, total, message:
                               seen.append((stage, completed, total)))
    assert summary["failures"] == []
    assert summary["sources"] == 2
    assert double.calls == 3  # one reference for a.wav, two for b.wav
    assert len(summary["entries"]) == 3
    assert {(e["media_id"], e["stream_index"]) for e in summary["entries"]} == {
        ("media-0", 0), ("media-1", 0), ("media-1", 1)}
    assert all(e["engine"] == ENGINE_FAKE and e["model"] == "none" for e in summary["entries"])
    assert validate(summary["document"], "transcript")["schema_version"] == VERSION
    # progress reports the "transcribing" stage with completed/total (R-023)
    assert seen and all(stage == "transcribing" for stage, _, _ in seen)
    assert seen[-1][1] == seen[-1][2] == 2


# --- per-source error isolation (R-007) ------------------------------------

def test_asr_error_on_one_source_does_not_fail_run(tmp_path):
    paths = write_sources(tmp_path, ["a.wav", "b.wav", "c.wav"])
    manifest = {"media": [source_entry(f"media-{i}", path)
                          for i, path in enumerate(paths.values())]}
    double = FailingOn({paths["b.wav"]}, language="ru")
    cache = TranscriptCache(tmp_path / "cache")
    summary = transcribe_stage(manifest, make_config(tmp_path), double, cache)
    assert len(summary["failures"]) == 1
    failure = summary["failures"][0]
    assert failure["file_path"] == str(paths["b.wav"].resolve())
    assert "RuntimeError" in failure["error"] and "corrupt reference" in failure["error"]
    assert {e["media_id"] for e in summary["entries"]} == {"media-0", "media-2"}
    assert double.calls == 2


def test_failed_source_is_not_cached(tmp_path):
    paths = write_sources(tmp_path, ["a.wav", "b.wav"])
    manifest = {"media": [source_entry(f"media-{i}", path)
                          for i, path in enumerate(paths.values())]}
    config = make_config(tmp_path)
    cache = TranscriptCache(tmp_path / "cache")
    first = transcribe_stage(manifest, config, FailingOn({paths["b.wav"]}), cache)
    assert len(first["failures"]) == 1
    second = transcribe_stage(manifest, config, FailingOn({paths["b.wav"]}), cache)
    assert second["cache_hits"] == 1  # only the successful source hit the cache
    assert len(second["failures"]) == 1  # the failed source retried again


# --- cooperative cancellation ------------------------------------------------

def test_cancellation_propagates_from_transcriber(tmp_path):
    paths = write_sources(tmp_path, ["a.wav", "b.wav"])
    manifest = {"media": [source_entry(f"media-{i}", path)
                          for i, path in enumerate(paths.values())]}
    cancel = Cancellation()
    double = CancellingOnFirst(cancel, language="ru")
    with pytest.raises(Cancelled):
        transcribe_stage(manifest, make_config(tmp_path, workers=1), double,
                         TranscriptCache(tmp_path / "cache"), cancel=cancel)
    assert cancel.event.is_set()


def test_cancellation_before_first_reference(tmp_path):
    paths = write_sources(tmp_path, ["a.wav"])
    manifest = {"media": [source_entry("media-0", paths["a.wav"])]}
    cancel = Cancellation()
    cancel.cancel()
    double = FakeTranscriber()
    with pytest.raises(Cancelled):
        transcribe_stage(manifest, make_config(tmp_path), double,
                         TranscriptCache(tmp_path / "cache"), cancel=cancel)
    assert double.calls == 0


# --- transcript cache (R-005) -------------------------------------------------

def test_cache_hit_on_rerun(tmp_path):
    paths = write_sources(tmp_path, ["a.wav", "b.wav"])
    manifest = {"media": [source_entry(f"media-{i}", path)
                          for i, path in enumerate(paths.values())]}
    config = make_config(tmp_path)
    first = transcribe_stage(manifest, config, FakeTranscriber(), TranscriptCache(tmp_path / "cache"))
    assert first["cache_hits"] == 0
    second_double = FakeTranscriber()
    second = transcribe_stage(manifest, config, second_double,
                              TranscriptCache(tmp_path / "cache"))
    assert second_double.calls == 0
    assert second["cache_hits"] == 2 and second["cache_misses"] == 0
    assert [e["media_id"] for e in second["entries"]] == [e["media_id"] for e in first["entries"]]


def test_cache_hit_requires_matching_source(tmp_path):
    paths = write_sources(tmp_path, ["a.wav", "b.wav"])
    manifest = {"media": [source_entry(f"media-{i}", path)
                          for i, path in enumerate(paths.values())]}
    config = make_config(tmp_path)
    cache = TranscriptCache(tmp_path / "cache")
    first = transcribe_stage(manifest, config, FakeTranscriber(), cache)
    touched = manifest["media"][1].copy()
    touched["mtime_ns"] += 1_000_000  # file changed between runs
    changed = {"media": [manifest["media"][0], touched]}
    second = transcribe_stage(changed, config, FakeTranscriber(), cache)
    assert second["cache_hits"] == 1
    assert second["cache_misses"] - first["cache_misses"] == 1


# --- pipeline wiring ---------------------------------------------------------------

def test_pipeline_reports_cancelled_without_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_wav(tmp_path / "input" / "a.wav", [0.0] * 100)
    cancel = Cancellation()
    cancel.cancel()
    with pytest.raises(Cancelled):
        run(tmp_path / "input", tmp_path / "output" / "timeline.xml",
            make_config(tmp_path), cancel)
    report = json.loads((tmp_path / "output" / "run_report.json").read_text())
    assert report["status"] == "cancelled"


def test_pipeline_asr_off_skips_transcription(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg unavailable")
    monkeypatch.chdir(tmp_path)
    write_wav(tmp_path / "input" / "a.wav", [0.0] * 100)
    report = run(tmp_path / "input", tmp_path / "output" / "timeline.xml", make_config(tmp_path))
    assert "transcription" not in report
    assert "transcription_seconds" not in report["stages"]
    assert not (tmp_path / "output" / "transcripts.json").exists()
