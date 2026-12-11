import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET
import pytest
from acoustic_sync.asr import FakeTranscriber
from acoustic_sync.config import Config
from acoustic_sync.pipeline import run
from acoustic_sync.timeline import export_xml
from tests.fixtures.audio import recording, write_wav


@pytest.mark.ffmpeg
def test_end_to_end_originals_and_cleanup(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg unavailable")
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "input"
    source.mkdir()
    x = recording(12)
    master = source/"master.wav"
    write_wav(master, x)
    scratch = tmp_path/"scratch.wav"
    # Offset must stay within the default text_pad_seconds=2.0 window: with
    # identical transcripts stage 2 predicts offset 0 and R-018 narrowing
    # rejects anything beyond the pad (R-020 → [NOT_SYNCED]).
    write_wav(scratch, x[round(1.5*22050):round(7.5*22050)])
    subprocess.run(["ffmpeg", "-v","error","-f","lavfi","-i","color=c=blue:s=160x90:r=25:d=5",
                    "-i",str(scratch),"-c:v","mpeg4","-c:a","aac","-shortest",str(source/"camera.mp4")],check=True)
    write_wav(source/"orphan.wav", recording(2, seed=777))
    double = FakeTranscriber(language="ru", text="привет мир", segment_count=2)
    report = run(source, tmp_path/"output"/"timeline.xml",
                  Config(cache_dir=str(tmp_path/"cache")), transcriber=double)
    assert report["groups"] == 1
    assert report["unmatched"] == 1
    assert not (tmp_path/"tmp_audio").exists()
    # Stage 1 (t03): every source with a reference is transcribed once.
    manifest = json.loads((tmp_path/"output"/"media_manifest.json").read_text())
    expected = sum(len(m["references"]) for m in manifest["media"] if m["status"] != "error")
    assert expected >= 1
    assert double.calls == expected
    assert report["transcription"]["sources"] == sum(1 for m in manifest["media"] if m["status"] != "error")
    assert report["failed_media"] == []
    transcripts = json.loads((tmp_path/"output"/"transcripts.json").read_text())
    assert len(transcripts["transcripts"]) == expected
    assert {(t["media_id"], t["stream_index"]) for t in transcripts["transcripts"]} == {
        (m["id"], r["stream_index"]) for m in manifest["media"] if m["status"] != "error"
        for r in m["references"]}
    sync = json.loads((tmp_path/"output"/"sync_map.json").read_text())
    export_xml(sync, tmp_path/"output"/"again.xml", "30000/1001")
    root = ET.parse(tmp_path/"output"/"again.xml")
    assert {c.findtext("name") for c in root.findall(".//sequence//clipitem")} == {"camera.mp4", "master.wav", "orphan.wav"}
    assert any("[NOT_SYNCED]" in (m.findtext("name") or "") for m in root.findall("sequence/marker"))
    assert len(list(source.glob("*"))) == 3


@pytest.mark.ffmpeg
def test_end_to_end_asr_error_isolated_to_one_source(tmp_path, monkeypatch):
    """R-007: one ASR failure yields PARTIAL with a reason, run still completes."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg unavailable")
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "input"
    source.mkdir()
    x = recording(6)
    for i in range(3):
        write_wav(source / f"src{i}.wav", x)

    class FailSecond(FakeTranscriber):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self._n = 0

        def transcribe(self, audio_path):
            self._n += 1
            if self._n == 2:
                raise RuntimeError("corrupt reference")
            return super().transcribe(audio_path)

    report = run(source, tmp_path / "output" / "timeline.xml",
                  Config(workers=1, cache_dir=str(tmp_path / "cache")),
                  transcriber=FailSecond(language="ru"))
    assert report["status"] == "partial"
    assert len(report["failed_media"]) == 1
    assert "corrupt reference" in report["failed_media"][0]["error"]
    assert report["failed_media"][0]["file_path"].startswith(str(source))
    transcripts = json.loads((tmp_path / "output" / "transcripts.json").read_text())
    manifest = json.loads((tmp_path / "output" / "media_manifest.json").read_text())
    total = sum(len(m["references"]) for m in manifest["media"] if m["status"] != "error")
    assert len(transcripts["transcripts"]) == total - 1
    assert report["transcription"]["sources"] == 3
