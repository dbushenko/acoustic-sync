#!/usr/bin/env python3
"""t11 deterministic measurement run: E-2 M1–M4, RAM, offline, E-1 regression.

Produces a JSON metrics file consumed by ``sdlc-runs/20261210-0937/t11-report.md``.
Everything is seed-deterministic: the E-2 generator uses a fixed seed and the
oracle transcriber replaces real ASR for timing purposes (see the report for
why). Run from the project root:

    .venv/bin/python scripts/benchmark_t11.py [--seed 20261210] [--sources 20]
        [--min-minutes 5] [--max-minutes 30] [--skip-e1] [--reuse-e2]

Configurations measured (the "галочка" matrix from R-025):
  A  asr_mode=off                    — pure acoustic full search (baseline)
  B  text stage on, acoustic_fallback=False — default narrowed search
  C  text stage on, acoustic_fallback=True  — "добивание" checkbox on
  B2 rerun of B                      — cache check (0 ASR calls, spec M4)
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import socket
import sys
import threading
import time
from dataclasses import asdict, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psutil  # noqa: E402

from acoustic_sync.config import Config  # noqa: E402
from acoustic_sync.pipeline import run as pipeline_run  # noqa: E402
from tests.fixtures.benchmark_e2 import generate  # noqa: E402
from tests.fixtures.t11_benchmark import OracleTranscriber, evaluate  # noqa: E402

# Baseline reference from docs/validation-report.md (E-1: 100 sources x 8 s,
# matching-only benchmark): elapsed 7.156 s, peak RSS 140.18 MiB.
E1_BASELINE = {"elapsed_seconds": 7.156, "peak_rss_mib": 140.18}


class RssSampler:
    """Samples process RSS in a background thread; records the peak."""

    def __init__(self):
        self.peak_bytes = 0
        self._stop = threading.Event()
        self._thread = None

    def _loop(self):
        process = psutil.Process()
        while not self._stop.is_set():
            try:
                rss = process.memory_info().rss
            except Exception:
                return
            if rss > self.peak_bytes:
                self.peak_bytes = rss
            self._stop.wait(0.02)

    def __enter__(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        return False


@contextlib.contextmanager
def offline_guard(attempts):
    """Count and block every outgoing connection attempt (R-027 evidence)."""
    originals = (socket.socket.connect, socket.create_connection, socket.getaddrinfo)

    def blocked(*args, **kwargs):
        attempts.append(str(args[1] if len(args) > 1 else args)[:200])
        raise OSError(f"offline guard: outgoing connection attempt blocked: {args[:2]!r}")

    socket.socket.connect = blocked
    socket.create_connection = blocked
    socket.getaddrinfo = blocked
    try:
        yield
    finally:
        (socket.socket.connect, socket.create_connection, socket.getaddrinfo) = originals


def directory_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(entry.stat().st_size for entry in path.rglob("*") if entry.is_file())


def load_json(path: Path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def run_configuration(name, input_dir, out_dir, config, transcriber=None):
    out_dir.mkdir(parents=True, exist_ok=True)
    oracle_calls_before = getattr(transcriber, "calls", None)
    with RssSampler() as sampler:
        started = time.monotonic()
        report = pipeline_run(input_dir, out_dir / "timeline.xml", config,
                              transcriber=transcriber)
        wall = time.monotonic() - started
    summary = {
        "wall_seconds": wall,
        "report_elapsed_seconds": report.get("elapsed_seconds"),
        "peak_rss_bytes": sampler.peak_bytes,
        "peak_rss_mib": round(sampler.peak_bytes / 1024 / 1024, 2),
        "stages": report.get("stages", {}),
        "transcription": report.get("transcription"),
        "text_matching": report.get("text_matching"),
        "statistics": report.get("statistics", {}),
        "groups": report.get("groups"),
        "unmatched": report.get("unmatched"),
        "status": report.get("status"),
        "warnings": report.get("warnings", []),
        "oracle_calls": (getattr(transcriber, "calls", 0) - oracle_calls_before)
        if transcriber is not None else None,
    }
    sync = load_json(out_dir / "sync_map.json")
    summary["sync_matches_total"] = len(sync.get("matches", []))
    summary["sync_matches_accepted"] = sum(1 for m in sync.get("matches", []) if m.get("accepted"))
    return summary, sync


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--sources", type=int, default=20)
    parser.add_argument("--min-minutes", type=float, default=5.0)
    parser.add_argument("--max-minutes", type=float, default=30.0)
    parser.add_argument("--group-size", type=int, default=3)
    parser.add_argument("--max-offset-seconds", type=int, default=45)
    parser.add_argument("--workdir", type=Path, default=ROOT / "results" / "t11")
    parser.add_argument("--metrics", type=Path,
                        default=ROOT / "sdlc-runs" / "20261210-0937" / "t11-metrics.json")
    parser.add_argument("--skip-e1", action="store_true")
    parser.add_argument("--reuse-e2", action="store_true",
                        help="reuse an existing E-2 set instead of regenerating")
    args = parser.parse_args()

    workdir = args.workdir
    e2_dir = workdir / "e2"
    workdir.mkdir(parents=True, exist_ok=True)

    machine = platform.machine()
    cpu_count = os.cpu_count() or 1
    total_ram_bytes = psutil.virtual_memory().total

    # ---- E-2 generation (seed-deterministic) -------------------------------
    if args.reuse_e2 and (e2_dir / "ground_truth.json").exists():
        truth = load_json(e2_dir / "ground_truth.json")
        generation_seconds = 0.0
    else:
        generation_started = time.monotonic()
        truth = generate(e2_dir, seed=args.seed, num_sources=args.sources,
                         min_minutes=args.min_minutes, max_minutes=args.max_minutes,
                         group_size=args.group_size,
                         max_offset_seconds=args.max_offset_seconds)
        generation_seconds = time.monotonic() - generation_started
    total_audio_seconds = sum(source["duration_seconds"] for source in truth["sources"])
    e2_info = {
        "directory": str(e2_dir), "seed": args.seed, "num_sources": truth["num_sources"],
        "group_size": truth["group_size"], "expected_offsets": len(truth["expected_offsets"]),
        "total_audio_minutes": round(total_audio_seconds / 60, 2),
        "generation_seconds": round(generation_seconds, 2),
        "duration_range_minutes": truth["duration_range_minutes"],
        "max_offset_seconds": truth["max_offset_seconds"],
    }
    print(f"[e2] {args.sources} sources, {total_audio_seconds/60:.1f} min audio, "
          f"generated in {generation_seconds:.1f}s", flush=True)

    offline_attempts: list[str] = []
    configurations = {}
    evaluations = {}

    base_config = Config(cache_dir=str(workdir / "cache"), workers=min(4, cpu_count))

    with offline_guard(offline_attempts):
        # A: pure acoustic full search — the baseline path (R-024 reference).
        config_a = replace(base_config, asr_mode="off")
        configurations["A_acoustic_off"], sync_a = run_configuration(
            "A", e2_dir, workdir / "out-A", config_a)
        evaluations["A"] = evaluate(sync_a, truth)
        print(f"[A] wall={configurations['A_acoustic_off']['wall_seconds']:.1f}s "
              f"rss={configurations['A_acoustic_off']['peak_rss_mib']}MiB", flush=True)

        # B: text stage on (oracle transcriber), narrowing on (default checkbox off).
        config_b = replace(base_config, asr_mode="faster-whisper")
        configurations["B_text_narrowed"], sync_b = run_configuration(
            "B", e2_dir, workdir / "out-B", config_b,
            transcriber=OracleTranscriber(e2_dir, truth))
        evaluations["B"] = evaluate(sync_b, truth)
        print(f"[B] wall={configurations['B_text_narrowed']['wall_seconds']:.1f}s "
              f"rss={configurations['B_text_narrowed']['peak_rss_mib']}MiB", flush=True)

        # C: "добивать акустикой" checkbox on — full search restored.
        config_c = replace(config_b, acoustic_fallback=True)
        configurations["C_fallback_on"], sync_c = run_configuration(
            "C", e2_dir, workdir / "out-C", config_c,
            transcriber=OracleTranscriber(e2_dir, truth))
        evaluations["C"] = evaluate(sync_c, truth)
        print(f"[C] wall={configurations['C_fallback_on']['wall_seconds']:.1f}s "
              f"rss={configurations['C_fallback_on']['peak_rss_mib']}MiB", flush=True)

        # B2: cache rerun — spec M4 requires zero ASR calls on identical inputs.
        configurations["B2_cache_rerun"], _ = run_configuration(
            "B2", e2_dir, workdir / "out-B2", config_b,
            transcriber=OracleTranscriber(e2_dir, truth))
        print(f"[B2] wall={configurations['B2_cache_rerun']['wall_seconds']:.1f}s", flush=True)

        # D: cache-limit enforcement on a set exceeding the limit (R-026).
        limit_bytes = 64 * 1024
        config_d = replace(base_config, asr_mode="faster-whisper",
                           cache_dir=str(workdir / "cache-limit"),
                           cache_limit_bytes=limit_bytes)
        configurations["D_cache_limit"], _ = run_configuration(
            "D", e2_dir, workdir / "out-D", config_d,
            transcriber=OracleTranscriber(e2_dir, truth))
        cache_limit_ok = directory_size(workdir / "cache-limit") <= limit_bytes
        configurations["D_cache_limit"]["cache_limit_bytes"] = limit_bytes
        configurations["D_cache_limit"]["cache_size_within_limit"] = cache_limit_ok
        print(f"[D] cache limit {limit_bytes} B enforced: {cache_limit_ok} "
              f"(size={directory_size(workdir / 'cache-limit')})", flush=True)

    # ---- E-1 regression (matching-only benchmark, 100 x 8 s) ---------------
    e1_info = {"skipped": True}
    if not args.skip_e1:
        e1_output = workdir / "e1-benchmark.json"
        e1_started = time.monotonic()
        import subprocess
        completed = subprocess.run(
            [sys.executable, "-m", "tests.performance.benchmark",
             "--files", "100", "--output", str(e1_output)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=1800)
        e1_wall = time.monotonic() - e1_started
        if completed.returncode != 0:
            e1_info = {"skipped": False, "error": completed.stderr[-2000:], "returncode": completed.returncode}
        else:
            report = load_json(e1_output)
            e1_info = {"skipped": False, "report": report, "wall_seconds": round(e1_wall, 3),
                       "baseline": E1_BASELINE}
            print(f"[e1] benchmark elapsed={report.get('elapsed_seconds')}s", flush=True)

    # ---- Derived metrics -------------------------------------------------
    wall = {name: entry["wall_seconds"] for name, entry in configurations.items()}
    speedup_b_vs_a = wall["A_acoustic_off"] / wall["B_text_narrowed"] if wall["B_text_narrowed"] else None
    speedup_c_vs_a = wall["A_acoustic_off"] / wall["C_fallback_on"] if wall["C_fallback_on"] else None

    cache_b_size = directory_size(workdir / "cache")
    transcription_b = configurations["B_text_narrowed"].get("transcription") or {}
    transcription_b2 = configurations["B2_cache_rerun"].get("transcription") or {}

    metrics = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "python": sys.version.split()[0], "machine": machine, "cpu_count": cpu_count,
            "total_ram_bytes": total_ram_bytes,
            "numpy": _module_version("numpy"), "scipy": _module_version("scipy"),
            "psutil": _module_version("psutil"),
            "platform": platform.platform(),
        },
        "e2": e2_info,
        "wall_seconds": wall,
        "m1_speed": {
            "speedup_B_vs_A": round(speedup_b_vs_a, 3) if speedup_b_vs_a else None,
            "speedup_C_vs_A": round(speedup_c_vs_a, 3) if speedup_c_vs_a else None,
            "goal_3x": "target per A-11; acceptance decided after this measurement",
        },
        "m2_m3": evaluations,
        "comparisons": {
            "A_fingerprints": configurations["A_acoustic_off"]["statistics"].get("fingerprints"),
            "B_fingerprints": configurations["B_text_narrowed"]["statistics"].get("fingerprints"),
            "C_fingerprints": configurations["C_fallback_on"]["statistics"].get("fingerprints"),
            "A_acoustic_matches_all": configurations["A_acoustic_off"]["sync_matches_total"],
            "B_acoustic_matches_all": configurations["B_text_narrowed"]["sync_matches_total"],
            "C_acoustic_matches_all": configurations["C_fallback_on"]["sync_matches_total"],
            "A_accepted": configurations["A_acoustic_off"]["sync_matches_accepted"],
            "B_accepted": configurations["B_text_narrowed"]["sync_matches_accepted"],
            "C_accepted": configurations["C_fallback_on"]["sync_matches_accepted"],
            "B_text_comparison_count": (configurations["B_text_narrowed"].get("text_matching") or {}).get("comparison_count"),
            "C_text_comparison_count": (configurations["C_fallback_on"].get("text_matching") or {}).get("comparison_count"),
            "naive_source_pairs": args.sources * (args.sources - 1) // 2,
        },
        "m4_cache": {
            "cache_dir_size_bytes_after_B": cache_b_size,
            "B_transcription": transcription_b,
            "B2_transcription": transcription_b2,
            "B2_oracle_calls": configurations["B2_cache_rerun"].get("oracle_calls"),
            "zero_asr_calls_on_rerun": transcription_b2.get("cache_misses") == 0,
            "D_cache_limit": {"limit_bytes": limit_bytes,
                              "size_within_limit": cache_limit_ok},
            "limit_enforcement_unit_tests": "tests/unit/test_asr.py (LRU eviction)",
        },
        "offline": {"outgoing_connection_attempts": len(offline_attempts),
                    "attempts": offline_attempts[:10]},
        "e1_regression": e1_info,
        "config_defaults": asdict(base_config),
    }

    args.metrics.parent.mkdir(parents=True, exist_ok=True)
    with open(args.metrics, "w", encoding="utf-8") as handle:
        json.dump(metrics, handle, ensure_ascii=False, indent=2, sort_keys=True)
    print(f"[done] metrics written to {args.metrics}", flush=True)
    print(json.dumps({
        "speedup_B_vs_A": metrics["m1_speed"]["speedup_B_vs_A"],
        "speedup_C_vs_A": metrics["m1_speed"]["speedup_C_vs_A"],
        "offline_attempts": len(offline_attempts),
        "B2_zero_asr": metrics["m4_cache"]["zero_asr_calls_on_rerun"],
    }, ensure_ascii=False))


def _module_version(name):
    try:
        module = __import__(name)
        return getattr(module, "__version__", "unknown")
    except ImportError:
        return "missing"


if __name__ == "__main__":
    main()