"""Pipeline lifecycle: JSON stage boundaries, durable reports, owned cleanup."""
from dataclasses import asdict
import logging
from pathlib import Path
import time
import uuid
from acoustic_sync.config import Config
from acoustic_sync.contracts import atomic_json, read_json
from acoustic_sync.runtime import Cancellation, Cancelled
from acoustic_sync.storage import cleanup_owned

log = logging.getLogger("acoustic_sync.pipeline")


def cleanup_temp(path: Path, run_id: str):
    """Never remove another run or an arbitrary user directory."""
    path = path.absolute()
    if path.name != run_id or path.parent.name != "tmp_audio":
        raise ValueError(f"Refusing unsafe cleanup target: {path}")
    cleanup_owned(path, run_id, path.parent)
    try:
        path.parent.rmdir()  # Only remove the parent when it is empty.
    except OSError:
        pass


class OutputLock:
    def __init__(self, directory: Path):
        self.path = directory / ".acoustic-sync.lock"

    def __enter__(self):
        import os
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.handle = self.path.open("x", encoding="utf-8")
        except FileExistsError:
            raise ValueError(f"Output directory is locked by another run: {self.path}. If a process crashed, verify it stopped before removing this lock.") from None
        self.handle.write(str(os.getpid()))
        self.handle.flush()
        return self

    def __exit__(self, *args):
        self.handle.close()
        self.path.unlink(missing_ok=True)


def _stage2_sources(document):
    """One :class:`SourceTranscript` per source for stage 2 (R-011).

    A source may carry several reference streams; stage 2 compares sources,
    not streams, so the transcript with the lowest ``stream_index`` represents
    each media id. Deterministic: sources are ordered by media id.
    """
    from acoustic_sync.textmatch.artifact import SourceTranscript
    best = {}
    for entry in document["transcripts"]:
        current = best.get(entry["media_id"])
        if current is None or entry["stream_index"] < current["stream_index"]:
            best[entry["media_id"]] = entry
    return tuple(SourceTranscript(entry["media_id"], entry["language"],
                                   tuple(entry["segments"]))
                 for _, entry in sorted(best.items()))


def _previous_reuse_key(path):
    """``reuse_key`` of a stored text_matches artifact, or None (R-022)."""
    try:
        return read_json(path, "text_matches").get("reuse_key")
    except Exception:
        return None


