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

## JavaScript settings tests

The web UI keeps settings persistence, numeric conversion and form validation in `src/acoustic_sync/web/static/settings.js`. The mandatory Node test [`tests/js/settings.test.js`](../tests/js/settings.test.js) covers that module without npm packages, a `package.json`, network access or FFmpeg. Running it requires Node.js 18+ on `PATH`; the Python installers and the dev profile do not install Node.js (see [installation](installation.md)).

```bash
node --version
node --test tests/js/settings.test.js
```

The direct Node test reported 18 passing tests in the verified local environment.

`python -m pytest -m 'not ffmpeg'` also runs the pytest wrapper [`tests/unit/test_web_settings_js.py`](../tests/unit/test_web_settings_js.py), which invokes the same Node test with a timeout. When Node.js is missing or older than 18, the wrapper fails with an explicit message; it does not skip the test. CI installs Node.js 22 with `actions/setup-node@v4` in the `test` job before the pytest step. The verified local environment ran Node.js v24.15.0 (Node 24).

## Dependency locks

`requirements/runtime.txt`, `web.txt`, `dev.txt`, and `build.txt` pin exact versions, including the applicable transitive dependencies. Web includes runtime; dev includes web and build. Platform markers retain Windows-only colorama. NumPy 2.5.3 requires Python >=3.12 and SciPy 1.18.1 accepts NumPy >=2.0,<2.8 according to PyPI metadata. These were selected together; newer versions are not silently substituted. Metadata sources: [NumPy](https://pypi.org/project/numpy/2.5.3/), [SciPy](https://pypi.org/project/scipy/1.18.1/), [FastAPI](https://pypi.org/project/fastapi/0.141.1/), [jsonschema](https://pypi.org/project/jsonschema/4.26.0/).

The locks pin versions, not artifact hashes; they are not a hash-verified supply-chain lock. FFmpeg and platform system libraries are external and not fixed by pip. Record their versions with performance or integration results. `pyproject.toml` pins direct application dependencies and build backend; installers also pin the complete build-tool profile before a build without isolation.

For updates, inspect PyPI `Requires-Python` and `Requires-Dist` for every changed dependency, update direct pins and the transitive closure together, resolve/install in clean environments, run `pip check` and `scripts/check-dependencies.py`, then run the full six-entry CI matrix. The checker verifies installed exact versions, agreement with pyproject, and each profile's active transitive closure. Retain OS markers. Check wheel availability on the target platforms, not only resolver success. Avoid refreshing locks by blindly copying a globally installed `pip freeze`.

## CI

`.github/workflows/ci.yml` runs on pushes and pull requests with a 3 OS x 2 Python matrix. Each entry installs Node.js 22 with `actions/setup-node@v4` before running the tests, installs the dev lock and editable package, runs `pip check` and pytest excluding tests marked `ffmpeg` (including the pytest wrapper for `tests/js/settings.test.js`), builds an sdist and a wheel, installs the wheel, and verifies the CLI entry point, JSON schemas and static index outside the checkout. It also syntax-checks Bash scripts and, on Windows, PowerShell scripts.

FFmpeg installation is an opt-in manual workflow input, `ffmpeg_smoke`. That Ubuntu job installs FFmpeg with apt, runs doctor, and executes `scripts/smoke-ffmpeg.py`. The smoke invokes `sys.executable -m acoustic_sync`, requiring only FFmpeg and ffprobe on PATH. It creates two synthetic audio files and asserts one group, zero orphans, an exact one-second camera offset, and xmeml4 clipitems. This fixture does not establish general matching accuracy, all-stream preservation, scalability or Premiere compatibility. The revised smoke awaits execution. Tests that require FFmpeg should use the `ffmpeg` marker and skip clearly when required binaries are absent.

On 2026-12-20, after the support-threshold change, the complete local suite passed 292 tests plus 28 subtests, with one upstream deprecation warning involving Starlette/AnyIO and one deselected `ffmpeg` test. The earlier count of 181 tests plus 28 subtests was recorded before the support-threshold change. Browser QA previously passed for the 13-source rational-FPS partial-result workflow. Local `pip check`, exact dependency-closure validation, distribution build and package-asset checks passed in earlier validation. The Windows dev installer succeeded against an existing local venv without system dependency provisioning; macOS/Linux installers have only been syntax-checked. These results do not establish a successful CI matrix run. See the [validation report](validation-report.md), [installation scope](installation.md), and [Premiere checklist](premiere-validation.md).

## Measured matching benchmark

`tests.performance.benchmark` supports `--workers`, `--cache-dir` and `--repeat`. The current measurement was recorded on 2026-12-20 (Linux 7.0.0-48, Python 3.14.4, 16 logical CPUs, NumPy 2.5.3, SciPy 1.18.1):

| Configuration | Elapsed | Peak RSS | Fingerprinting | Verification | Cache hits |
| --- | --- | --- | --- | --- | --- |
| 1 worker, cache off | 10.107 s | 152.68 MiB | 6.592 s | 3.415 s | 0 / 100 |
| 8 workers, cache off | 4.268 s | 1237.74 MiB | 2.451 s | 1.715 s | 0 / 100 |
| 8 workers, cold cache | 4.437 s | 1238.84 MiB | 2.534 s | 1.807 s | 0 / 100 |
| 8 workers, warm cache | 2.153 s | 1238.84 MiB | 0.382 s | 1.713 s | 100 / 0 |

All rows used 100 eight-second deterministic mono sources in five overlapping clips per group, produced 20 groups and zero unmatched sources, emitted 158,937 fingerprints and accepted 140 matches. The warm-cache row is the second matching run on the same generated files and cache; its cache-hit count is 100. The local JSON reports were saved outside version control. Peak RSS covers the parent and worker process tree; the main cost is eight Python/NumPy worker processes (the cache hits do not remove the matching workers). The 8-worker case therefore trades about 1.2 GiB of RSS for lower wall time.

The previous Windows measurement (7.156 seconds, 140.18 MiB, serial implementation) remains historical evidence for the pre-parallel code. These measurements exclude media extraction, XML export and Premiere import. The 100-file set is a short-file microbenchmark: process start-up, candidate-query granularity and cache I/O limit its speedup and do not predict long-recording behavior. Do not treat the generated group construction as real-world accuracy evidence.

An additional ad hoc check, recorded before the support-threshold change, used a preserved local synthetic set of 20 sources, five to thirty minutes each (281 minutes total, six groups and two independent sources) from earlier work. With eight workers and the cache disabled, matching took 276.406 seconds (47.110 seconds fingerprinting, 229.286 seconds verification) and produced 18 accepted matches, 432 match records, six groups and two unmatched sources. The recorded serial baseline on the same environment was 1047.678 seconds with the same accepted-match/record/group/unmatched counts; after mapping media IDs to source paths, all 432 candidate records, accepted flags, reasons and offsets matched that baseline; group membership and the unmatched list also matched. Those equality claims describe the pre-change behavior; the post-change control runs below replace them for the current code. The current branch does not contain that fixture generator, so this is supporting local evidence rather than a reproducible package benchmark.

## Support-threshold control runs (2026-12-20)

A one-off control comparison measured the `min_support` skip before and after the change on the preserved 20-source synthetic set described above (`results/t11/e2/manifest.json`, 20 WAV files). It is not a CI gate, and no percentage speedup is claimed. The runs took place on 2026-12-20 between 22:42 and 23:22 (Europe/Minsk, UTC+03:00).

Environment: Linux 7.0.0-48-generic x86_64, AMD Ryzen 7 6800HS Creator Edition, 16 logical CPUs, Python 3.14.4, NumPy 2.5.3, SciPy 1.18.1, Node.js v24.15.0. Code revision: working tree on `ba26168` with the uncommitted t01-t07 changes (no commit was created for this measurement). The "before" side is the preserved artifact `results/e2_parallel_filetmp/sync_map.json` and its `command.log`, recorded earlier on 2026-12-20 (20:05:47-20:10:09) in the same local environment; the original revision was not re-run. That artifact predates `min_support`, so it has no `config.min_support` and no `statistics.skipped_low_support_candidates`. The input WAV files, manifest and reference artifact were checked before the runs and were not modified.

Command per threshold (example for `min_support=8`; the other thresholds change only `--min-support` and the output file name):

```bash
.venv/bin/python -m acoustic_sync match \
  --manifest results/t11/e2/manifest.json \
  --sync_map results/skip_weak_after_8.json \
  --workers 8 --no-fingerprint-cache --fps 25 --min-support 8 \
  --min-overlap 1.0 --confidence-threshold 70 --sample-rate 22050
```

`match` exited with status 2 for every run because unmatched clips exist; this is its normal status for a sync map with `unmatched_clips`. Outputs and logs were written to untracked files `results/skip_weak_after_<threshold>.json/.log`; the comparison script and report are `results/t08_compare.py` and `results/t08_compare_report.json`. The comparison validated every output with `validate(sync_map, "sync_map")`.

### Before and after at `min_support=8`

| Metric | Before (preserved reference) | After (`min_support=8`) |
| --- | --- | --- |
| `statistics.skipped_low_support_candidates` | not present (pre-change artifact) | 407 |
| Verified candidates (records without `verification_skipped`) | 432 | 25 |
| Skipped candidates (`verification_skipped=true`) | 0 | 407 |
| `matches` records | 432 | 432 |
| Sum of `len(anchor_positions)` over verified candidates | 2321 (over all 432) | 326 |
| Sum of `evidence.verification_windows` over verified candidates | 449 (over all 432) | 277 |
| Accepted matches | 18 | 18 |
| Groups | 6 | 6 |
| Unmatched clips | 2 | 2 |
| `matching_seconds` | 276.406 | 278.217 |
| `fingerprinting_seconds` | 47.110 | 48.860 |
| `verification_seconds` | 229.286 | 229.350 |
| `fingerprints` | 3,345,157 | 3,345,157 |
| `config.min_support` | not present (pre-change artifact) | 8 |

At `min_support=8` the 25 verified records (the 18 accepted and the 7 `weak_local_verification` records with `support=8`) are identical to the reference, including offsets, reasons, evidence and `score_components` where present; `groups`, `aligned_clips`, `master_tracks`, embedded `media` and `warnings` are identical. The 403 skipped records that previously had `weak_local_verification` keep the reference offsets; the 4 skipped records that previously had `clock_drift_or_inconsistent_offset` now carry the voted candidate offset (a multiple of 512) in both the top-level record and `evidence`:

| Pair | Reference offset (samples / seconds) | New voted offset (samples / seconds) |
| --- | --- | --- |
| `media-8` -> `media-0` | 6794061 / 308.120680 | 6792704 / 308.059138 |
| `media-9` -> `media-4` | -1186700 / -53.818594 | -1187328 / -53.847075 |
| `media-15` -> `media-3` | 2003490 / 90.861224 | 2002944 / 90.836463 |
| `media-18` -> `media-4` | 1231934 / 55.870023 | 1230336 / 55.797551 |

All 407 skipped records have `accepted=false`, `confidence=0.0`, `reason="insufficient_evidence"`, `evidence.verified=false`, `evidence.reason="insufficient_evidence"` and `evidence.verification_skipped=true`; their `evidence` keeps the candidate fields (`a_stream`, `b_stream`, `offset_samples`, `support`, `span_seconds`, `anchor_first`, `anchor_last`, `anchor_positions`, `alternative_support`) and has no verification fields and no `score_components`. The comparison verified this shape for every skipped record at every threshold (including all 432 skipped records at `min_support=100000`). `unmatched_clips` keep their composition, order, `media_id`, `file_path` and `confidence`; only `reason` changes for `media-18` and `media-19` to `insufficient_evidence` at 8. At this threshold every related match of those two media has `confidence=0.0`, and `align()` takes the first related match, which is the skipped `support=6` record; `media-18` still has the verified `media-18 -> media-7` (`support=8`, `confidence=0.0`) record, so the reason is decided by the first related record rather than by "all related candidates skipped".

### Runs at changed thresholds

All thresholds used the same command with `--min-support <threshold>` and the same inputs, workers, cache setting, FPS, overlap, confidence threshold and sample rate. "Verified" is the number of records without `verification_skipped`; position and window sums are over verified records.

| `min_support` | Skipped | Verified | Accepted | Groups | Unmatched | `len(anchor_positions)` sum (verified) | `verification_windows` sum (verified) | `matching_seconds` | `fingerprinting_seconds` | `verification_seconds` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | 0 | 432 | 18 | 6 | 2 | 2321 | 449 | 277.924 | 45.682 | 232.238 |
| 5 | 169 | 263 | 18 | 6 | 2 | 1645 | 388 | 274.029 | 45.604 | 228.420 |
| 6 | 303 | 129 | 18 | 6 | 2 | 975 | 324 | 271.703 | 46.032 | 225.667 |
| 7 | 382 | 50 | 18 | 6 | 2 | 501 | 294 | 272.760 | 45.652 | 227.104 |
| 8 | 407 | 25 | 18 | 6 | 2 | 326 | 277 | 278.217 | 48.860 | 229.350 |
| 9 | 414 | 18 | 18 | 6 | 2 | 270 | 270 | 270.384 | 45.853 | 224.527 |
| 100000 | 432 | 0 | 0 | 0 | 20 | 0 | 0 | 241.881 | 40.594 | 201.283 |

At every threshold `config.min_support` equals the requested value, `statistics.skipped_low_support_candidates` equals the number of skipped records (0/169/303/382/407/414/432), and every output passes `validate(sync_map, "sync_map")`. At 4 all 432 candidates are checked: `matches`, `groups`, `aligned_clips`, `master_tracks`, `unmatched_clips`, `media` and `warnings` are identical to the pre-change reference; `statistics` equals the reference except for the new `skipped_low_support_candidates=0` and the timings, and `config` differs only by the additive `min_support=4`. At 5-8 the 18 accepted records and the 7 `support=8` records are identical to the reference; `groups`, `aligned_clips`, `master_tracks` and the unmatched list (apart from the allowed `reason`) also match. At 9 the 7 records with `support=8` become skipped and the 18 accepted records match the reference. At 100000 all 432 candidates are skipped without calling `refine()`, accepted/groups/unmatched are 0/0/20, and all 20 unmatched media use the reason produced by `align()` (the first related match at equal zero confidence is a skipped record, hence `insufficient_evidence`).

The unmatched reasons follow the same `align()` rule at every threshold: `media-18` and `media-19` have `weak_local_verification` at 4, 5 and 6 because their first related candidate (`support=6`) is verified there, and `insufficient_evidence` at 7, 8 and 9 where that candidate is skipped. At 100000 all 20 media are unmatched with `insufficient_evidence`.

### Metric definitions and timing caveats

`len(anchor_positions)` counts the planned anchor positions stored in a candidate record (all skipped records keep their candidate fields, so the sum over all 432 remains 2321 at every threshold); `evidence.verification_windows` counts windows actually evaluated by local verification and exists only on checked records. The two sums are different things: 326 planned positions and 277 evaluated windows at 8 (versus 2321 and 449 before) do not measure the same work, and the number of windows is not a linear measure of verification time because each window involves FFT correlations and scored peaks. `verification_seconds` covers the whole verification phase after fingerprinting, including SQLite candidate lookup, per-candidate overhead and the remaining local refinement; it does not measure only the skipped/verified local windows. On this set the candidate search dominates, so skipping 407 candidates changed `verification_seconds` from 229.286 to 229.350 s (within run-to-run variation; the 4-9 range is 224.527-232.238 s), and full skipping at 100000 still took 201.283 s in that phase. The timings are single local observations, not a performance guarantee or a gate; no percentage speedup is promised. These runs exclude extraction and XML export, and the synthetic set is not a package benchmark or real-media accuracy evidence.


## Package checks

`python scripts/check-package.py` verifies installed schemas and web assets; run from outside the checkout after installing a built wheel to avoid source-tree masking. Build both distribution formats so the wheel rebuilt from the sdist exercises resource inclusion. `MANIFEST.in` includes docs, installer/launcher and verification scripts, requirements, tests and fixture generators, JSON schemas and static web assets in the source distribution. The wheel contains only `acoustic_sync` and distribution metadata; tests and fixture generators are intentionally excluded.

`python scripts/check-distributions.py` checks this separation and required source-release files; CI runs it after building. Generated private media, extracted references, SQLite databases, bytecode and local runtime downloads do not belong in release artifacts.

## Design boundaries

Maintain JSON-only stage boundaries, deterministic sample offsets, finite JSON numbers, strong-edge graph consistency and readable-media retention. Keep web imports optional. Add meaningful tests for timing math, multistream origins, cycle rejection, cancellation/cleanup containment, malformed contracts and export channel/link structure. Future work such as calibrated scoring or drift correction needs explicit acceptance criteria before being described as implemented.
