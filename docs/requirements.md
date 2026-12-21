# Requirements and acceptance criteria

This document defines the target behavior. Source inspection and automated or manual execution are separate evidence; see [architecture](architecture.md) for status.

## Functional requirements

1. Recursively discover supported media without modifying originals. Probe durations, video rate and geometry, every audio stream/channel, and stream timestamps. Keep diagnostic records for unreadable input.
2. Produce 22050 Hz mono PCM16 references for every audio stream by default. Optional 11025 Hz matching must use consistent sample units across the manifest and sync map. Keep each reference's origin relative to primary video, or first audio when video is absent.
3. Find spectrogram peak-pair hash collisions through a SQLite inverted index, aggregate candidate offsets, and verify a bounded shortlist with local FFT correlation. Do not run full all-pairs correlation.
4. Require heuristic confidence >=70 by default plus independent evidence gates. Reject misleading silence, repetitive or ambiguous evidence, inadequate overlap and inconsistent graph constraints. Keep rejected/unmatched clips visible.
5. Build groups from strong edges with cycle consistency. Normalize each group's offsets to nonnegative samples; do not infer timing between disconnected groups. Flag drift and retain original timing without automatic correction. A match that fails full-overlap consistency may be accepted only on a locally verified interval (`verified_local`), with that interval recorded and a review warning emitted; no speed change or claim of global synchronization is allowed.
6. Preserve all readable media, including silent video and media whose reference extraction failed. Export every original audio stream/channel enabled. Unreadable media can only be reported as errors, not fabricated into playable clips.
7. Export FCP7 xmeml version 4. Use rational frame rates, source rate for source in/out, sequence rate for timeline placement, and correct audio/video linking. Pack disconnected groups with two seconds between sections and mark `RELATIVE_TIMING_UNKNOWN`; append orphans under `NOT_SYNCED`.
8. Provide CLI `run` (also the default command), `extract`, `match`, `export`, `serve`, and `doctor`, plus the local optional web UI. Exchange JSON artifacts between extraction, matching and export.

## Operational requirements

- Python >=3.12; CI covers 3.12/3.13 on Windows, Linux and macOS.
- Core dependencies: NumPy, SciPy, jsonschema. Optional web: FastAPI, Uvicorn. Development: pytest, httpx, psutil.
- Bounded workers and subprocess timeouts; cancellation must terminate active processing without altering source media. Worker processes may fingerprint references, search candidates per reference stream and verify individual candidate hypotheses in parallel; output ordering and accepted edges must remain deterministic.
- Persist per-reference fingerprints in an optional, size-bounded cache keyed by source identity, stream, rate and landmark settings. Cache misses or corruption must transparently recompute; the cache must never bypass verification or confidence gates.
- Unique temporary directory per run, owner-aware cleanup restricted to that run, and `--keep-temp` for investigation. Standalone extraction must preserve WAVs for the next stage.
- Atomic JSON/XML writes where supported. Validate schema version and cross-artifact IDs before consuming data.
- Package JSON schemas and web static assets in source distributions and wheels. Keep runtime-only imports independent of FastAPI.

## Acceptance evidence

The complete local suite passed 265 tests plus 34 subtests on 2026-12-21, after quality-ranked verification windows, trimmed-spread handling, local-only acceptance and the timeline-name option were added. At the time of the earlier browser QA, the local suite had passed 181 tests plus 28 subtests; that QA confirmed rational FPS, correct partial status, accepted-match metrics, nine alignment rows, four orphan rows and five visible downloads, and predates the 2026-12-21 changes. The recorded 13-file pipeline run aligned nine media in two groups, retained four orphans, and passed structural XML validation. The Windows installer succeeded against an existing venv without system provisioning. A later local run after the configurable SQLite temp-store and two-phase parallel verification changes passed 280 tests plus 34 subtests with one external Starlette/TestClient warning. See the [validation report](validation-report.md).

The six CI matrix results, clean-machine/system provisioning checks and actual Premiere import still require evidence. The supplied XML is a structural fixture only; its offsets differ from acoustic results. A valid XML tree, synthetic benchmark or passing smoke test does not demonstrate Premiere compatibility or calibrated matching accuracy.