def run(input_dir: Path, output_xml: Path, config: Config, cancel: Cancellation | None = None,
        width: int | None = None, height: int | None = None, transcriber=None) -> dict:
    """Run extract → transcribe → text-match → match → export.

    ``transcriber`` overrides the ASR engine (tests inject a double); by
    default it comes from ``create_transcriber(config)`` and the stage is
    skipped when ``asr_mode == "off"`` or the backend cannot load (R-008).
    With transcripts, stage 2 produces ``text_matches.json`` and narrows the
    acoustic search (R-018); an empty stage-2 result is not an error (R-015).
    """
    from acoustic_sync.extraction.preprocess import extract
    from acoustic_sync.matching.engine import match
    from acoustic_sync.timeline.fcp7 import export_xml
    cancel = cancel or Cancellation()
    output_xml = Path(output_xml).resolve()
    directory = output_xml.parent
    if output_xml.suffix.lower() != ".xml":
        raise ValueError("output_xml must have an .xml extension")
    run_id = uuid.uuid4().hex
    temp = Path.cwd() / "tmp_audio" / run_id
    started = time.monotonic()
    report = {"run_id": run_id, "status": "running", "config": asdict(config), "warnings": [], "stages": {}}
    report["acoustic_fallback"] = bool(config.acoustic_fallback)  # R-029: chosen mode
    asr_failures = []
    text_pairs = None

    def progress(stage, completed, total, message):
        atomic_json(directory / "progress.json", {"stage": stage, "completed": completed, "total": total, "message": message})

    with OutputLock(directory):
        from acoustic_sync.logging_config import configure
        configure(directory / "run.log", logging.getLogger("acoustic_sync").level == logging.DEBUG)
        try:
            progress("extraction", 0, 0, "Scanning input directory")
            tick = time.monotonic()
            manifest = extract(input_dir, directory / "media_manifest.json", config, cancel, progress, temp)
            report["stages"]["extraction_seconds"] = time.monotonic()-tick
            if not any(m["status"] != "error" for m in manifest["media"]):
                raise ValueError("No readable media; inspect media_manifest.json for per-file errors")
            cancel.check()
            if transcriber is None and config.asr_mode != "off":
                from acoustic_sync.asr import create_transcriber
                try:
                    transcriber = create_transcriber(config)
                except ImportError as error:
                    # R-008: a missing optional backend degrades to the acoustic path.
                    log.warning("ASR backend unavailable; transcription stage skipped: %s", error)
                    report["warnings"].append(f"ASR backend unavailable; transcription skipped: {error}")
            if transcriber is not None:
                from acoustic_sync.asr import TranscriptCache
                from acoustic_sync.asr.stage import transcribe_stage
                tick = time.monotonic()
                asr = transcribe_stage(manifest, config, transcriber,
                                       TranscriptCache.from_config(config), cancel, progress)
                report["stages"]["transcription_seconds"] = time.monotonic()-tick
                report["transcription"] = {"sources": asr["sources"],
                                          "cache_hits": asr["cache_hits"],
                                          "cache_misses": asr["cache_misses"],
                                          "engine": asr["engine"], "model": asr["model"]}
                atomic_json(directory / "transcripts.json", asr["document"])
                report["transcription"]["artifact"] = str(directory / "transcripts.json")
                asr_failures = asr["failures"]
                # Stage 2 (t04–t06): text matching over the transcripts. An empty
                # result is not an error (R-015): with no pairs the acoustic stage
                # runs its full, un-narrowed search exactly as before (R-021/R-023).
                from acoustic_sync.textmatch.artifact import parameters_from_config, stage2_run
                tick = time.monotonic()
                progress("text_matching", 0, 1, "Comparing source transcripts")
                sources = _stage2_sources(asr["document"])
                parameters = parameters_from_config(config)
                previous_key = _previous_reuse_key(directory / "text_matches.json")
                document = stage2_run(sources, parameters,
                                      artifact_path=directory / "text_matches.json",
                                      protected_paths=[directory / "media_manifest.json"])
                report["stages"]["text_matching_seconds"] = time.monotonic() - tick
                text_pairs = document["pairs"] or None
                report["text_matching"] = {"sources": len(sources),
                                          "pairs": len(document["pairs"]),
                                          "window_count": document["statistics"]["window_count"],
                                          "comparison_count": document["statistics"]["comparison_count"],
                                          "min_similarity": config.min_similarity,
                                          "metric": parameters["metric"],
                                          "artifact_reused": previous_key is not None
                                          and previous_key == document["reuse_key"],
                                          "artifact": str(directory / "text_matches.json")}
                progress("text_matching", 1, 1, f"Stage 2 found {len(document['pairs'])} text pairs")
            cancel.check()
            tick = time.monotonic()
            sync = match(directory / "media_manifest.json", directory / "sync_map.json",
                         config, cancel, progress, text_pairs)
            report["stages"]["matching_seconds"] = time.monotonic()-tick
            cancel.check()
            progress("export", 0, 1, "Building FCP7 XML")
            tick = time.monotonic()
            exported = export_xml(sync, output_xml, fps=config.fps, width=width, height=height)
            report["stages"]["export_seconds"] = time.monotonic()-tick
            report["export"] = exported
            report["statistics"] = sync["statistics"]
            report["groups"] = len(sync["groups"])
            report["unmatched"] = len(sync["unmatched_clips"])
            report["warnings"] = sync["warnings"] + exported.get("warnings", []) + [f"{m['relative_path']}: {w}" for m in sync["media"] for w in m.get("warnings", [])]
            report["failed_media"] = [{"file_path": m["file_path"], "error": m.get("error", m["status"])} for m in sync["media"] if m["status"] in ("error", "extraction_failed")] + asr_failures
            report["status"] = "partial" if report["unmatched"] or report["failed_media"] or report["warnings"] else "completed"
            progress(report["status"], 1, 1, "Timeline exported")
        except Cancelled:
            report["status"] = "cancelled"
            progress("cancelled", 0, 0, "Operation cancelled")
            raise
        except BaseException as error:
            report["status"] = "failed"
            report["error"] = str(error)
            progress("failed", 0, 0, str(error))
            raise
        finally:
            if not config.keep_temp:
                try:
                    cleanup_temp(temp, run_id)
                except Exception as error:
                    log.error("Temporary cleanup failed: %s", error)
                    report["warnings"].append(f"Temporary cleanup failed: {error}")
                    if report["status"] == "completed":
                        report["status"] = "partial"
            report["elapsed_seconds"] = time.monotonic()-started
            atomic_json(directory / "run_report.json", report)
    return report
