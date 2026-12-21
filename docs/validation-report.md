# Local validation report

Recorded 2026-09-10; updated 2026-12-20 with parallel matching and the fingerprint cache, and 2026-12-21 with quality-ranked verification, local-only acceptance and the timeline-name option. This summarizes the completed local test and browser QA results, plus saved sample and benchmark artifacts.

| Check | Result |
| --- | --- |
| Full automated suite | 181 passed, plus 28 passing subtests (2026-12-20) |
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

On 2026-12-20 the current local suite passed 181 tests plus 28 subtests, with one upstream deprecation warning, on Linux 7.0.0-48 with Python 3.14.4, 16 logical CPUs, NumPy 2.5.3 and SciPy 1.18.1. The 100-source matching benchmark retained all 20 groups and 140 accepted matches across 1- and 8-worker runs; workers=8 reduced elapsed matching from 10.107 s to 4.268 s, and a second run with a warm fingerprint cache took 2.153 s. Fingerprint cache hits were 0/100 (cold), 100/0 (warm); corrupt-entry recomputation was exercised by tests. An additional ad hoc run on a preserved 20-source, 281-minute synthetic set took 276.406 s with eight workers and kept the earlier baseline records (18 accepted matches, 432 candidate records, six groups, two unmatched; offsets, accepted flags, reasons, group membership and the unmatched list matched after mapping media IDs to source paths), versus the recorded 1047.678 s serial baseline. Real-media performance remains unmeasured.

## Quality-ranked windows, local-only acceptance and timeline name (2026-12-21)

On 2026-12-21 the local suite passed 265 tests plus 34 subtests with one warning. This includes new tests for the per-reference activity profile and quality-ranked window selection, trimmed-spread outlier handling, local-only acceptance, correct match-log target names, and the web/API/CLI/export timeline-name option. No new dependencies were added. The saved sample browser QA and 13-source artifacts described above predate these changes and were not re-recorded; the new Timeline name field is covered by HTML/API/CLI tests rather than a new browser end-to-end run.

A private local 13-source corpus regression check using preserved reference WAVs (not part of CI) confirmed that the previously accepted short pair `261211-184245.WAV` with `DJI_20261211184331_0004_D.MP4`, the pairs `261211-184350.WAV` with `DJI_20261211184502_0007_D.MP4` and `DJI_20261211184910_0008_D.MP4`, and the match of `261211-184350.WAV` with `DJI_20261211190327_0009_D.MP4` were accepted, while the previously false `0007`–`0008` candidates remained rejected. See [matching](matching.md) for the current window-selection rules. This is local diagnostic evidence, not a measured success rate or Premiere validation.

## Scope limits

These results validate local execution, not deployment or the six-platform/Python CI matrix. Clean-machine setup and winget/Homebrew/apt provisioning remain unverified. Actual Adobe Premiere import and manual channel/timing validation have not been performed. The supplied XML is a structural reference only; its offsets differ from the acoustic results and are not timing ground truth.
