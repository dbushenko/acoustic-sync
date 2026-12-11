"""Real faster-whisper engine smoke test (t02, R-008/R-010).

Marked ``asr`` and skipped unless ``ACOUSTIC_SYNC_RUN_ASR=1``: the first run
downloads model weights, so the default suite stays offline and fast.
"""
import os

import pytest

from acoustic_sync.asr import FakeTranscriber, create_transcriber, make_document
from acoustic_sync.config import Config
from acoustic_sync.contracts import read_json, atomic_json
from tests.fixtures.audio import recording, write_wav

pytestmark = pytest.mark.asr

requires_engine = os.environ.get("ACOUSTIC_SYNC_RUN_ASR") == "1"


@pytest.mark.skipif(not requires_engine, reason="set ACOUSTIC_SYNC_RUN_ASR=1 to run the real ASR engine")
def test_faster_whisper_transcribes_reference_wav(tmp_path):
    source = tmp_path / "reference.wav"
    write_wav(source, recording(5, seed=42))
    config = Config(asr_model=os.environ.get("ACOUSTIC_ASR_MODEL", "tiny"),
                    asr_device="cpu", asr_language="auto")
    transcriber = create_transcriber(config)
    result = transcriber.transcribe(source)
    assert result.language  # engine fixed the detected language
    assert result.duration_seconds >= 0
    for segment in result.segments:
        assert 0 <= segment.start_s <= segment.end_s
    entry = {"media_id": "media-0", "file_path": str(source), "language": result.language,
             "engine": transcriber.engine, "model": config.asr_model, "device": "cpu",
             "sample_rate": 22050, "origin_samples": 0, "stream_index": 0,
             "duration_seconds": result.duration_seconds,
             "segments": [{"start_s": s.start_s, "end_s": s.end_s, "text": s.text,
                           "words": [{"start_s": w.start_s, "end_s": w.end_s, "text": w.text}
                                      for w in s.words]} for s in result.segments],
             "statistics": {"segment_count": len(result.segments),
                            "word_count": sum(len(s.words) for s in result.segments),
                            "elapsed_seconds": 0.0}}
    document = make_document(entry)  # validates against schemas/transcript.json
    artifact = tmp_path / "transcript.json"
    atomic_json(artifact, document)
    assert read_json(artifact, "transcript") == document


@pytest.mark.skipif(not requires_engine, reason="set ACOUSTIC_SYNC_RUN_ASR=1 to run the real ASR engine")
def test_faster_whisper_is_deterministic_per_source(tmp_path):
    # R-010: same input, model and settings -> identical text and timings.
    source = tmp_path / "reference.wav"
    write_wav(source, recording(3, seed=7))
    config = Config(asr_model=os.environ.get("ACOUSTIC_ASR_MODEL", "tiny"),
                    asr_device="cpu", asr_language="auto")
    first = create_transcriber(config).transcribe(source)
    second = create_transcriber(config).transcribe(source)
    assert [(s.start_s, s.end_s, s.text) for s in first.segments] == \
           [(s.start_s, s.end_s, s.text) for s in second.segments]
    assert first.language == second.language


def test_fake_transcriber_powers_stage_without_engine(tmp_path):
    # R-030: stage logic works with the double, no model and no network.
    double = FakeTranscriber(language="ru", segment_count=3)
    source = tmp_path / "reference.wav"
    write_wav(source, recording(3, seed=7))
    result = double.transcribe(source)
    assert double.calls == 1
    assert [s.text for s in result.segments] == ["привет мир"] * 3
