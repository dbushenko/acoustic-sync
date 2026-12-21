# Usage

Use the venv's `acoustic-sync` executable, or activate the venv first. Commands below omit the platform-specific executable path. `acoustic-sync --help` and each subcommand's `--help` describe the implemented parser.

## End-to-end

```powershell
acoustic-sync run --input_dir 'E:\Work\multicam-src' --output_xml '.\output\synced.xml' --fps 25 --confidence-threshold 70 --workers 8
# Omitting run selects the same default workflow:
acoustic-sync --input_dir 'E:\Work\multicam-src' --output_xml '.\output\synced.xml' --fps 25 --keep-temp
```

Use an output directory outside the source tree where possible. Source media stays in place and the XML references it; moving it later requires relinking in Premiere. The input is the media folder, not the sample XML. `multicam.xml` is a comparison artifact, not a source of acoustic offsets.

Manifest and sync-map outputs require `.json`; timeline outputs require `.xml` (case-insensitive). Destinations are checked using resolved paths and existing-file identity, so a symlink or hard-link alias cannot bypass protected-input comparisons. Extraction also rejects a manifest inside its temporary reference directory. Choose distinct output paths rather than reusing the input manifest, source media or reference WAVs.

## Staged workflow

```bash
acoustic-sync extract --input_dir /path/to/media --manifest output/media_manifest.json
acoustic-sync match --manifest output/media_manifest.json --sync_map output/sync_map.json
acoustic-sync export --sync_map output/sync_map.json --output_xml output/synced.xml --fps 25
```

Standalone extraction retains the WAV directory named by `media_manifest.temp_dir`, even without `--keep-temp`, so later matching can read it. Export uses embedded source metadata and does not require temporary WAVs. Matching uses the manifest's sample rate; changing `match --sample-rate` does not reinterpret existing samples. Re-extract to change the reference rate.

For end-to-end `run`, owned reference cleanup runs in `finally` on success, failure or cancellation unless `--keep-temp` is set; cleanup failures are recorded in `run_report.json`. Standalone extraction also cleans its owned directory on an exception or cancellation unless `--keep-temp` is set. A completed manifest with individual failed media retains its usable references for matching. The matcher's separate SQLite index is removed after processing even with `--keep-temp`. Cleanup refuses invalid ownership or linked filesystem paths. Do not manually delete another active job's directory.

Extraction checks late cancellation after workers finish and before producing the manifest. If cleanup itself fails during error handling, it logs that failure and preserves the original extraction exception/cancellation for the caller.

## Options

| Option | Purpose |
| --- | --- |
| `--input_dir` | Input media directory for `run` / `extract`. |
| `--output_xml` | Destination timeline for `run` / `export`. |
| `--manifest` | Manifest output for `extract`, input for `match`. |
| `--sync_map` | Sync-map output for `match`, input for `export`. |
| `--fps` | Sequence rate, default `25`; rational values such as `30000/1001` retain NTSC timing. |
| `--confidence-threshold` | Acceptance score, default `70` on 0-100; evidence gates still apply. |
| `--min-support` | Candidate support threshold, integer 4-100000, default `8`; candidates below it skip local verification and cannot be accepted. Applies to `run`, `extract` and `match`; `extract` only records it in the manifest `config`. |
| `--workers` | Bounded worker processes for extraction and matching, 1-64; config defaults to min(8, CPU count). |
| `--keep-temp` | Retain end-to-end run references; standalone extraction already retains them. Does not retain the matcher's disposable index; the separate fingerprint cache persists regardless. |
| `--sample-rate` | Matching reference rate: 22050 default, or 11025. |
| `--fingerprint-cache-dir` | Persistent fingerprint cache directory for `run` / `match`; default `<working directory>/.acoustic-sync-cache/fingerprints`. |
| `--no-fingerprint-cache` | Do not read or write fingerprint cache entries for `run` / `match`. |
| `--timeout` | Positive processing timeout in seconds; config default 3600. |
| `--min-overlap` | Positive minimum verification overlap in seconds; config default 1.0. |
| `--width`, `--height` | Export sequence dimensions; do not change source media. |
| `--cancel-file` | Cooperative cancellation signal path; creating the file requests cancellation. Use a fresh absent path per run and see final command help for scope. |
| `--verbose` | More diagnostic logging. |
| `--port` | Port for `serve`; CLI and launcher default is 8765. |

