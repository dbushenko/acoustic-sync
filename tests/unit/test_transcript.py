"""Transcript artifact contract and stage-1 configuration regressions."""
from copy import deepcopy

import pytest
from jsonschema import ValidationError

from acoustic_sync.config import Config
from acoustic_sync.contracts import atomic_json, read_json, validate
from acoustic_sync.transcript import segment_start_samples


def segment(start_s, end_s, text="привет", words=None):
    item = {"start_s": start_s, "end_s": end_s, "text": text}
    if words is not None:
        item["words"] = words
    return item


def transcript(media_id="a", stream_index=0, origin_samples=0, sample_rate=22050,
               segments=None, language="ru", model="small", engine="faster-whisper"):
    segments = segments if segments is not None else [segment(0.0, 1.5), segment(1.5, 3.0)]
    return {"schema_version": "1.0",
            "transcripts": [{"media_id": media_id, "file_path": f"/media/{media_id}.wav",
                             "language": language, "engine": engine, "model": model,
                             "device": "cpu", "sample_rate": sample_rate,
                             "origin_samples": origin_samples, "stream_index": stream_index,
                             "duration_seconds": 3.0, "segments": segments,
                             "statistics": {"segment_count": len(segments),
                                            "word_count": 0, "elapsed_seconds": 0.5}}]}


def test_valid_transcript_roundtrip_preserves_document(tmp_path):
    document = transcript()
    before = deepcopy(document)
    assert validate(document, "transcript") is document
    path = tmp_path / "transcripts.json"
    atomic_json(path, document)
    assert read_json(path, "transcript") == before
    assert document == before


def test_transcript_accepts_empty_list_words_and_any_language():
    document = transcript(language="auto",
                          segments=[segment(0, 1, words=[{"start_s": 0.0, "end_s": 0.5, "text": "привет"}])])
    assert validate(document, "transcript") is document


@pytest.mark.parametrize("defect", ["negative_start", "start_after_end", "decreasing_starts",
                                    "nan_start", "inf_end", "negative_word_end", "decreasing_words"])
def test_transcript_rejects_invalid_segment_times(defect):
    document = transcript()
    segments = document["transcripts"][0]["segments"]
    if defect == "negative_start":
        segments[0]["start_s"] = -1
    elif defect == "start_after_end":
        segments[0] = segment(2.0, 1.5)
    elif defect == "decreasing_starts":
        segments[0] = segment(2.0, 3.0)
    elif defect == "nan_start":
        segments[0]["start_s"] = float("nan")
    elif defect == "inf_end":
        segments[0]["end_s"] = float("inf")
    elif defect == "negative_word_end":
        segments[0] = segment(0.0, 1.0, words=[{"start_s": 0.5, "end_s": 0.25, "text": "x"}])
    else:
        segments[0] = segment(0.0, 1.0, words=[{"start_s": 0.75, "end_s": 1.0, "text": "b"},
                                               {"start_s": 0.5, "end_s": 0.6, "text": "a"}])
    with pytest.raises((ValueError, ValidationError)):
        validate(document, "transcript")


def test_transcript_rejects_duplicate_media_and_stream_pairs():
    document = transcript()
    document["transcripts"].append(deepcopy(document["transcripts"][0]))
    with pytest.raises(ValueError, match="duplicate transcript"):
        validate(document, "transcript")


def test_transcript_allows_same_media_id_on_different_streams():
    document = transcript()
    document["transcripts"].append(transcript(stream_index=1)["transcripts"][0])
    assert validate(document, "transcript") is document


@pytest.mark.parametrize("field,value", [("schema_version", "2.0"),
                                         ("sample_rate", 48000), ("stream_index", -1),
                                         ("origin_samples", 0.0), ("duration_seconds", -1)])
def test_transcript_schema_rejects_wrong_field_types(field, value):
    document = transcript()
    (document if field == "schema_version" else document["transcripts"][0])[field] = value
    with pytest.raises(ValidationError):
        validate(document, "transcript")


def test_segment_start_samples_applies_origin_and_rate():
    assert segment_start_samples(0.0, 44100, 22050) == 44100
    assert segment_start_samples(1.0, 44100, 22050) == 44100 + 22050
    assert segment_start_samples(0.5, 0, 22050) == 11025
    assert segment_start_samples(0.0, -100, 22050) == -100
    assert segment_start_samples(2.0, 7, 11025) == 7 + 22050


@pytest.mark.parametrize("bad_start", [-1, float("nan"), float("inf"), True, "1", None])
def test_segment_start_samples_rejects_invalid_start(bad_start):
    with pytest.raises(ValueError):
        segment_start_samples(bad_start, 0, 22050)


@pytest.mark.parametrize("origin,rate", [(1.0, 22050), (True, 22050), ("0", 22050),
                                         (0, 0), (0, -1), (0, 22050.0), (0, True)])
def test_segment_start_samples_rejects_invalid_origin_or_rate(origin, rate):
    with pytest.raises(ValueError):
        segment_start_samples(0.0, origin, rate)


def test_config_defaults_match_spec():
    config = Config()
    assert config.asr_mode == "faster-whisper"
    assert config.asr_model == "small"
    assert config.asr_device == "cpu"
    assert config.asr_language == "auto"
    assert config.min_similarity == 0.8
    assert config.acoustic_fallback is False
    assert config.cache_enabled is True
    assert config.cache_limit_bytes == 20 * 1024 ** 3
    assert isinstance(config.cache_dir, str) and config.cache_dir
    assert config.to_dict()["min_similarity"] == 0.8


def test_config_accepts_legacy_acoustic_mode_and_disabled_cache():
    config = Config(asr_mode="off", cache_enabled=False, cache_dir="", cache_limit_bytes=0)
    assert config.asr_mode == "off"
    assert config.cache_limit_bytes == 0


@pytest.mark.parametrize("field,value", [
    ("asr_mode", "whisper"), ("asr_mode", True), ("asr_mode", "OFF"),
    ("asr_model", ""), ("asr_model", 5), ("asr_model", True),
    ("asr_device", ""), ("asr_device", None), ("asr_language", ""),
    ("min_similarity", 1.5), ("min_similarity", -0.1), ("min_similarity", True),
    ("min_similarity", float("nan")), ("min_similarity", float("inf")),
    ("acoustic_fallback", "false"), ("acoustic_fallback", 1),
    ("cache_enabled", 1), ("cache_enabled", "true"),
    ("cache_limit_bytes", -1), ("cache_limit_bytes", True), ("cache_limit_bytes", 1.5),
    ("cache_dir", ""), ("cache_dir", 5),
])
def test_config_rejects_invalid_stage_one_fields(field, value):
    with pytest.raises(ValueError):
        Config(**{field: value})


@pytest.mark.parametrize("value", [0, 1, 0.0, 1.0])
def test_config_accepts_min_similarity_bounds(value):
    assert Config(min_similarity=value).min_similarity == value
