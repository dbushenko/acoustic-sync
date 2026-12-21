"""Picklable matching work units and the bounded multi-process runner."""
import multiprocessing
import time

import numpy as np

from acoustic_sync.runtime import Cancellation
from .cache import write_fingerprints
from .candidates import candidates
from .confidence import confidence
from .fingerprints import FingerprintSettings, fingerprint_chunks
from .index import FingerprintIndex
from .refinement import refine

_READONLY_INDEX = None
_VERIFICATION_REFERENCES = None


def open_readonly_index(index_path, temp_store_in_memory=True):
    """Pool initializer: open one read-only index connection per worker."""
    global _READONLY_INDEX
    _READONLY_INDEX = FingerprintIndex.readonly(index_path, temp_store_in_memory)


def open_verification(references):
    """Pool initializer (and serial setup): share references with verifiers."""
    global _VERIFICATION_REFERENCES
    _VERIFICATION_REFERENCES = references


def fingerprint_reference(payload):
    """Fingerprint one reference and persist its rows at ``output_path``."""
    cancel = Cancellation(payload.get("cancel_path"))
    started = time.monotonic()
    settings = FingerprintSettings(**payload["settings"])
    hash_parts = []
    time_parts = []
    for rows in fingerprint_chunks(payload["wav_path"], payload["sample_rate"],
                                   cancel, settings):
        if rows:
            array = np.asarray(rows, dtype=np.int64)
            hash_parts.append(array[:, 0])
            time_parts.append(array[:, 1])
    if hash_parts:
        hashes = np.concatenate(hash_parts)
        times = np.concatenate(time_parts)
    else:
        hashes = np.empty(0, dtype=np.int64)
        times = np.empty(0, dtype=np.int64)
    write_fingerprints(payload["output_path"], payload["cache_key"], hashes, times)
    return {"stream_id": payload["stream_id"], "count": int(len(hashes)),
            "seconds": time.monotonic() - started, "output_path": payload["output_path"]}


def find_candidates(payload):
    """Find all offset hypotheses for one reference stream, without verifying."""
    cancel = Cancellation(payload.get("cancel_path"))
    started = time.monotonic()
    index = _READONLY_INDEX
    owns_index = index is None
    if owns_index:
        index = FingerprintIndex.readonly(payload["index_path"],
                                          payload.get("temp_store_in_memory", True))
    try:
        stream_id = payload["stream_id"]
        hypotheses = candidates(index, stream_id, payload["sample_rate"], cancel)
        return {"stream_id": stream_id, "hypotheses": hypotheses,
                "seconds": time.monotonic() - started}
    finally:
        if owns_index:
            index.close()


def _verify_one(references, stream_id, candidate, sample_rate, frame_seconds,
                min_overlap, confidence_threshold, cancel):
    """Refine, score and classify one candidate into a sync-map record."""
    ref = references[stream_id]
    other = references[candidate["b_stream"]]
    evidence = refine(candidate, ref, other, sample_rate, cancel, frame_seconds,
                      profile_a=ref.get("activity_profile"),
                      profile_b=other.get("activity_profile"))
    score, reason = confidence(candidate, evidence, min_overlap)
    accepted = reason == "verified" and score >= confidence_threshold
    if accepted and evidence.get("reason") == "verified_local":
        reason = "verified_local"
    if reason == "verified" and not accepted:
        reason = "below_confidence_threshold"
    record = {"a_id": ref["media_id"], "b_id": other["media_id"],
              "a_stream": ref["stream_index"], "b_stream": other["stream_index"],
              "offset_samples": evidence.get("offset_samples", candidate["offset_samples"]),
              "confidence": score, "accepted": accepted, "reason": reason,
              "evidence": {**candidate, **evidence}}
    record["offset_seconds"] = record["offset_samples"] / sample_rate
    return record


def match_reference(payload):
    """Find, verify and score every candidate for one reference stream.

    The stream is compared only with lower-numbered streams, exactly like the
    serial matcher.  Returning plain dictionaries keeps the result independent
    of worker completion order.
    """
    cancel = Cancellation(payload.get("cancel_path"))
    started = time.monotonic()
    index = _READONLY_INDEX
    owns_index = index is None
    if owns_index:
        index = FingerprintIndex.readonly(payload["index_path"],
                                          payload.get("temp_store_in_memory", True))
    try:
        stream_id = payload["stream_id"]
        references = payload["references"]
        sample_rate = payload["sample_rate"]
        frame_seconds = payload["frame_seconds"]
        hypotheses = candidates(index, stream_id, sample_rate, cancel)
        records = []
        for candidate in hypotheses:
            cancel.check()
            records.append(_verify_one(references, stream_id, candidate, sample_rate,
                                       frame_seconds, payload["min_overlap"],
                                       payload["confidence_threshold"], cancel))
        return {"stream_id": stream_id, "hypotheses": len(hypotheses),
                "records": records, "seconds": time.monotonic() - started}
    finally:
        if owns_index:
            index.close()


def verify_candidate(payload):
    """Verify one candidate using references installed by the initializer."""
    cancel = Cancellation(payload.get("cancel_path"))
    started = time.monotonic()
    references = _VERIFICATION_REFERENCES
    if references is None:
        raise RuntimeError("Verification references are not initialised")
    stream_id = payload["stream_id"]
    cancel.check()
    record = _verify_one(references, stream_id, payload["candidate"],
                         payload["sample_rate"], payload["frame_seconds"],
                         payload["min_overlap"], payload["confidence_threshold"], cancel)
    return {"stream_id": stream_id, "ordinal": payload["ordinal"], "record": record,
            "seconds": time.monotonic() - started}


def run_tasks(function, payloads, workers, cancel, on_result=None, initializer=None,
              initargs=()):
    """Run picklable payloads serially or in a bounded process pool.

    ``cancel.event`` is observed by the parent and pool workers are terminated
    if it fires; a cancellation *file* is additionally visible inside workers,
    allowing them to stop between chunks.  Results are returned in completion
    order and every completed result is passed to ``on_result`` immediately.
    """
    payloads = list(payloads)
    if not payloads:
        return []
    cancel.check()
    results = []
    if workers <= 1 or len(payloads) <= 1:
        for payload in payloads:
            cancel.check()
            result = function(payload)
            results.append(result)
            if on_result is not None:
                on_result(result)
        return results
    context = multiprocessing.get_context()
    pool = context.Pool(processes=min(workers, len(payloads)),
                        initializer=initializer, initargs=initargs)
    try:
        pending = [pool.apply_async(function, (payload,)) for payload in payloads]
        while pending:
            cancel.check()
            ready = [job for job in pending if job.ready()]
            if not ready:
                time.sleep(0.05)
                continue
            for job in ready:
                result = job.get()
                pending.remove(job)
                results.append(result)
                if on_result is not None:
                    on_result(result)
        pool.close()
        pool.join()
        return results
    except BaseException:
        pool.terminate()
        pool.join()
        raise