Only supply options supported by the relevant subcommand. Width/height and FPS describe the export sequence; they do not resample audio or correct drift.

Common processing options apply to `run`, `extract`, and `match`; fingerprint-cache options apply to `run` and `match`. `export` accepts only its sync map, output, FPS and dimension options. `match --fps` supplies the frame-based drift tolerance. `serve --state-dir` optionally selects a web job-state directory. The internal `--cancel-file` option is accepted by processing commands but hidden from help.

`--min-support` accepts a whole number from 4 to 100000, default 8. A non-integer value such as `8.5` or `abc` is rejected by the argument parser with exit code 2. An integer outside the range such as `3` or `100001` is rejected by `Config` validation before processing starts, with a clear error and exit code 1; no files or artifacts are created or modified. Values are never silently clamped. The same strict integer validation applies to `Config(min_support=...)`, the web request field and the form field. `extract` accepts and writes the value into the manifest `config` without changing extraction; `run` and `match` use it for both the skip decision and the `confidence()` support gate. Matching does not read `min_support` from an existing sync map or manifest: a staged re-run can change the threshold with `match --min-support N` against the same manifest without repeating `extract` (when reference WAVs are available).

`Config` stores sample rate, confidence threshold, workers, timeout, FPS, keep-temp, minimum overlap, `min_support`, fingerprint-cache enablement, directory and byte limit. Width/height, cancellation-file path and verbosity are separate CLI controls. Worker count bounds extraction concurrency and matching worker processes: fingerprinting and per-stream candidate/refinement tasks run in a process pool, while graph alignment remains in the parent. Results stay ordered by reference stream. Each worker loads its own NumPy/SciPy process; the 100-file benchmark peaked at about 1.24 GiB for the parent plus eight workers, so lower `--workers` on memory-constrained machines. The configured timeout is used for FFmpeg subprocesses, with probing capped at 120 seconds; it is not currently a wall-clock limit on the entire matching stage.

Exit codes: 0 for success, 1 for runtime failure, 2 for partial results/unmatched clips (also argparse usage errors), and 130 for cancellation. Review artifacts and logs when code 2 is returned; do not assume that no output was written. The web job runner maps pipeline exit 2 to `partial` and exit 130 to `cancelled`. Partial exports remain available for review.

## Doctor and web

```bash
acoustic-sync doctor
acoustic-sync serve --port 8765
```

Install the web profile first. The server uses localhost; paths entered in the web UI refer to the server's filesystem. Keep the server process running during jobs. The launchers `scripts/run-web.ps1 -Port 8765` and `bash scripts/run-web.sh 8765` use the checkout's venv without activation.

Both launchers default to port 8765 when the port is omitted. To isolate job state in a project-local directory:

```powershell
.\scripts\run-web.ps1 -StateDir '.\output\web-state'
```

```bash
bash scripts/run-web.sh --state-dir ./output/web-state
```

Paths with spaces must be quoted. These options forward directly to `serve --state-dir`; relative state paths resolve from the project root in both launchers. Launchers open the default browser after startup; use `-NoBrowser` (PowerShell) or `--no-browser` (Bash) to disable this.

Click **Browse** beside the source folder to navigate Home, drives, and folders, then click **Use folder**. For the output, browse to an existing destination folder, enter an XML filename (or select an existing XML), and confirm the selection. Selecting a destination does not write anything until you start the job. Paths can still be pasted directly. Choosing a source folder (or committing a typed source path) fills the output with `<source>/timeline.xml`; you can then change the output manually. The picker lists local folders without uploading your media.

