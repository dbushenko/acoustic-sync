# Requirements and acceptance criteria

This document defines the target behavior. Source inspection and automated or manual execution are separate evidence; see [architecture](architecture.md) for status.

## Functional requirements

1. Recursively discover supported media without modifying originals. Probe durations, video rate and geometry, every audio stream/channel, and stream timestamps. Keep diagnostic records for unreadable input.
2. Produce 22050 Hz mono PCM16 references for every audio stream by default. Optional 11025 Hz matching must use consistent sample units across the manifest and sync map. Keep each reference's origin relative to primary video, or first audio when video is absent.
3. Find spectrogram peak-pair hash collisions through a SQLite inverted index, aggregate candidate offsets, and verify a bounded shortlist with local FFT correlation. Do not run full all-pairs correlation. After the support recount, candidates with `support < min_support` (default 8, integer 4-100000) skip local verification and cannot be accepted; the same threshold gates `confidence()`. Skipping must not change `candidates()`, the set of modes, candidate fields, `alternative_support` or record order, and skipped candidates stay in `matches` as diagnostics without verification fields.
4. Require heuristic confidence >=70 by default plus independent evidence gates. Reject misleading silence, repetitive or ambiguous evidence, inadequate overlap, insufficient support and inconsistent graph constraints. Keep rejected/unmatched clips visible, including a `skipped_low_support_candidates` statistic and the actual `unmatched_clips.reason` produced by the existing `align()` rule.
5. Build groups from strong edges with cycle consistency. Normalize each group's offsets to nonnegative samples; do not infer timing between disconnected groups. Flag drift and retain original timing without automatic correction.
6. Preserve all readable media, including silent video and media whose reference extraction failed. Export every original audio stream/channel enabled. Unreadable media can only be reported as errors, not fabricated into playable clips.
7. Export FCP7 xmeml version 4. Use rational frame rates, source rate for source in/out, sequence rate for timeline placement, and correct audio/video linking. Pack disconnected groups with two seconds between sections and mark `RELATIVE_TIMING_UNKNOWN`; append orphans under `NOT_SYNCED`.
8. Provide CLI `run` (also the default command), `extract`, `match`, `export`, `serve`, and `doctor`, plus the local optional web UI. Exchange JSON artifacts between extraction, matching and export.

## Operational requirements

- Python >=3.12; CI covers 3.12/3.13 on Windows, Linux and macOS. Node.js 18+ is a development prerequisite for the JavaScript settings tests (the installers do not install it); see [installation](installation.md) and [development](development.md).
- `Config.min_support` is a strict integer 4-100000, default 8, validated in `Config`, the CLI (`--min-support` for `run`/`extract`/`match`), the web request (HTTP 422 on invalid values) and the form (client validation with `novalidate` and `#form-error`). New manifests, sync maps and run reports record `config.min_support`; old artifacts and job records without it remain readable and use the current value (default 8). The threshold is not part of the fingerprint cache key.
- Core dependencies: NumPy, SciPy, jsonschema. Optional web: FastAPI, Uvicorn. Development: pytest, httpx, psutil.
- Bounded workers and subprocess timeouts; cancellation must terminate active processing without altering source media. Worker processes may fingerprint references and search/verify individual streams in parallel; output ordering and accepted edges must remain deterministic.
- Persist per-reference fingerprints in an optional, size-bounded cache keyed by source identity, stream, rate and landmark settings. Cache misses or corruption must transparently recompute; the cache must never bypass verification or confidence gates.
- Unique temporary directory per run, owner-aware cleanup restricted to that run, and `--keep-temp` for investigation. Standalone extraction must preserve WAVs for the next stage.
- Atomic JSON/XML writes where supported. Validate schema version and cross-artifact IDs before consuming data.
- Package JSON schemas and web static assets in source distributions and wheels. Keep runtime-only imports independent of FastAPI.

## Acceptance evidence

Earlier local validation (recorded 2026-12-20, before the support-threshold change) reported 181 tests plus 28 subtests and browser QA confirming rational FPS, partial status, nine alignment rows, four orphans and five visible downloads; its 13-file pipeline run aligned nine media in two groups, retained four orphans, and passed structural XML validation, and the Windows installer succeeded against an existing venv without system provisioning. Those numbers are historical, not current claims: current test and control-set results, including the support-threshold runs, are recorded in the [validation report](validation-report.md) and [development](development.md).

The six CI matrix results, clean-machine/system provisioning checks and actual Premiere import still require evidence. The supplied XML is a structural fixture only; its offsets differ from acoustic results. A valid XML tree, synthetic benchmark or passing smoke test does not demonstrate Premiere compatibility or calibrated matching accuracy.
