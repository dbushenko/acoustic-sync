# Local validation report

Recorded 2026-09-10; updated 2026-12-20 with parallel matching, the fingerprint cache and the support-threshold control runs. This summarizes the completed local test and browser QA results, plus saved sample and benchmark artifacts.

| Check | Result |
| --- | --- |
| Full automated suite | 292 passed plus 28 passing subtests, one deselected `ffmpeg` test (2026-12-20, after the support-threshold change; the earlier 181 passed plus 28 subtests was before the change) |
| Warnings | One upstream deprecation warning involving Starlette/AnyIO (2026-12-20) |
| Dependency/package checks | `pip check`, exact dependency closure, distribution build and package-asset checks passed |
| Release contents | Sdist includes docs, scripts, requirements, tests and assets; wheel includes application package and metadata only |
| Windows installer | Dev profile succeeded using the project-local Python and existing venv; no system provisioning requested |
| macOS/Linux installers | Syntax checked only; not executed |
| Documentation | ASCII-compatible UTF-8, local links and launcher/CLI port consistency checked |

## Browser QA

The local UI at [127.0.0.1:8765](http://127.0.0.1:8765) was active at validation. A browser-submitted job processed all 13 sample sources with rational FPS `30000/1001` and finished with the correct `PARTIAL` status. The page showed eight accepted match edges, two groups and four recordings needing review. Tables displayed nine aligned clips and four orphans; five download links were visible. Screenshot inspection confirmed readable UI text. Link visibility does not establish that every download was opened or imported.

## Sample and benchmark

The saved full-pipeline sample report records all 13 media preserved, nine aligned in two groups, four orphans, approximately 4.39 seconds elapsed, three video tracks and eight audio tracks. Structural XML validation passed. All original audio channels are exported enabled. See [sample details](premiere-validation.md) for orphan names and reasons.

The historical serial matching-only benchmark used 100 eight-second deterministic mono sources and produced 20 groups with zero unmatched sources in 7.156 seconds, at 140.18 MiB peak RSS. The current implementation measured 10.107 seconds with one worker and 4.268 seconds with eight workers on the same shape of fixture (Linux, 16 logical CPUs, Python 3.14.4); a warm fingerprint cache reduced a repeated eight-worker run to 2.153 seconds. Peak parent-plus-worker RSS rose from 153 MiB to about 1.24 GiB with eight workers. These measurements exclude extraction and XML export; see [benchmark scope](development.md).

## Parallel matching and fingerprint cache (2026-12-20)

On 2026-12-20, before the support-threshold change, the local suite passed 181 tests plus 28 subtests, with one upstream deprecation warning, on Linux 7.0.0-48 with Python 3.14.4, 16 logical CPUs, NumPy 2.5.3 and SciPy 1.18.1. After the change the suite passed 292 tests plus 28 subtests (see above). The 100-source matching benchmark retained all 20 groups and 140 accepted matches across 1- and 8-worker runs; workers=8 reduced elapsed matching from 10.107 s to 4.268 s, and a second run with a warm fingerprint cache took 2.153 s. Fingerprint cache hits were 0/100 (cold), 100/0 (warm); corrupt-entry recomputation was exercised by tests. An additional ad hoc run, recorded before the support-threshold change, on a preserved 20-source, 281-minute synthetic set took 276.406 s with eight workers and kept the earlier baseline records (18 accepted matches, 432 candidate records, six groups, two unmatched; offsets, accepted flags, reasons, group membership and the unmatched list matched after mapping media IDs to source paths), versus the recorded 1047.678 s serial baseline. Those equality claims describe the pre-change behavior; the post-change control runs are recorded below. Real-media performance remains unmeasured.

## Support-threshold control runs (2026-12-20)

A one-off control comparison of the `min_support` skip was run on the preserved 20-source synthetic set (`results/t11/e2/manifest.json`) on 2026-12-20 between 22:42 and 23:22 (Europe/Minsk). Environment: Linux 7.0.0-48-generic, AMD Ryzen 7 6800HS Creator Edition, 16 logical CPUs, Python 3.14.4, NumPy 2.5.3, SciPy 1.18.1, Node.js v24.15.0; working tree on `ba26168` with the uncommitted t01-t07 changes. Each run used `--workers 8 --no-fingerprint-cache --fps 25 --min-overlap 1.0 --confidence-threshold 70 --sample-rate 22050` and a separate output file `results/skip_weak_after_<threshold>.json`; the input WAV files, manifest and reference artifact were not modified. `match` returned status 2 because unmatched clips exist. The full command, environment details and metric definitions are in [development](development.md#support-threshold-control-runs-2026-12-20).

The "before" side is the preserved artifact `results/e2_parallel_filetmp/sync_map.json` with its `command.log`, recorded earlier the same day (20:05:47-20:10:09) in the same local environment; the original revision was not re-run. That artifact predates `min_support` and has no `config.min_support` or `statistics.skipped_low_support_candidates`.

At `min_support=8` the run skipped 407 candidates (`statistics.skipped_low_support_candidates=407`, equal to the number of records with `verification_skipped=true`), verified 25, kept 432 `matches` records, and produced 18 accepted matches, 6 groups and 2 unmatched clips. The sum of `len(anchor_positions)` over verified candidates fell from 2321 (all 432 before) to 326, and the sum of `verification_windows` over verified candidates fell from 449 (all 432 before) to 277. Timings were `matching_seconds` 278.217, `fingerprinting_seconds` 48.860 and `verification_seconds` 229.350 (before: 276.406, 47.110 and 229.286). `verification_seconds` covers the whole verification phase including SQLite candidate lookup and per-candidate overhead, not only local windows; on this set the candidate search dominates, so the timings are single observations and no percentage speedup is claimed or gated.

All verified records are identical to the reference (including the 18 accepted and the 7 `weak_local_verification` records with `support=8`); `groups`, `aligned_clips`, `master_tracks`, `media` and `warnings` are identical. The 403 skipped records that previously had `weak_local_verification` keep the reference offsets; the 4 skipped records that previously had `clock_drift_or_inconsistent_offset` now carry the voted offset (a multiple of 512): `media-8 -> media-0` 6794061 -> 6792704 (308.059138 s), `media-9 -> media-4` -1186700 -> -1187328 (-53.847075 s), `media-15 -> media-3` 2003490 -> 2002944 (90.836463 s), `media-18 -> media-4` 1231934 -> 1230336 (55.797551 s). All skipped records have `accepted=false`, `confidence=0.0`, `reason="insufficient_evidence"`, `evidence.verification_skipped=true` and no verification fields or `score_components`; the same shape was confirmed for every skipped record at every threshold. `unmatched_clips` keep composition, order, `media_id`, `file_path` and `confidence`; `media-18` and `media-19` change `reason` to `insufficient_evidence` at 8 (at 4, 5 and 6 the first related `support=6` candidate is verified and the reason is `weak_local_verification`). `align()` was not changed.

Changed thresholds: 4 -> 0 skipped / 432 verified / 18 accepted / 6 groups / 2 unmatched; 5 -> 169 / 263 / 18 / 6 / 2; 6 -> 303 / 129 / 18 / 6 / 2; 7 -> 382 / 50 / 18 / 6 / 2; 8 -> 407 / 25 / 18 / 6 / 2; 9 -> 414 / 18 / 18 / 6 / 2; 100000 -> 432 / 0 / 0 / 0 / 20. `config.min_support` equaled the requested value and `statistics.skipped_low_support_candidates` equaled the skipped record count for every run. At 4 the result matches the reference fully apart from the additive `config.min_support=4`, `statistics.skipped_low_support_candidates=0` and timings. At 5-8 the 18 accepted and 7 `support=8` records are identical to the reference; at 9 the 7 `support=8` records become skipped and the 18 accepted records match the reference; at 100000 all 432 candidates are skipped, `refine()` is not called, and all 20 media are unmatched with the reason produced by `align()`. All seven output documents passed `validate(sync_map, "sync_map")`, and the comparison reported no failures.

Test counts in this environment after the change: `python -m pytest -m 'not ffmpeg' -q` passed 292 tests plus 28 subtests with one deselected `ffmpeg` test and one upstream Starlette/AnyIO deprecation warning. The pytest wrapper `tests/unit/test_web_settings_js.py` passed and the direct Node test `node --test tests/js/settings.test.js` passed 18 tests. See [development](development.md) for the JS test command, Node.js 18+ prerequisite and CI `setup-node` details.

Limits: the "before" data is a preserved artifact from the same local environment rather than a repeated run of the original revision; these are single local observations on a synthetic set that is not packaged, timings are run-to-run variable and exclude extraction/export, and they do not establish CI-matrix, real-media accuracy or Premiere results. No blocking discrepancy was found in the structural comparison.



## Scope limits

These results validate local execution, not deployment or the six-platform/Python CI matrix. Clean-machine setup and winget/Homebrew/apt provisioning remain unverified. Actual Adobe Premiere import and manual channel/timing validation have not been performed. The supplied XML is a structural reference only; its offsets differ from the acoustic results and are not timing ground truth.