Select a common frame rate from the dropdown, or choose **Custom** to type an exact rate or fraction such as `30000/1001`. NTSC presets use exact rational rates internally. All form settings (source and output paths, preset or Custom FPS, confidence threshold, workers and **Min support**) are saved as you edit and restored from browser local storage across sessions on the same browser profile and server address/port. A manually chosen output is restored unchanged. Clearing browser storage resets these preferences (including Min support to its default 8); blocked or failing storage access does not prevent using the form. Old saved settings without the field leave the HTML default 8, and an invalid saved value is restored as-is and blocked by client validation on submit. The UI displays confidence on the 0-100 scale. Its match metric counts accepted matches.

**Min support** is a whole number from 4 to 100000, default 8. Support is the number of agreeing anchor positions (audio landmarks) behind a candidate offset. Candidates with fewer supporting positions than this threshold skip local verification and cannot be accepted; raising it is stricter but may skip quiet, noisy or short recordings, while lowering it checks more candidates with a risk of false matches and longer runs. The field has a visible English hint linked with `aria-describedby`, as does Confidence. The form uses `novalidate`: before submitting, the settings module validates required fields and numeric ranges (whole numbers within the input `min`/`max` attributes); on failure it shows a message naming the field and range in `#form-error` (`role="alert"`) and sends no job request. Invalid values are also rejected by the server with HTTP 422 and no job is created. The same defaults and bounds are defined once in `Config` and the HTML attributes; the browser code does not duplicate them. The settings module's validation, persistence and numeric conversion are covered by the mandatory Node test `tests/js/settings.test.js` (run directly and through the pytest wrapper `tests/unit/test_web_settings_js.py`); the wiring from the module to `#form-error` and blocked submission is in `app.js` and is covered by static/server tests. Manual browser checks do not replace those tests. Running the JS tests requires Node.js 18+; see [installation](installation.md) and [development](development.md).

Alignment rows show each file, reference, signed offset, group and confidence; a separate orphan table shows recordings needing review. A partial job displays completed export progress with a review notice rather than a runtime-failure message.

## Fingerprint cache

Matching caches per-reference fingerprint rows on disk. A cache entry is keyed by the resolved source path, file size and modification time, audio stream index, reference sample rate and effective landmark settings. `min_support` is not in the key: changing the threshold does not invalidate the cache or require recomputing fingerprints. On a repeated run with unchanged sources, fingerprinting is skipped and only the SQLite index build, candidate search, local verification of candidates with `support >= min_support`, and graph alignment remain. Cache hits do not bypass the support skip or any acceptance gate.

By default the cache is enabled at `<working directory>/.acoustic-sync-cache/fingerprints` and is limited to 20 GiB with least-recently-used eviction. `run` and `match` accept `--fingerprint-cache-dir <directory>` to move it and `--no-fingerprint-cache` to disable it. The cache is independent of `tmp_audio` and survives reference cleanup; `--keep-temp` is not needed for it. To remove cached rows without touching media:

```bash
acoustic-sync clear-cache
acoustic-sync clear-cache --fingerprint-cache-dir /path/to/cache
```

Only files whose names are a 64-hex SHA-256 and `.npz` extension are removed. Corrupt entries are discarded and recomputed automatically. The sync-map `statistics` object reports `fingerprints`, `reference_streams`, `matching_seconds`, `fingerprinting_seconds`, `verification_seconds`, `fingerprint_cache_hits`, `fingerprint_cache_misses`, `accepted_matches` and `skipped_low_support_candidates` (the number of candidates skipped because recounted support was below `min_support`; always present, including 0). Setting `fingerprint_cache_enabled` or `fingerprint_cache_limit_bytes` directly on `Config` remains available for automation; these fields are not exposed in the web form.

