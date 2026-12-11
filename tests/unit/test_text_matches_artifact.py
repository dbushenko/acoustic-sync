"""t06: text_matches artifact (R-017) and parameter-keyed reuse (R-022)."""
import json
from pathlib import Path

import pytest
from jsonschema import ValidationError

from acoustic_sync.asr.base import Segment
from acoustic_sync.config import Config
from acoustic_sync.contracts import validate
from acoustic_sync.textmatch import (DEFAULT_NGRAM_SIZE, SourceTranscript,
                                     load_text_matches, parameters_from_config,
                                     reuse_key, save_text_matches,
                                     source_input_hash, stage2_document,
                                     stage2_parameters, stage2_run)
from acoustic_sync.textmatch import artifact as artifact_module


def sources_of(*media_ids, language="ru", text="привет мир"):
    """Deterministic sources: distinct ids, identical segment text and timing."""
    result = []
    for media_id in media_ids:
        segments = tuple(Segment(index * 2.0, index * 2.0 + 2.0, text)
                         for index in range(2))
        result.append(SourceTranscript(media_id, language, segments))
    return result


def params(**overrides):
    base = {"min_similarity": 0.8, "max_pairs_per_source": 5,
            "window_seconds": 10.0, "overlap_seconds": 2.0,
            "ngram_size": DEFAULT_NGRAM_SIZE, "candidate_limit": 20,
            "max_postings_per_ngram": None,
            "languages": []}
    base.update(overrides)
    return stage2_parameters(base["min_similarity"], base["max_pairs_per_source"],
                             base["window_seconds"], base["overlap_seconds"],
                             base["ngram_size"], base["candidate_limit"],
                             base["languages"], base["max_postings_per_ngram"])


# --- schema validation: positive -----------------------------------------

def test_document_passes_contract_validation():
    document = stage2_document(sources_of("alpha", "beta"), params())
    assert validate(document, "text_matches") == document
    assert document["schema_version"] == "1.0"
    assert document["statistics"]["pair_count"] == len(document["pairs"])
    for pair in document["pairs"]:
        assert pair["a_id"] != pair["b_id"]
        assert 0.0 <= pair["similarity"] <= 1.0
        assert 0.0 <= pair["a_start_s"] <= pair["a_end_s"]
        assert 0.0 <= pair["b_start_s"] <= pair["b_end_s"]


def test_identical_sources_give_perfect_pairs_above_threshold():
    document = stage2_document(sources_of("a", "b"), params())
    assert document["pairs"], "identical texts must produce a pair"
    assert all(pair["similarity"] == 1.0 for pair in document["pairs"])


def test_empty_and_single_source_inputs_are_valid_empty_documents():
    for sources in ([], sources_of("only")):
        document = stage2_document(sources, params())
        validate(document, "text_matches")
        assert document["pairs"] == []
        assert document["statistics"]["pair_count"] == 0


# --- schema validation: negative ------------------------------------------

def _valid_document():
    return stage2_document(sources_of("a", "b"), params())


def test_validator_rejects_self_pair():
    document = _valid_document()
    if not document["pairs"]:
        pytest.skip("no pairs produced")
    document["pairs"] = [dict(document["pairs"][0], b_id=document["pairs"][0]["a_id"])]
    document["statistics"]["pair_count"] = 1
    with pytest.raises(ValueError, match="a_id != b_id"):
        validate(document, "text_matches")


@pytest.mark.parametrize("mutation", [
    {"similarity": 1.5},          # above range
    {"similarity": -0.1},        # below range
    {"a_end_s": -1.0},        # negative time
    {"a_start_s": 100.0, "a_end_s": 1.0},  # end before start
    {"metric": ""},              # empty metric
    {"a_id": ""},                # empty id
])
def test_validator_rejects_bad_pair_fields(mutation):
    document = _valid_document()
    if not document["pairs"]:
        pytest.skip("no pairs produced")
    document["pairs"] = [dict(document["pairs"][0], **mutation)]
    document["statistics"]["pair_count"] = 1
    with pytest.raises((ValidationError, ValueError)):
        validate(document, "text_matches")


def test_validator_rejects_non_finite_similarity():
    document = _valid_document()
    document["pairs"] = [dict(document["pairs"][0], similarity=float("nan"))] \
        if document["pairs"] else [{"a_id": "a", "a_start_s": 0.0, "a_end_s": 1.0,
                                    "b_id": "b", "b_start_s": 0.0, "b_end_s": 1.0,
                                    "similarity": float("nan"), "metric": "char_ngram3"}]
    document["statistics"]["pair_count"] = len(document["pairs"])
    with pytest.raises(ValueError, match="finite"):
        validate(document, "text_matches")


def test_validator_rejects_missing_required_sections():
    document = _valid_document()
    for section in ("pairs", "statistics", "parameters", "reuse_key"):
        broken = {k: v for k, v in document.items() if k != section}
        with pytest.raises(ValidationError):
            validate(broken, "text_matches")


def test_validator_rejects_pair_count_mismatch():
    document = _valid_document()
    document["statistics"] = dict(document["statistics"], pair_count=999)
    with pytest.raises(ValueError, match="pair_count"):
        validate(document, "text_matches")


