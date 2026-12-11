"""t08: pipeline wiring — extract → transcribe → text-match → match → export.

Covers the three-stage end-to-end path with a FakeTranscriber, the R-015
fallback on/off search scope, R-018/R-020 narrowing of the acoustic search,
asr_mode="off" legacy behaviour (R-021/R-023), cooperative cancellation and
the progress.json stage sequence (including ``text_matching``).

These tests drive ``pipeline.run`` end-to-end, which shells out to ffmpeg for
extraction even on plain WAV inputs, so they skip when FFmpeg is unavailable
(same guard as the integration suite).
"""
import json
import shutil
import wave
from pathlib import Path

import pytest

from acoustic_sync import pipeline
from acoustic_sync.asr import ENGINE_FAKE, FakeTranscriber, Segment, Transcriber, TranscriptionResult
from acoustic_sync.config import Config
from acoustic_sync.pipeline import run
from acoustic_sync.runtime import Cancelled, Cancellation
from tests.fixtures.audio import recording, write_wav


def _config(tmp_path, **kwargs):
    kwargs.setdefault("cache_dir", str(tmp_path / "cache"))
    kwargs.setdefault("workers", 1)
    return Config(**kwargs)


def _ffmpeg_or_skip():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg unavailable")


def _source_dir(tmp_path, *samples):
    root = tmp_path / "input"
    root.mkdir(exist_ok=True)
    for index, audio in enumerate(samples):
        write_wav(root / f"src{index}.wav", audio)
    return root


class _LengthTranscriber(Transcriber):
    """ASR double whose text depends only on the reference frame count.

    The pipeline hands every source's extracted reference WAV to the same
    transcriber; keying the text on ``getnframes()`` gives each distinct
    source its own transcript without depending on file naming.
    """

    engine = ENGINE_FAKE

    def __init__(self, texts):
        self.texts = texts  # {nframes: text}
        self.calls = 0

    def transcribe(self, audio_path):
        self.calls += 1
        with wave.open(str(audio_path), "rb") as handle:
            nframes = handle.getnframes()
        text = self.texts[nframes]
        return TranscriptionResult("ru", nframes / 22050.0, (Segment(0.0, 1.0, text),))


def test_end_to_end_three_stages(tmp_path, monkeypatch):
    """Full pipeline with transcripts: stage 1 → text_matches.json → narrowed search."""
    _ffmpeg_or_skip()
    monkeypatch.chdir(tmp_path)
    master = recording(12)
    source = _source_dir(tmp_path, master, master[round(1.5 * 22050):round(7.5 * 22050)])
    transcriber = FakeTranscriber()

    report = run(source, tmp_path / "out.xml", _config(tmp_path), transcriber=transcriber)

    assert transcriber.calls == 2
    assert report["groups"] == 1
    assert report["unmatched"] == 0
    assert report["acoustic_fallback"] is False
    assert report["stages"]["text_matching_seconds"] >= 0.0

    # Stage 1 artifact + report block (R-029: cache hits/misses, model).
    assert (tmp_path / "transcripts.json").exists()
    assert report["transcription"]["cache_misses"] >= 1
    assert "model" in report["transcription"]

    # Stage 2 artifact: validated document with the configured parameters.
    document = json.loads((tmp_path / "text_matches.json").read_text())
    assert len(document["pairs"]) == 1
    assert document["parameters"]["min_similarity"] == 0.8
    assert document["statistics"]["window_count"] >= 1
    assert report["text_matching"]["sources"] == 2
    assert report["text_matching"]["pairs"] == 1
    assert report["text_matching"]["metric"] == document["parameters"]["metric"]
    assert report["text_matching"]["artifact_reused"] is False

    # Stage 3: the text pair narrows the search but the pair is confirmed.
    sync = json.loads((tmp_path / "sync_map.json").read_text())
    assert sync["statistics"]["reference_streams"] == 2
    assert any(record["accepted"] for record in sync["matches"])
    assert (tmp_path / "out.xml").exists()

    # R-022: an identical second run reuses both caches.
    transcriber.calls = 0
    report2 = run(source, tmp_path / "out2.xml", _config(tmp_path), transcriber=transcriber)
    assert transcriber.calls == 0  # stage 1 cache hit, no transcription
    assert report2["text_matching"]["artifact_reused"] is True