## Review results

Each source folder has its own fixed bank of video and audio tracks. Audio from video sources comes first, followed by standalone audio recordings; within each category, banks are ordered by relative folder path. Mixed folders receive separate camera-audio and standalone-audio banks. Clips from different folders never share a track, even when they do not overlap. Unmatched clips use the same folder bank as synchronized clips. Extra adjacent tracks are used for overlaps and simultaneous audio channels within the folder. Nested folders remain distinct; files at the input root use the root bank. The report includes `track_folders`; `orphan_video_tracks` and `orphan_audio_tracks` count tracks containing unmatched clips, not additional dedicated tracks.

Groups and unmatched recordings are interleaved by approximate recording date. A group uses its earliest known member timestamp and stays intact. Metadata full timestamps take priority, then full dates/times parsed from filenames, then date-only hints (midnight). Undated sections go last, ordered deterministically by relative path. Equal dates put synchronized groups first. Acoustic offsets remain unchanged, and sections still have two-second editorial gaps rather than real calendar gaps.

Supported filename examples: `DJI_20260910071433_0014_D.MP4`, `260910-071351.WAV` (2000–2099), `2026-09-10_07-14-33.mov`, and `20260910.mov`. Numeric clip counters such as `MVI_2030` are not dates. Metadata includes container/main-video/audio creation tags, QuickTime creation dates and BWF origination date/time. Invalid dates are ignored. Timezone-aware dates are compared in UTC; dates without a timezone are treated as UTC for deterministic approximate ordering, which cannot correct mis-set camera clocks. Modification time on disk is not used.

Export report markers contain `recording_time` with value, source, precision, timezone assumption and media ID; XML markers include the date hint. Re-export an existing sync map to use filename hints without re-analysis. Re-extraction is needed to collect newly supported metadata tags that an older manifest did not retain.

The XML contains one top-level sequence and a **Source media** bin, without a Premiere project file. Nested bins mirror folders relative to the selected input directory, for both video and audio. Files directly in that directory appear directly in Source media. Original clip names and disk paths stay intact; each timeline item references its corresponding master clip. This organizes newly imported media; it does not merge it with existing Premiere project items. Re-export an existing sync map to obtain this layout without repeating acoustic matching. Check the bin structure after import in your Premiere version.

`matches` contains one diagnostic record per candidate, including candidates skipped by the support threshold. Skipped records have `accepted: false`, `confidence: 0.0`, `reason: "insufficient_evidence"`, `verification_skipped: true` in `evidence`, and the voted candidate offset; they carry candidate fields but no local verification fields or `score_components`. Their presence keeps skipped modes in `alternative_support` calculations for stronger candidates of the same pair. Checked-but-rejected candidates keep their verification evidence as before. `unmatched_clips[].reason` comes from the first related match when several have equal confidence (see [matching](matching.md)); at the default threshold on the control set this changes the reason for `media-18` and `media-19` to `insufficient_evidence` without changing the unmatched list's composition, order or confidence.

`sync_map.config`, `run_report.config` and manifest `config` now include `min_support`. Artifacts created before this change, including manifests without a `config` block, old sync maps without `config.min_support`, `verification_skipped` or `statistics.skipped_low_support_candidates`, old run reports and old web job `status.json` records without `min_support`, remain valid and readable and are not rewritten. Matching uses the current `Config`/CLI/request value (default 8 for old web jobs and requests without the field). The JSON schema version stays `1.0` and schemas are unchanged.

Inspect warnings, match evidence and group membership before editing. A high score does not establish timing between disconnected groups. `RELATIVE_TIMING_UNKNOWN` means the two-second gap is editorial packing only. `NOT_SYNCED` means the original clip is retained without a trusted alignment. Flagged drift requires a manual review; no speed change is applied automatically. Follow [Premiere validation](premiere-validation.md) before relying on a generated sequence.
