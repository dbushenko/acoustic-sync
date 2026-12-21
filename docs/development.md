# Development and CI

Use CPython 3.12/3.13. The source package lives under `src/`; core owns JSON schemas and web owns static assets. Install the development profile from the checkout:

```bash
python -m pip install -r requirements/dev.txt
python -m pip install --no-deps --no-build-isolation -e '.[web,dev]'
python -m pip check
python scripts/check-dependencies.py
python -m pytest -m 'not ffmpeg'
python -m build --no-isolation
python scripts/check-distributions.py
```

Run these inside a venv. The developer profile includes both web and build dependencies. Merely installing the `dev` extra does not include the `web` extra or lock transitive dependencies; the requirements profile is the reproducible entry point.

## Dependency locks

`requirements/runtime.txt`, `web.txt`, `dev.txt`, and `build.txt` pin exact versions, including the applicable transitive dependencies. Web includes runtime; dev includes web and build. Platform markers retain Windows-only colorama. NumPy 2.5.3 requires Python >=3.12 and SciPy 1.18.1 accepts NumPy >=2.0,<2.8 according to PyPI metadata. These were selected together; newer versions are not silently substituted. Metadata sources: [NumPy](https://pypi.org/project/numpy/2.5.3/), [SciPy](https://pypi.org/project/scipy/1.18.1/), [FastAPI](https://pypi.org/project/fastapi/0.141.1/), [jsonschema](https://pypi.org/project/jsonschema/4.26.0/).

The locks pin versions, not artifact hashes; they are not a hash-verified supply-chain lock. FFmpeg and platform system libraries are external and not fixed by pip. Record their versions with performance or integration results. `pyproject.toml` pins direct application dependencies and build backend; installers also pin the complete build-tool profile before a build without isolation.

For updates, inspect PyPI `Requires-Python` and `Requires-Dist` for every changed dependency, update direct pins and the transitive closure together, resolve/install in clean environments, run `pip check` and `scripts/check-dependencies.py`, then run the full six-entry CI matrix. The checker verifies installed exact versions, agreement with pyproject, and each profile's active transitive closure. Retain OS markers. Check wheel availability on the target platforms, not only resolver success. Avoid refreshing locks by blindly copying a globally installed `pip freeze`.

## CI

`.github/workflows/ci.yml` runs on pushes and pull requests with a 3 OS x 2 Python matrix. Each entry installs the dev lock and editable package, runs `pip check` and pytest excluding tests marked `ffmpeg`, builds an sdist and a wheel, installs the wheel, and verifies the CLI entry point, JSON schemas and static index outside the checkout. It also syntax-checks Bash scripts and, on Windows, PowerShell scripts.

FFmpeg installation is an opt-in manual workflow input, `ffmpeg_smoke`. That Ubuntu job installs FFmpeg with apt, runs doctor, and executes `scripts/smoke-ffmpeg.py`. The smoke invokes `sys.executable -m acoustic_sync`, requiring only FFmpeg and ffprobe on PATH. It creates two synthetic audio files and asserts one group, zero orphans, an exact one-second camera offset, and xmeml4 clipitems. This fixture does not establish general matching accuracy, all-stream preservation, scalability or Premiere compatibility. The revised smoke awaits execution. Tests that require FFmpeg should use the `ffmpeg` marker and skip clearly when required binaries are absent.

On 2026-12-20 the complete local suite passed 181 tests plus 28 subtests, with one upstream deprecation warning involving Starlette/AnyIO. Browser QA previously passed for the 13-source rational-FPS partial-result workflow. Local `pip check`, exact dependency-closure validation, distribution build and package-asset checks passed in earlier validation. The Windows dev installer succeeded against an existing local venv without system dependency provisioning; macOS/Linux installers have only been syntax-checked. These results do not establish a successful CI matrix run. See the [validation report](validation-report.md), [installation scope](installation.md), and [Premiere checklist](premiere-validation.md).

On 2026-12-21, after quality-ranked verification windows, trimmed-spread handling, local-only acceptance and the timeline-name option were added, the local suite passed 265 tests plus 34 subtests with one warning. This is a local result, not evidence of a CI matrix run.

After the two-phase parallel verification and configurable SQLite temp-store changes, the full local suite passed 280 tests plus 34 subtests with one external Starlette/TestClient warning. This is also a local result, not evidence of a CI matrix run.

## Measured matching benchmark

`tests.performance.benchmark` supports `--workers`, `--cache-dir` and `--repeat`. The measurements in this section were recorded on 2026-12-20 and 2026-12-21, before the 2026-12-21 activity-profile, trimmed-spread, local-acceptance and timeline-name changes, and before the later configurable SQLite `temp_store`/read-only `mmap_size` settings, longest-processing-time-first candidate scheduling, two-phase parallel verification and the CLI/web memory toggle; they were not re-run for the current implementation. The first measurement was recorded on 2026-12-20 (Linux 7.0.0-48, Python 3.14.4, 16 logical CPUs, NumPy 2.5.3, SciPy 1.18.1):

| Configuration | Elapsed | Peak RSS | Fingerprinting | Verification | Cache hits |
| --- | --- | --- | --- | --- | --- |
| 1 worker, cache off | 10.107 s | 152.68 MiB | 6.592 s | 3.415 s | 0 / 100 |
| 8 workers, cache off | 4.268 s | 1237.74 MiB | 2.451 s | 1.715 s | 0 / 100 |
| 8 workers, cold cache | 4.437 s | 1238.84 MiB | 2.534 s | 1.807 s | 0 / 100 |
| 8 workers, warm cache | 2.153 s | 1238.84 MiB | 0.382 s | 1.713 s | 100 / 0 |

All rows used 100 eight-second deterministic mono sources in five overlapping clips per group, produced 20 groups and zero unmatched sources, emitted 158,937 fingerprints and accepted 140 matches. The warm-cache row is the second matching run on the same generated files and cache; its cache-hit count is 100. The local JSON reports were saved outside version control. Peak RSS covers the parent and worker process tree; the main cost is eight Python/NumPy worker processes (the cache hits do not remove the matching workers). The 8-worker case therefore trades about 1.2 GiB of RSS for lower wall time.

The previous Windows measurement (7.156 seconds, 140.18 MiB, serial implementation) remains historical evidence for the pre-parallel code. These measurements exclude media extraction, XML export and Premiere import. The 100-file set is a short-file microbenchmark: process start-up, candidate-query granularity and cache I/O limit its speedup and do not predict long-recording behavior. Do not treat the generated group construction as real-world accuracy evidence.

An additional ad hoc check used a preserved local synthetic set of 20 sources, five to thirty minutes each (281 minutes total, six groups and two independent sources) from earlier work. With eight workers and the cache disabled, matching took 276.406 seconds (47.110 seconds fingerprinting, 229.286 seconds verification) and produced 18 accepted matches, 432 match records, six groups and two unmatched sources. The recorded serial baseline on the same environment was 1047.678 seconds with the same accepted-match/record/group/unmatched counts; after mapping media IDs to source paths, all 432 candidate records, accepted flags, reasons and offsets matched that baseline; group membership and the unmatched list also matched. The current branch does not contain that fixture generator, so this is supporting local evidence rather than a reproducible package benchmark.

### Speedup measurement, 2026-12-21

The same local 20-source synthetic control set (281 minutes total, six groups, two independent sources) was re-run on the same machine on 2026-12-21: Ubuntu 26.04.1, Linux 7.0.0-48 x86_64, AMD Ryzen 7 6800HS, 16 logical CPUs, 14 GiB RAM, Python 3.14.4, sqlite3 3.46.1, NumPy 2.5.3, SciPy 1.18.1, 8 workers, fingerprint cache disabled. Runs were started from the project root with:

```bash
python -m acoustic_sync match --manifest results/t11/e2/manifest.json --sync_map <new file> \
  --workers 8 --no-fingerprint-cache --fps 25 --min-overlap 1.0 --confidence-threshold 70 --sample-rate 22050
```

| Run | matching_seconds | fingerprinting_seconds | verification_seconds | Peak RSS (process tree) |
| --- | --- | --- | --- | --- |
| Reference, 2026-12-20 | 276.4055 s | 47.1101 s | 229.2861 s | not recorded |
| Baseline, unchanged code HEAD `ba26168` | 242.2778 s | 42.1026 s | 200.1705 s | 2439.9 MiB |
| Speedup branch, optimized matching | 116.7060 s | 39.8756 s | 76.8272 s | 2392.2 MiB |

`matching_seconds` is 57.78% below the reference and 51.83% below the baseline; peak RSS of the parent plus worker processes is 0.98x the baseline. Both new runs used eight workers and `--no-fingerprint-cache`. The optimized run's `sync_map` matched the reference in every field except the three timings (432 match records, 18 accepted matches, six groups, two unmatched sources, 3,345,157 fingerprints); it exits with code 2 because of the two unmatched sources. The baseline, optimized run, comparison reports and process metrics are saved under the untracked local directory `sdlc-runs/20261221-0847/` (`baseline/` and `after/`); they are not part of the repository. This remains one local synthetic control set on one machine, not a universal benchmark or a Premiere accuracy guarantee.

The measurements in this section predate the current configurable SQLite `temp_store=MEMORY`/read-only `mmap_size` settings, longest-processing-time-first candidate scheduling, two-phase parallel verification and the CLI/web memory toggle. No new performance or memory measurements were taken after these changes, so this section makes no speedup or memory-change claim for them.

## Package checks

`python scripts/check-package.py` verifies installed schemas and web assets; run from outside the checkout after installing a built wheel to avoid source-tree masking. Build both distribution formats so the wheel rebuilt from the sdist exercises resource inclusion. `MANIFEST.in` includes docs, installer/launcher and verification scripts, requirements, tests and fixture generators, JSON schemas and static web assets in the source distribution. The wheel contains only `acoustic_sync` and distribution metadata; tests and fixture generators are intentionally excluded.

`python scripts/check-distributions.py` checks this separation and required source-release files; CI runs it after building. Generated private media, extracted references, SQLite databases, bytecode and local runtime downloads do not belong in release artifacts.

## Design boundaries

Maintain JSON-only stage boundaries, deterministic sample offsets, finite JSON numbers, strong-edge graph consistency and readable-media retention. Keep web imports optional. Add meaningful tests for timing math, multistream origins, cycle rejection, cancellation/cleanup containment, malformed contracts and export channel/link structure. Future work such as calibrated scoring or drift correction needs explicit acceptance criteria before being described as implemented. Local-only acceptance (`verified_local`) is a bounded confirmation of a recorded interval, not drift correction; it adds a review warning and never applies a speed change.
