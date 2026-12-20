"""Run explicitly: python -m tests.performance.benchmark --files 100."""
import argparse
import json
import os
from pathlib import Path
import platform
import tempfile
import threading
import time
import psutil
from acoustic_sync.config import Config
from acoustic_sync.contracts import atomic_json
from acoustic_sync.matching.engine import match
from tests.fixtures.audio import recording, write_wav, manifest_for


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--files", type=int, default=100)
    parser.add_argument("--workers", type=int, default=Config().workers)
    parser.add_argument("--cache-dir", type=Path,
                        help="Use the fingerprint cache in this directory (default: disabled)")
    parser.add_argument("--repeat", type=int, default=1,
                        help="Run matching this many times on the same generated files")
    parser.add_argument("--output", type=Path, default=Path("benchmark_report.json"))
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be >= 1")
    done = threading.Event()
    rss = []
    def sample():
        process = psutil.Process()
        while not done.wait(.1):
            total = process.memory_info().rss
            for child in process.children(recursive=True):
                try:
                    total += child.memory_info().rss
                except psutil.Error:
                    pass
            rss.append(total)
    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="acoustic-benchmark-") as temporary:
            folder = Path(temporary)
            paths = []
            for i in range(args.files):
                group, part = divmod(i, 5)
                path = folder/f"group{group:03d}-clip{part}.wav"
                x = recording(24, seed=group+100)
                write_wav(path, x[part*3*22050:(part*3+8)*22050])
                paths.append(path)
            manifest = folder/"manifest.json"
            atomic_json(manifest, manifest_for(paths))
            config = Config(workers=args.workers,
                            fingerprint_cache_enabled=args.cache_dir is not None,
                            fingerprint_cache_dir=str(args.cache_dir or (folder/"cache")))
            runs = []
            result = None
            first = None
            for index in range(args.repeat):
                started = time.monotonic()
                result = match(manifest, folder/f"sync-{index}.json", config)
                first = first or result
                runs.append({"elapsed_seconds": time.monotonic()-started,
                             "statistics": result["statistics"]})
            result = first
            elapsed = runs[0]["elapsed_seconds"]
            report = {"platform":platform.platform(),"processor":platform.processor(),"logical_cpus":os.cpu_count(),
                      "python":platform.python_version(),"files":args.files,"source_duration_seconds":args.files*8,
                      "workers":args.workers,"fingerprint_cache":args.cache_dir is not None,
                      "elapsed_seconds":elapsed,"peak_rss_mb":max(rss,default=0)/1024**2,
                      "peak_rss_scope":"parent + worker processes",
                      "groups":len(result["groups"]),"unmatched":len(result["unmatched_clips"]),
                      "statistics":result["statistics"],"runs":runs,
                      "scope":"Module B; deterministic 8-second mono PCM sources, 5 overlapping clips per group"}
            atomic_json(args.output, report)
            print(json.dumps(report, indent=2))
    finally:
        done.set()
        thread.join()


if __name__ == "__main__":
    main()