def test_strict_mode_rejects_text_pair_outside_window(tmp_path, monkeypatch):
    """R-018/R-020 default: a text pair the acoustics cannot confirm is rejected."""
    _ffmpeg_or_skip()
    monkeypatch.chdir(tmp_path)
    master = recording(12)
    # 2.345 s beyond the default text_pad_seconds=2.0 window → must be rejected.
    source = _source_dir(tmp_path, master, master[round(2.345 * 22050):round(7.345 * 22050)])

    report = run(source, tmp_path / "out.xml", _config(tmp_path), transcriber=FakeTranscriber())

    assert report["groups"] == 0
    assert report["unmatched"] == 2
    sync = json.loads((tmp_path / "sync_map.json").read_text())
    rejections = [record for record in sync["matches"]
                  if record["reason"] == "text_pair_not_confirmed_acoustically"]
    assert rejections and all(not record["accepted"] for record in rejections)
    assert "[NOT_SYNCED]" in (tmp_path / "out.xml").read_text()


def test_fallback_on_off_search_scope(tmp_path, monkeypatch):
    """R-015: OFF — sources without text pairs stay out of acoustics; ON — they join."""
    _ffmpeg_or_skip()
    monkeypatch.chdir(tmp_path)
    a = recording(12)                       # 264600 frames
    b = a[round(1.0 * 22050):]              # 242550 frames, same text as a
    c = a[:round(10 * 22050)]               # 220500 frames, different text
    source = _source_dir(tmp_path, a, b, c)
    transcriber = _LengthTranscriber({264600: "alpha beta gamma",
                                       242550: "alpha beta gamma",
                                       220500: "delta epsilon zeta"})

    report_off = run(source, tmp_path / "off.xml", _config(tmp_path), transcriber=transcriber)
    assert transcriber.calls == 3
    assert report_off["text_matching"]["pairs"] == 1          # only a↔b
    assert report_off["unmatched"] == 1                       # c excluded
    assert report_off["status"] == "partial"
    sync_off = json.loads((tmp_path / "sync_map.json").read_text())
    assert sync_off["statistics"]["reference_streams"] == 2

    report_on = run(source, tmp_path / "on.xml",
                    _config(tmp_path / "on", acoustic_fallback=True), transcriber=transcriber)
    assert report_on["acoustic_fallback"] is True
    assert report_on["unmatched"] == 0                         # c gets full search
    assert report_on["status"] == "completed"
    sync_on = json.loads((tmp_path / "sync_map.json").read_text())
    assert sync_on["statistics"]["reference_streams"] == 3


def test_asr_off_legacy_full_search(tmp_path, monkeypatch):
    """R-021/R-023: asr_mode="off" keeps the pre-text-path behaviour."""
    _ffmpeg_or_skip()
    monkeypatch.chdir(tmp_path)
    a = recording(8)
    source = _source_dir(tmp_path, a, a[round(1.0 * 22050):])

    report = run(source, tmp_path / "out.xml", _config(tmp_path, asr_mode="off"))

    assert not (tmp_path / "transcripts.json").exists()
    assert not (tmp_path / "text_matches.json").exists()
    assert "transcription" not in report
    assert "text_matching" not in report
    assert report["acoustic_fallback"] is False
    assert report["groups"] == 1
    assert report["unmatched"] == 0


def test_cancellation_writes_cancelled_report(tmp_path, monkeypatch):
    _ffmpeg_or_skip()
    monkeypatch.chdir(tmp_path)
    source = _source_dir(tmp_path, recording(3))
    cancel = Cancellation(tmp_path / "stop.flag")
    cancel.cancel()

    with pytest.raises(Cancelled):
        run(source, tmp_path / "out.xml", _config(tmp_path), cancel=cancel,
            transcriber=FakeTranscriber())

    report = json.loads((tmp_path / "run_report.json").read_text())
    assert report["status"] == "cancelled"


def test_progress_records_text_matching_stage(tmp_path, monkeypatch):
    _ffmpeg_or_skip()
    monkeypatch.chdir(tmp_path)
    source = _source_dir(tmp_path, recording(6), recording(5, seed=5))

    stages = []
    real_atomic_json = pipeline.atomic_json

    def recorder(path, document):
        if Path(path).name == "progress.json":
            stages.append(document["stage"])
        return real_atomic_json(path, document)

    monkeypatch.setattr(pipeline, "atomic_json", recorder)
    run(source, tmp_path / "out.xml", _config(tmp_path), transcriber=FakeTranscriber())

    assert "text_matching" in stages
    assert stages.index("transcribing") < stages.index("text_matching") < stages.index("fingerprinting")


def test_empty_stage2_result_does_not_fail_run(tmp_path, monkeypatch):
    """A single source yields no text pairs; the run must still complete."""
    _ffmpeg_or_skip()
    monkeypatch.chdir(tmp_path)
    source = _source_dir(tmp_path, recording(4))

    report = run(source, tmp_path / "out.xml", _config(tmp_path), transcriber=FakeTranscriber())

    document = json.loads((tmp_path / "text_matches.json").read_text())
    assert document["pairs"] == []
    assert report["text_matching"]["pairs"] == 0
    assert report["text_matching"]["sources"] == 1
    assert report["status"] in ("completed", "partial")