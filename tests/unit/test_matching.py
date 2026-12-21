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


def _spy_run_tasks(monkeypatch):
    from acoustic_sync.matching import engine
    from acoustic_sync.matching import tasks as tasks_module

    real_run_tasks = tasks_module.run_tasks
    calls = []

    def wrapper(function, payloads, workers, cancel, on_result=None,
                initializer=None, initargs=()):
        payloads = list(payloads)
        call = {"function": function, "payloads": payloads, "workers": workers,
                "initializer": initializer, "initargs": initargs, "results": []}

        def collect(result):
            call["results"].append(result)
            if on_result is not None:
                on_result(result)

        calls.append(call)
        return real_run_tasks(function, payloads, workers, cancel, collect,
                              initializer=initializer, initargs=initargs)

    monkeypatch.setattr(engine, "run_tasks", wrapper)
    return calls, tasks_module


def _assert_matching_progress(calls, total, names):
    matching = [call for call in calls if call[0] == "matching"]
    assert len(matching) == total
    assert all(call[0] == "matching" and call[2] == total for call in matching)
    assert sorted(call[1] for call in matching) == list(range(1, total + 1))
    assert sorted(call[3] for call in matching) == sorted(names)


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


def test_parallel_verification_is_deterministic(tmp_path):
    rate = 22050
    x = recording(20)
    paths = [tmp_path/"master.wav", tmp_path/"clip-a.wav", tmp_path/"clip-b.wav",
             tmp_path/"clip-c.wav", tmp_path/"unrelated.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[round(2.0*rate):round(8.0*rate)]*0.55)
    write_wav(paths[2], x[round(8.5*rate):round(15.0*rate)]*0.6)
    write_wav(paths[3], x[round(15.5*rate):round(19.5*rate)]*0.5)
    write_wav(paths[4], recording(4, seed=6))
    manifest = tmp_path/"manifest.json"
    atomic_json(manifest, manifest_for(paths))

    serial = match(manifest, tmp_path/"serial.json", serial_config())
    parallel = match(manifest, tmp_path/"parallel.json",
                     Config(workers=4, fingerprint_cache_enabled=False))

    def comparable(result):
        # Everything except timing statistics and the worker count must match.
        return {key: value for key, value in result.items()
                if key not in ("statistics", "config")}

    assert comparable(parallel) == comparable(serial)
    assert len(parallel["groups"]) == 1
    assert {m["media_id"] for m in parallel["unmatched_clips"]} == {"media-4"}


def test_matching_progress_reaches_total_without_hypotheses(tmp_path):
    rate = 22050
    paths = [tmp_path/"a.wav", tmp_path/"b.wav"]
    write_wav(paths[0], recording(2, rate=rate))
    write_wav(paths[1], recording(2, rate=rate, seed=6))
    manifest = tmp_path/"manifest.json"
    atomic_json(manifest, manifest_for(paths, rate=rate))
    calls = []

    def progress(stage, completed, total, name):
        calls.append((stage, completed, total, name))

    result = match(manifest, tmp_path/"sync.json",
                   Config(workers=1, fingerprint_cache_enabled=False), progress=progress)
    _assert_matching_progress(calls, 2, [path.name for path in paths])
    assert result["matches"] == []


def test_matching_progress_counts_streams_with_hypotheses(tmp_path, monkeypatch):
    rate = 22050
    x = recording(10)
    paths = [tmp_path/"master.wav", tmp_path/"clip.wav"]
    write_wav(paths[0], x)
    write_wav(paths[1], x[3*rate:8*rate])
    manifest = tmp_path/"manifest.json"
    atomic_json(manifest, manifest_for(paths))
    calls = []

    def progress(stage, completed, total, name):
        calls.append((stage, completed, total, name))

    spy_calls, tasks_module = _spy_run_tasks(monkeypatch)
    result = match(manifest, tmp_path/"sync.json",
                   Config(workers=4, fingerprint_cache_enabled=False), progress=progress)
    hypotheses = [len(entry["hypotheses"])
                  for call in spy_calls if call["function"] is tasks_module.find_candidates
                  for entry in call["results"]]
    assert sum(hypotheses) > 0
    _assert_matching_progress(calls, len(paths), [path.name for path in paths])
    assert result["matches"]


def test_candidate_verification_is_parallel_per_candidate(tmp_path, monkeypatch):
    rate = 22050
    x = recording(12)
    master, combo = tmp_path/"master.wav", tmp_path/"combo.wav"
    write_wav(master, x)
    silence = np.zeros(2*rate, dtype=np.float32)
    write_wav(combo, np.concatenate([x[:4*rate], silence, x[2*rate:6*rate],
                                     silence, x[4*rate:8*rate]]))
    manifest = tmp_path/"manifest.json"
    manifest_data = manifest_for([master, combo])
    atomic_json(manifest, manifest_data)
    reference_count = sum(len(media["references"]) for media in manifest_data["media"])
    spy_calls, tasks_module = _spy_run_tasks(monkeypatch)
    config = Config(workers=4, fingerprint_cache_enabled=False)

    result = match(manifest, tmp_path/"sync.json", config)

    phase1 = [call for call in spy_calls
              if call["function"] is tasks_module.find_candidates]
    phase2 = [call for call in spy_calls
              if call["function"] is tasks_module.verify_candidate]
    assert len(phase1) == 1
    assert len(phase2) == 1
    hypotheses_by_stream = {entry["stream_id"]: entry["hypotheses"]
                            for entry in phase1[0]["results"]}
    assert set(hypotheses_by_stream) == set(range(reference_count))
    assert any(len(hypotheses) >= 2 for hypotheses in hypotheses_by_stream.values())
    expected = sorted((stream_id, ordinal)
                      for stream_id, hypotheses in hypotheses_by_stream.items()
                      for ordinal in range(len(hypotheses)))
    payloads = phase2[0]["payloads"]
    actual = [(payload["stream_id"], payload["ordinal"]) for payload in payloads]
    assert len(payloads) == sum(len(hypotheses) for hypotheses in hypotheses_by_stream.values())
    assert actual == expected
    for payload in payloads:
        assert payload["candidate"] == \
            hypotheses_by_stream[payload["stream_id"]][payload["ordinal"]]
    assert len(payloads) > reference_count
    assert phase2[0]["workers"] == max(1, min(config.workers, len(payloads)))
    assert phase2[0]["workers"] > reference_count
    assert phase2[0]["initializer"] is tasks_module.open_verification
    assert isinstance(phase2[0]["initargs"], tuple)
    assert len(phase2[0]["initargs"]) == 1
    references = phase2[0]["initargs"][0]
    assert isinstance(references, list)
    assert len(references) == reference_count
    assert [ref["media_id"] for ref in references] == \
        [media["id"] for media in manifest_data["media"]]
    assert result["matches"]


def test_missing_candidate_result_is_rejected(tmp_path, monkeypatch):
    from acoustic_sync.matching import engine
    from acoustic_sync.matching import tasks as tasks_module

    rate = 22050
    paths = [tmp_path/"a.wav", tmp_path/"b.wav"]
    write_wav(paths[0], recording(2, rate=rate))
    write_wav(paths[1], recording(2, rate=rate, seed=6))
    manifest = tmp_path/"manifest.json"
    atomic_json(manifest, manifest_for(paths, rate=rate))
    real_run_tasks = tasks_module.run_tasks

    def drop_candidate_result(function, payloads, workers, cancel, on_result=None,
                              initializer=None, initargs=()):
        def forward(result):
            if function is tasks_module.find_candidates and result["stream_id"] == 0:
                return
            if on_result is not None:
                on_result(result)

        return real_run_tasks(function, payloads, workers, cancel, forward,
                              initializer=initializer, initargs=initargs)

    monkeypatch.setattr(engine, "run_tasks", drop_candidate_result)
    with pytest.raises(RuntimeError, match="Missing candidate result for stream 0"):
        match(manifest, tmp_path/"sync.json",
              Config(workers=1, fingerprint_cache_enabled=False))


def test_verify_candidate_uses_initialised_references(monkeypatch):
    from acoustic_sync.matching import tasks as tasks_module
    candidate = {"a_stream": 1, "b_stream": 0, "offset_samples": 0, "support": 64,
                 "span_seconds": 236.6, "alternative_support": 21}
    verification = {"verified": True, "reason": "verified", "offset_samples": 0,
                    "overlap_seconds": 239.0, "verification_coverage": 0.9, "correlation": 0.2,
                    "offset_spread_seconds": 0.02, "verified_interval_start_samples": 0,
                    "verified_interval_end_samples": 60 * 22050,
                    "verified_interval_start_seconds": 0.0,
                    "verified_interval_end_seconds": 60.0}
    clip_profile = np.ones(4, dtype=np.float32)
    master_profile = np.zeros(4, dtype=np.float32)
    references = [
        {"media_id": "master", "stream_index": 0, "file_path": "master.wav",
         "activity_profile": master_profile},
        {"media_id": "clip", "stream_index": 1, "file_path": "clip.wav",
         "activity_profile": clip_profile},
    ]
    seen = {}

    def fake_refine(candidate_arg, ref, other, sample_rate, cancel, frame_seconds,
                    profile_a=None, profile_b=None):
        seen.update(ref=ref, other=other, frame_seconds=frame_seconds,
                    profile_a=profile_a, profile_b=profile_b)
        return dict(verification)

    monkeypatch.setattr(tasks_module, "_VERIFICATION_REFERENCES", None)
    monkeypatch.setattr(tasks_module, "refine", fake_refine)
    monkeypatch.setattr(tasks_module, "confidence",
                        lambda candidate_arg, evidence, minimum: (80.0, "verified"))
    tasks_module.open_verification(references)
    payload = {"stream_id": 1, "ordinal": 3, "candidate": candidate,
               "sample_rate": 22050, "frame_seconds": 1 / (30000 / 1001),
               "min_overlap": 1.0, "confidence_threshold": 70.0, "cancel_path": None}
    result = tasks_module.verify_candidate(payload)

    assert result["stream_id"] == 1
    assert result["ordinal"] == 3
    record = result["record"]
    assert record["a_id"] == "clip"
    assert record["b_id"] == "master"
    assert record["a_stream"] == 1
    assert record["b_stream"] == 0
    assert record["offset_samples"] == 0
    assert record["offset_seconds"] == 0.0
    assert record["confidence"] == 80.0
    assert record["accepted"] is True
    assert record["reason"] == "verified"
    assert record["evidence"]["support"] == 64
    assert seen["ref"] is references[1]
    assert seen["other"] is references[0]
    assert seen["profile_a"] is clip_profile
    assert seen["profile_b"] is master_profile
    assert seen["frame_seconds"] == payload["frame_seconds"]
