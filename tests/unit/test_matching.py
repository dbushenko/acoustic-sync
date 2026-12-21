from pathlib import Path
import logging
import numpy as np
import pytest
from acoustic_sync.config import Config
from acoustic_sync.contracts import atomic_json
from acoustic_sync.matching.engine import match
from acoustic_sync.matching.refinement import refine
from acoustic_sync.matching.alignment_graph import align
from acoustic_sync.runtime import Cancellation
from tests.fixtures.audio import recording, write_wav, manifest_for


def serial_config(**overrides):
    return Config(workers=1, fingerprint_cache_enabled=False, **overrides)


@pytest.mark.parametrize("offset", [3.375, 8.1234])
def test_fingerprint_offset_and_unrelated(tmp_path, offset):
    rate = 22050
    x = recording(22)
    start = round(offset*rate)
    paths = [tmp_path / name for name in ("master.wav", "clip.wav", "unrelated.wav", "silence.wav")]
    write_wav(paths[0], x)
    clip = x[start:start+7*rate]*0.55
    clip += np.random.default_rng(12).normal(0, 0.006, len(clip))
    write_wav(paths[1], clip)
    write_wav(paths[2], recording(5, seed=6))
    write_wav(paths[3], np.zeros(rate*3))
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, manifest_for(paths))
    result = match(manifest, tmp_path/"sync.json", serial_config())
    assert len(result["groups"]) == 1, result["matches"]
    members = {m["media_id"]: m["offset_samples"] for m in result["groups"][0]["members"]}
    assert abs(members["media-1"]-members["media-0"]-start) <= rate/25
    assert {m["media_id"] for m in result["unmatched_clips"]} == {"media-2", "media-3"}


def test_refinement_sign_and_audio_origin(tmp_path):
    rate = 22050
    x = recording(10)
    a, b = tmp_path/"a.wav", tmp_path/"b.wav"
    write_wav(a, x)
    write_wav(b, x[2*rate:])
    result = refine({"offset_samples": round(1.94*rate)},
                    {"wav_path": str(a), "origin_samples": 0},
                    {"wav_path": str(b), "origin_samples": round(.05*rate)}, rate, Cancellation(), .04)
    assert result["verified"]
    assert abs(result["offset_samples"]/rate-1.95) < .001


def test_drift_is_not_accepted(tmp_path):
    from scipy.signal import resample_poly
    rate = 22050
    x = recording(25)
    a, b = tmp_path/"a.wav", tmp_path/"b.wav"
    write_wav(a, x)
    write_wav(b, resample_poly(x, 1003, 1000))
    result = refine({"offset_samples": 0}, {"wav_path":str(a),"origin_samples":0},
                    {"wav_path":str(b),"origin_samples":0}, rate, Cancellation(), .04)
    assert not result["verified"]


def test_graph_chain_negative_offsets_and_cycle():
    media = [{"id": n,"kind":"audio" if n=="a" else "video","relative_path":n,"file_path":n,
              "duration_seconds":20,"audio_streams":[{}]} for n in ("a","b","c","orphan")]
    edges = [{"a_id":"a","b_id":"b","offset_samples":-100,"accepted":True,"confidence":99,"reason":"verified"},
             {"a_id":"b","b_id":"c","offset_samples":300,"accepted":True,"confidence":95,"reason":"verified"},
             {"a_id":"a","b_id":"c","offset_samples":500,"accepted":True,"confidence":80,"reason":"verified"}]
    groups, aligned, unmatched, masters = align(media, edges, 1000, .04)
    assert not edges[2]["accepted"]
    assert edges[2]["reason"] == "inconsistent_graph_cycle"
    assert len(groups) == 1
    assert {m["media_id"]:m["offset_samples"] for m in groups[0]["members"]} == {"a":100,"b":0,"c":300}
    assert next(m for m in aligned if m["media_id"]=="c")["indirect"]
    assert unmatched[0]["media_id"] == "orphan"


def test_changed_source_rejected(tmp_path):
    path = tmp_path/"a.wav"
    write_wav(path, recording(3))
    manifest = tmp_path/"m.json"
    atomic_json(manifest, manifest_for([path]))
    write_wav(path, recording(4))
    with pytest.raises(ValueError, match="changed"):
        match(manifest, tmp_path/"s.json", Config())


def test_repeated_content_remains_ambiguous(tmp_path):
    phrase = recording(5)
    paths = [tmp_path/"repeated.wav", tmp_path/"excerpt.wav"]
    write_wav(paths[0], np.tile(phrase, 4))
    write_wav(paths[1], phrase[22050:4*22050])
    atomic_json(tmp_path/"m.json", manifest_for(paths))
    result = match(tmp_path/"m.json", tmp_path/"s.json", serial_config())
    assert not result["groups"]
    assert len(result["unmatched_clips"]) == 2


def test_11025_alignment_across_chunk_boundary(tmp_path):
    from scipy.signal import resample_poly
    rate = 11025
    x = resample_poly(recording(36), 1, 2)
    offset = round(18.321*rate)
    paths = [tmp_path/"long.wav", tmp_path/"crossing.wav"]
    write_wav(paths[0], x, rate)
    write_wav(paths[1], x[offset:offset+10*rate], rate)
    atomic_json(tmp_path/"m.json", manifest_for(paths, rate))
    result = match(tmp_path/"m.json", tmp_path/"s.json", serial_config(sample_rate=rate))
    assert len(result["groups"]) == 1
    positions = {m["media_id"]:m["offset_samples"] for m in result["groups"][0]["members"]}
    assert abs(positions["media-1"]-positions["media-0"]-offset) <= rate/25