# --- atomic write / read --------------------------------------------------

def test_artifact_roundtrip(tmp_path):
    path = tmp_path / "text_matches.json"
    document = stage2_run(sources_of("a", "b"), params(), artifact_path=path)
    assert path.is_file()
    assert load_text_matches(path) == document
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["reuse_key"] == document["reuse_key"]


def test_save_rejects_non_document(tmp_path):
    with pytest.raises((ValidationError, ValueError)):
        save_text_matches(tmp_path / "text_matches.json", {"schema_version": "9"})


def test_protect_output_blocks_input_alias(tmp_path):
    source = tmp_path / "input.json"
    source.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        save_text_matches(source, _valid_document(), protected_paths=[source])


# --- reuse (R-022) ------------------------------------------------------------

def test_same_parameters_hit_without_recomputation(tmp_path, monkeypatch):
    calls = []
    real = artifact_module.find_text_pairs

    def spy(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(artifact_module, "find_text_pairs", spy)
    path = tmp_path / "text_matches.json"
    sources = sources_of("a", "b")
    first = stage2_run(sources, params(), artifact_path=path)
    assert calls == [1]
    stat_before = path.stat()
    second = stage2_run(list(reversed(sources)), params(), artifact_path=path)
    assert calls == [1], "reuse hit must not compare again"
    assert second == first
    stat_after = path.stat()
    assert (stat_after.st_ino, stat_after.st_mtime_ns) == (stat_before.st_ino, stat_before.st_mtime_ns), \
        "hit must not rewrite the artifact"


@pytest.mark.parametrize("override", [
    {"min_similarity": 0.5},      # threshold change -> miss
    {"ngram_size": 2},            # metric change -> miss
    {"window_seconds": 4.0},      # window change -> miss
    {"overlap_seconds": 0.0},     # overlap change -> miss
    {"max_pairs_per_source": 1},  # cap change -> miss
    {"candidate_limit": 0},       # candidate bound change -> miss
    {"max_postings_per_ngram": 5},  # posting cap change -> miss
])
def test_changed_parameters_miss(tmp_path, override):
    path = tmp_path / "text_matches.json"
    sources = sources_of("a", "b")
    first = stage2_run(sources, params(), artifact_path=path)
    second = stage2_run(sources, params(**override), artifact_path=path)
    # The artifact records the effective parameters (languages from sources).
    expected = params(**override)
    expected["languages"] = ["ru"]
    assert second["parameters"] == expected
    assert second["reuse_key"] != first["reuse_key"]
    assert load_text_matches(path) == second


def test_changed_input_text_misses(tmp_path):
    path = tmp_path / "text_matches.json"
    sources = sources_of("a", "b")
    first = stage2_run(sources, params(), artifact_path=path)
    changed = [SourceTranscript("a", "ru", (Segment(0.0, 2.0, "completely different text"),)),
               sources[1]]
    second = stage2_run(changed, params(), artifact_path=path)
    assert second["reuse_key"] != first["reuse_key"]


def test_reuse_disabled_always_recomputes(tmp_path):
    path = tmp_path / "text_matches.json"
    sources = sources_of("a", "b")
    stage2_run(sources, params(), artifact_path=path)
    stage2_run(sources, params(), artifact_path=path, reuse=False)
    # Artifact still valid and stable after the forced recompute.
    assert load_text_matches(path)["reuse_key"] == stage2_run(sources, params())["reuse_key"]


def test_key_is_deterministic_and_order_independent():
    sources = sources_of("a", "b", language="ru")
    parameters = params()
    key = reuse_key(parameters, [source_input_hash(s) for s in sources])
    assert key == reuse_key(parameters, list(reversed([source_input_hash(s) for s in sources])))
    assert len(key) == 64 and int(key, 16) >= 0
    assert key != reuse_key(params(min_similarity=0.5), [source_input_hash(s) for s in sources])
    assert key != reuse_key(parameters, [source_input_hash(s) for s in sources[:1]])


def test_reuse_key_rejects_bad_inputs():
    with pytest.raises(ValueError):
        reuse_key(params(), ["not-a-hash"])
    with pytest.raises(ValueError):
        reuse_key({"min_similarity": 0.8}, [])


# --- config integration ------------------------------------------------------

def test_parameters_from_config_tracks_config():
    config = Config(min_similarity=0.6, max_pairs_per_source=3,
                    text_window_seconds=5.0, text_overlap_seconds=1.0)
    parameters = parameters_from_config(config)
    assert parameters["min_similarity"] == 0.6
    assert parameters["max_pairs_per_source"] == 3
    assert parameters["candidate_limit"] is None
    assert parameters["max_postings_per_ngram"] is None
    assert parameters["window_seconds"] == 5.0
    assert parameters["overlap_seconds"] == 1.0
    assert parameters["metric"].startswith("char_ngram")


def test_language_change_changes_key():
    parameters = params()
    key_ru = reuse_key(parameters, [source_input_hash(s) for s in sources_of("a", "b", language="ru")])
    key_en = reuse_key(parameters, [source_input_hash(s) for s in sources_of("a", "b", language="en")])
    assert key_ru != key_en