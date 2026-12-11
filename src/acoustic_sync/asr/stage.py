"""Stage-1 pipeline integration (t03): per-source transcription, statuses,
progress and cooperative cancellation.

Coverage (R-001): every source with at least one extracted reference is
transcribed; sources with ``error`` status and no references are skipped but
remain visible in the run report through the caller's ``failed_media`` path.
Resilience (R-007): an ASR failure on one source never aborts the run — the
failed source is reported as ``{"file_path", "error"}`` and the caller folds it
into ``failed_media``/``partial``. Cancellation is cooperative: ``cancel.check()``
runs before every source and every reference, so ``Cancelled`` propagates
exactly like in the extraction stage.

Cache granularity is one transcript document per source file (R-005): the key
uses the source file path/size/mtime_ns plus sample_rate, engine, model,
language and schema version, so a re-run hits even though extraction writes
fresh reference WAVs under ``tmp_audio/<run_id>``.
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from acoustic_sync.contracts import VERSION, validate
from acoustic_sync.runtime import Cancelled, Cancellation
from .cache import cache_key

log = logging.getLogger("acoustic_sync.asr.stage")


def transcribe_stage(manifest, config, transcriber, cache, cancel=None, progress=None):
    """Transcribe every eligible source; return a summary dict.

    Summary keys: ``entries`` (transcript entry dicts in manifest order),
    ``document`` (validated transcript document, possibly empty), ``failures``
    (one ``{"file_path", "error"}`` per failed source), ``sources``,
    ``cache_hits``, ``cache_misses``, ``engine``, ``model`` and ``seconds``
    (wall clock). ``Cancelled`` propagates unchanged.
    """
    if transcriber is None:
        raise ValueError("transcriber is required (asr_mode 'off' must skip the stage)")
    cancel = cancel or Cancellation()
    cancel.check()
    started = time.monotonic()
    sources = [m for m in manifest["media"]
               if m["status"] != "error" and m.get("references")]
    engine = getattr(transcriber, "engine", "") or "unknown"
    model = getattr(transcriber, "model", "") or "none"
    outcomes = {}

    def process(source):
        cancel.check()
        references = source["references"]
        key = cache_key(source["file_path"], source["size"], source["mtime_ns"],
                        references[0]["sample_rate"], engine, model, config.asr_language)
        document = cache.get(key)
        if document is not None:
            return {"entries": document["transcripts"], "error": None}
        tick = time.monotonic()
        entries, error = [], None
        try:
            for reference in references:
                cancel.check()
                result = transcriber.transcribe(reference["wav_path"])
                entries.append(_entry(source, reference, result, engine, model, config))
            cache.put(key, _document(entries))
        except Cancelled:
            raise
        except Exception as failure:  # R-007: isolate the failing source.
            error = f"{type(failure).__name__}: {failure}"
            log.warning("ASR failed for %s: %s", source["file_path"], error)
            entries = []
        elapsed = time.monotonic() - tick
        for entry in entries:
            entry["statistics"]["elapsed_seconds"] = elapsed
        return {"entries": entries, "error": error}

    total = len(sources)
    completed = 0
    if progress:
        progress("transcribing", 0, total, "Transcribing audio references")
    executor = ThreadPoolExecutor(max_workers=config.workers)
    try:
        futures = {executor.submit(process, source): source for source in sources}
        for future in as_completed(futures):
            source = futures[future]
            outcomes[source["id"]] = future.result()  # Cancelled propagates.
            completed += 1
            if progress:
                progress("transcribing", completed, total, source["relative_path"])
    except BaseException:
        cancel.cancel()
        raise
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
    cancel.check()

    entries, failures = [], []
    for source in manifest["media"]:  # Manifest order is deterministic.
        outcome = outcomes.get(source["id"])
        if outcome is None:
            continue
        entries.extend(outcome["entries"])
        if outcome["error"]:
            failures.append({"file_path": source["file_path"], "error": outcome["error"]})
    return {"entries": entries, "document": _document(entries), "failures": failures,
            "sources": total, "cache_hits": cache.hits, "cache_misses": cache.misses,
            "engine": engine, "model": model, "seconds": time.monotonic() - started}


def _entry(source, reference, result, engine, model, config):
    segments, word_count = [], 0
    for segment in result.segments:
        words = [{"start_s": word.start_s, "end_s": word.end_s, "text": word.text}
                 for word in segment.words]
        word_count += len(words)
        segments.append({"start_s": segment.start_s, "end_s": segment.end_s,
                         "text": segment.text, "words": words})
    return {"media_id": source["id"], "file_path": source["file_path"],
            "language": result.language or config.asr_language,
            "engine": engine, "model": model,
            "sample_rate": reference["sample_rate"],
            "origin_samples": reference["origin_samples"],
            "stream_index": reference["stream_index"],
            "duration_seconds": result.duration_seconds,
            "segments": segments,
            "statistics": {"segment_count": len(segments), "word_count": word_count,
                           "elapsed_seconds": 0.0}}


def _document(entries):
    return validate({"schema_version": VERSION, "transcripts": entries}, "transcript")
