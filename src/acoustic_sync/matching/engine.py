"""Module B public entry: a manifest JSON in, self-contained sync-map JSON out."""
from dataclasses import asdict
from fractions import Fraction
import logging
from pathlib import Path
import sqlite3
import tempfile
import time

from acoustic_sync.config import Config
from acoustic_sync.contracts import VERSION, atomic_json, read_json, validate
from acoustic_sync.runtime import Cancellation
from acoustic_sync.storage import protect_output
from .alignment_graph import align
from .cache import FingerprintCache, fingerprint_cache_key, read_fingerprints
from .fingerprints import settings_for_sample_rate
from .index import FingerprintIndex
from .quality import build_activity_profile
from .tasks import (find_candidates, fingerprint_reference, open_readonly_index,
                    open_verification, run_tasks, verify_candidate)

log = logging.getLogger("acoustic_sync.matching")


def match(manifest_path: Path, sync_map_path: Path, config: Config, cancel: Cancellation | None = None,
          progress=None) -> dict:
    cancel = cancel or Cancellation()
    manifest = read_json(manifest_path, "media_manifest")
    sample_rate = manifest["sample_rate"]
    started = time.monotonic()
    media = manifest["media"]
    protect_output(sync_map_path, [manifest_path] + [m["file_path"] for m in media] +
                   [r["wav_path"] for m in media for r in m.get("references", [])], suffix=".json")
    references = []
    warnings = []
    for source in media:
        path = Path(source["file_path"])
        source_size = source.get("size")
        source_mtime_ns = source.get("mtime_ns")
        if source["status"] != "error":
            if not path.exists():
                raise ValueError(f"Source removed since extraction: {path}")
            stat = path.stat()
            if source_size is None:
                source_size = stat.st_size
            if source_mtime_ns is None:
                source_mtime_ns = stat.st_mtime_ns
            if stat.st_size != source_size or stat.st_mtime_ns != source_mtime_ns:
                raise ValueError(f"Source changed since extraction; run extract again: {path}")
        elif source_size is None or source_mtime_ns is None:
            try:
                stat = path.stat()
            except OSError:
                stat = None
            if stat is not None:
                source_size = stat.st_size if source_size is None else source_size
                source_mtime_ns = stat.st_mtime_ns if source_mtime_ns is None else source_mtime_ns
        if source_size is None:
            source_size = 0
        if source_mtime_ns is None:
            source_mtime_ns = 0
        for ref in source.get("references", []):
            if not Path(ref["wav_path"]).is_file():
                raise ValueError(f"Reference WAV missing; rerun extract: {ref['wav_path']}")
            references.append({**ref, "media_id": source["id"], "file_path": source["file_path"],
                               "source_size": source_size, "source_mtime_ns": source_mtime_ns})
    temporary = tempfile.TemporaryDirectory(prefix="fingerprints-", dir=Path(manifest_path).resolve().parent)
    index = FingerprintIndex(Path(temporary.name) / "index.sqlite",
                             temp_store_in_memory=config.matching_temp_in_memory)
    index.connection.set_progress_handler(lambda: 1 if cancel.event.is_set() or (cancel.path and cancel.path.exists()) else 0, 10000)
    total_hashes = 0
    matches = []
    cache_hits = 0
    cache_misses = 0
    aliases = {"29.97": "30000/1001", "23.976": "24000/1001", "59.94": "60000/1001"}
    frame_seconds = 1 / float(Fraction(aliases.get(config.fps, config.fps)))
    settings = settings_for_sample_rate(sample_rate)
    settings_dict = asdict(settings)
    cache = FingerprintCache.from_config(config)
    workers = max(1, min(config.workers, max(1, len(references))))
    cancel_path = str(cancel.path) if cancel.path else None
    try:
        if cache.enabled and references:
            try:
                cache.cache_dir.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise ValueError(f"Cannot create fingerprint cache directory {cache.cache_dir}: {error}") from error
        fingerprint_started = time.monotonic()
        pending = []
        completed = 0
        for stream_id, ref in enumerate(references):
            cancel.check()
            index.add_stream(stream_id, ref["media_id"])
            key = fingerprint_cache_key(ref["file_path"], ref["source_size"], ref["source_mtime_ns"],
                                        ref["stream_index"], sample_rate, settings_dict)
            ref["fingerprint_key"] = key
            hit = cache.get(key) if cache.enabled else None
            if hit is not None:
                hashes, times = hit
                index.add_arrays(stream_id, hashes, times, ref["origin_samples"])
                total_hashes += len(hashes)
                cache_hits += 1
                completed += 1
                log.info("Fingerprint cache hit %d/%d %s: %d hashes", completed, len(references),
                         Path(ref["file_path"]).name, len(hashes))
                if progress:
                    progress("fingerprinting", completed, len(references), Path(ref["file_path"]).name)
                continue
            cache_misses += 1
            output_path = cache.entry_path(key) if cache.enabled else Path(temporary.name) / f"fingerprints-{stream_id}.npz"
            pending.append({"stream_id": stream_id, "wav_path": ref["wav_path"],
                            "sample_rate": sample_rate, "settings": settings_dict,
                            "output_path": str(output_path), "cache_key": key,
                            "cancel_path": cancel_path})

        def fingerprint_done(result):
            nonlocal total_hashes, completed
            stream_id = result["stream_id"]
            ref = references[stream_id]
            hashes, times = read_fingerprints(result["output_path"], ref["fingerprint_key"])
            index.add_arrays(stream_id, hashes, times, ref["origin_samples"])
            total_hashes += len(hashes)
            completed += 1
            if not cache.enabled:
                Path(result["output_path"]).unlink(missing_ok=True)
            log.info("Fingerprint %d/%d %s: %d hashes, %.0f hashes/s%s", completed, len(references),
                     Path(ref["file_path"]).name, len(hashes),
                     len(hashes) / max(0.001, result["seconds"]),
                     " (computed)" if cache.enabled else "")
            if progress:
                progress("fingerprinting", completed, len(references), Path(ref["file_path"]).name)

        if pending:
            run_tasks(fingerprint_reference, pending, workers, cancel, fingerprint_done)
        index.finalize()
        index.connection.commit()
        cache.evict()
        fingerprinting_seconds = time.monotonic() - fingerprint_started
        for ref in references:
            cancel.check()
            ref["activity_profile"] = build_activity_profile(ref["wav_path"], sample_rate, cancel)
        verification_started = time.monotonic()
        index_path = str(Path(temporary.name) / "index.sqlite")
        hypothesis_payloads = []
        for stream_id in range(len(references)):
            hypothesis_payloads.append({"index_path": index_path,
                                        "stream_id": stream_id,
                                        "sample_rate": sample_rate,
                                        "temp_store_in_memory": config.matching_temp_in_memory,
                                        "cancel_path": cancel_path})
        # Longest-processing-time-first: stream i compares against i lower
        # streams, so start the heaviest candidate searches first.
        hypothesis_payloads.sort(key=lambda payload: payload["stream_id"], reverse=True)
        hypotheses_by_stream = {}

        def candidates_done(result):
            hypotheses_by_stream[result["stream_id"]] = result["hypotheses"]

        if hypothesis_payloads:
            run_tasks(find_candidates, hypothesis_payloads, workers, cancel,
                      candidates_done, initializer=open_readonly_index,
                      initargs=(index_path, config.matching_temp_in_memory))
        for stream_id in range(len(references)):
            if stream_id not in hypotheses_by_stream:
                raise RuntimeError(f"Missing candidate result for stream {stream_id}")

        matched = 0

        def stream_done(stream_id):
            nonlocal matched
            matched += 1
            if progress:
                progress("matching", matched, len(references),
                         Path(references[stream_id]["file_path"]).name)
            cancel.check()

        # Streams with no hypotheses are complete once candidate search ends.
        for stream_id in range(len(references)):
            if not hypotheses_by_stream.get(stream_id):
                stream_done(stream_id)
        cancel.check()
        verification_payloads = []
        remaining = {}
        for stream_id in range(len(references)):
            hypotheses = hypotheses_by_stream.get(stream_id, [])
            if hypotheses:
                remaining[stream_id] = len(hypotheses)
            for ordinal, candidate in enumerate(hypotheses):
                verification_payloads.append({"stream_id": stream_id, "ordinal": ordinal,
                                              "candidate": candidate,
                                              "sample_rate": sample_rate,
                                              "frame_seconds": frame_seconds,
                                              "min_overlap": config.min_overlap,
                                              "confidence_threshold": config.confidence_threshold,
                                              "cancel_path": cancel_path})
        records_by_key = {}
        if verification_payloads:
            # run_tasks skips the initializer in its serial branch, so install
            # the references here as well; pool workers receive them via initargs.
            open_verification(references)

            def verification_done(result):
                stream_id = result["stream_id"]
                records_by_key[(stream_id, result["ordinal"])] = result["record"]
                remaining[stream_id] -= 1
                if remaining[stream_id] == 0:
                    stream_done(stream_id)

            run_tasks(verify_candidate, verification_payloads,
                      max(1, min(config.workers, len(verification_payloads))), cancel,
                      verification_done, initializer=open_verification,
                      initargs=(references,))
        results = {}
        for stream_id in range(len(references)):
            hypotheses = hypotheses_by_stream.get(stream_id, [])
            records = []
            for ordinal in range(len(hypotheses)):
                record = records_by_key.get((stream_id, ordinal))
                if record is None:
                    raise RuntimeError(
                        f"Missing verification result for stream {stream_id} candidate {ordinal}")
                records.append(record)
            results[stream_id] = {"stream_id": stream_id, "hypotheses": len(hypotheses),
                                  "records": records}
        media_by_id = {item["id"]: item for item in media}
        for stream_id in range(len(references)):
            result = results.get(stream_id)
            if result is None:
                raise RuntimeError(f"Missing matching result for stream {stream_id}")
            log.info("Matching %d/%d: %d fingerprint hypotheses", stream_id + 1, len(references),
                     result["hypotheses"])
            for record in result["records"]:
                matches.append(record)
                source = media_by_id[record["a_id"]]
                target = media_by_id[record["b_id"]]
                log.info("Match %s -> %s offset=%+.6fs confidence=%.2f %s", Path(source["file_path"]).name,
                         Path(target["file_path"]).name, record["offset_seconds"], record["confidence"],
                         record["reason"])
        verification_seconds = time.monotonic() - verification_started
        # Multiple audio streams must agree before a media-level placement is trusted.
        pair_groups = {}
        for record in matches:
            if record["accepted"]:
                pair = tuple(sorted((record["a_id"], record["b_id"])))
                signed = record["offset_samples"] if record["a_id"] == pair[0] else -record["offset_samples"]
                pair_groups.setdefault(pair, []).append((record, signed))
        for values in pair_groups.values():
            if max(d for _, d in values)-min(d for _, d in values) > frame_seconds*sample_rate:
                for record, _ in values:
                    record["accepted"] = False
                    record["reason"] = "ambiguous_stream_or_repeated_content_offsets"
        groups, aligned, unmatched, masters = align(media, matches, sample_rate, frame_seconds)
        # Local-only acceptance is a review flag; only emit it for edges that
        # survived stream-ambiguity and graph-cycle checks.
        for record in matches:
            if record["accepted"] and record["reason"] == "verified_local":
                source = media_by_id[record["a_id"]]
                target = media_by_id[record["b_id"]]
                evidence = record["evidence"]
                start = evidence["verified_interval_start_seconds"]
                end = evidence["verified_interval_end_seconds"]
                log.warning("Local-only sync %s -> %s: verified on %.3f-%.3fs of the reference stream",
                            Path(source["file_path"]).name, Path(target["file_path"]).name, start, end)
                warnings.append(
                    f"Sync {Path(source['file_path']).name} -> {Path(target['file_path']).name} "
                    f"is verified only on {start:.3f}-{end:.3f}s of the reference stream; "
                    "drift or inconsistency outside that interval was not accepted.")
        sync = {"schema_version": VERSION, "sample_rate": sample_rate, "media": media, "matches": matches,
                "groups": groups, "master_tracks": masters, "aligned_clips": aligned, "unmatched_clips": unmatched,
                "warnings": warnings, "config": config.to_dict(), "statistics": {"fingerprints": total_hashes,
                "reference_streams": len(references), "matching_seconds": time.monotonic()-started,
                "fingerprinting_seconds": fingerprinting_seconds,
                "verification_seconds": verification_seconds,
                "fingerprint_cache_hits": cache_hits,
                "fingerprint_cache_misses": cache_misses,
                "accepted_matches": sum(m["accepted"] for m in matches)}}
        cancel.check()
        validate(sync, "sync_map")
        atomic_json(sync_map_path, sync)
        return sync
    except sqlite3.OperationalError:
        cancel.check()
        raise
    finally:
        index.close()
        temporary.cleanup()