def stream_index_manifest(paths, indices):
    manifest = manifest_for(paths)
    for media, index in zip(manifest["media"], indices):
        media["audio_streams"][0]["index"] = index
        media["references"][0]["stream_index"] = index
        media["references"][0]["id"] = f"{media['id']}:{index}"
    return manifest


def test_log_names_true_target_with_audio_stream_index_one(tmp_path, caplog):
    rate = 22050
    x = recording(22)
    master, clip = tmp_path/"master.wav", tmp_path/"clip.wav"
    write_wav(master, x)
    write_wav(clip, x[round(3.375*rate):round(10.375*rate)])
    manifest_path = tmp_path/"manifest.json"
    atomic_json(manifest_path, stream_index_manifest([master, clip], [1, 1]))
    caplog.set_level(logging.INFO, logger="acoustic_sync.matching")
    match(manifest_path, tmp_path/"sync.json", serial_config())
    messages = [record.getMessage() for record in caplog.records
                if record.name == "acoustic_sync.matching"]
    assert any("Match clip.wav -> master.wav" in message for message in messages), messages
    assert not any("Match clip.wav -> clip.wav" in message for message in messages)


def test_log_names_true_target_for_wav_stream_index_zero(tmp_path, caplog):
    rate = 22050
    x = recording(22)
    dummy, master, clip = tmp_path/"dummy.wav", tmp_path/"master.wav", tmp_path/"clip.wav"
    write_wav(dummy, recording(4, seed=6))
    write_wav(master, x)
    write_wav(clip, x[round(3.375*rate):round(10.375*rate)])
    manifest_path = tmp_path/"manifest.json"
    atomic_json(manifest_path, stream_index_manifest([dummy, master, clip], [1, 0, 0]))
    caplog.set_level(logging.INFO, logger="acoustic_sync.matching")
    match(manifest_path, tmp_path/"sync.json", serial_config())
    messages = [record.getMessage() for record in caplog.records
                if record.name == "acoustic_sync.matching"]
    assert any("Match clip.wav -> master.wav" in message for message in messages), messages


def test_local_acceptance_requires_uniqueness(monkeypatch):
    from acoustic_sync.matching import tasks as tasks_module
    candidate = {"a_stream": 1, "b_stream": 0, "offset_samples": 0, "support": 64,
                 "span_seconds": 236.6, "alternative_support": 21}
    local = {"verified": True, "reason": "verified_local", "offset_samples": 0,
             "overlap_seconds": 239.0, "verification_coverage": 0.9, "correlation": 0.2,
             "offset_spread_seconds": 0.02, "verified_interval_start_samples": 0,
             "verified_interval_end_samples": 60 * 22050,
             "verified_interval_start_seconds": 0.0, "verified_interval_end_seconds": 60.0}
    references = [
        {"media_id": "master", "stream_index": 0, "file_path": "master.wav"},
        {"media_id": "clip", "stream_index": 0, "file_path": "clip.wav"},
    ]
    payload = {"index_path": "unused.sqlite", "stream_id": 1, "references": references,
               "sample_rate": 22050, "frame_seconds": 1 / (30000 / 1001), "min_overlap": 1.0,
               "confidence_threshold": 70.0, "cancel_path": None}
    monkeypatch.setattr(tasks_module, "_READONLY_INDEX", object())
    monkeypatch.setattr(tasks_module, "candidates", lambda *args, **kwargs: [dict(candidate)])
    monkeypatch.setattr(tasks_module, "refine", lambda *args, **kwargs: dict(local))
    record = tasks_module.match_reference(payload)["records"][0]
    assert record["accepted"]
    assert record["reason"] == "verified_local"

    ambiguous = dict(candidate, alternative_support=60)
    monkeypatch.setattr(tasks_module, "candidates", lambda *args, **kwargs: [ambiguous])
    record = tasks_module.match_reference(payload)["records"][0]
    assert not record["accepted"]
    assert record["reason"] == "ambiguous_repeated_content"


def test_parallel_matches_serial(tmp_path):
    rate = 22050
    x = recording(22)
    paths = [tmp_path/"master.wav", tmp_path/"clip-a.wav", tmp_path/"clip-b.wav",
             tmp_path/"unrelated.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[round(3.375*rate):round(10.375*rate)]*0.55)
    write_wav(paths[2], x[round(10.2*rate):round(18.2*rate)]*0.6)
    write_wav(paths[3], recording(5, seed=6))
    manifest = tmp_path/"manifest.json"
    atomic_json(manifest, manifest_for(paths))

    serial = match(manifest, tmp_path/"serial.json", serial_config())
    parallel = match(manifest, tmp_path/"parallel.json",
                     Config(workers=2, fingerprint_cache_enabled=False))

    def summary(result):
        matches = sorted((m["a_id"], m["b_id"], m["offset_samples"], m["accepted"], m["reason"])
                         for m in result["matches"])
        return result["groups"], result["unmatched_clips"], matches

    assert summary(parallel) == summary(serial)
    assert len(parallel["groups"]) == 1
    assert {m["media_id"] for m in parallel["unmatched_clips"]} == {"media-3"}
