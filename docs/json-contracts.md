# JSON contracts

The authoritative runtime schemas are packaged at `src/acoustic_sync/schemas/media_manifest.json` and `sync_map.json` and loaded through `importlib.resources`. Both use `schema_version: "1.0"`. Do not substitute a field named `version`. Application validation extends Draft 2020-12 with strict integer types and checks timing, metadata, IDs and reference relationships. Running an ordinary external schema validator alone does not reproduce all application checks.

Integer fields require actual JSON integers: `1` is accepted where otherwise valid, while `1.0`, `true` and `"1"` are not interchangeable. This applies to schema integer fields, root/reference sample rates, and video index/dimensions. Config likewise requires integer sample rate/workers, boolean keep-temp and fingerprint-cache enablement values, a non-empty cache directory string when enabled, a non-negative integer cache byte limit, non-boolean numeric timeout, minimum overlap and confidence, and `min_support` as a strict integer from 4 to 100000 (not a boolean, float or string). `min_support` defaults to 8. `Config.to_dict()` and `asdict(config)` include it, so newly written manifest, sync-map and run-report `config` objects carry `min_support`.

## media_manifest

Required top-level fields: `schema_version`, `sample_rate`, `media`, `input_dir`, `temp_dir`. `sample_rate` is 22050 by default or 11025. Every offset in reference samples uses this rate, not the original stream rate.

Each `media` item requires:

| Field | Meaning |
| --- | --- |
| `id` | Unique, nonempty media identifier. |
| `file_path`, `relative_path` | Original source path and input-relative path. |
| `kind` | `video` or `audio`. |
| `duration_seconds`, `duration` | Nonnegative numeric seconds and a string duration representation for rational timing. |
| `video` | Video metadata object or null. Export needs frame rate, width, height and stream timing. |
| `audio_streams` | Original stream metadata: `index`, `channels`, `sample_rate`, `start_time`, `duration`; exporter also consumes bit depth. |
| `status` | `ready`, `no_audio`, `extraction_failed`, or `error`. |

Each `references` entry requires `id`, `wav_path`, `sample_rate`, `origin_samples`, and **`stream_index`**. That index must identify a declared audio stream in the same media record. The reference sample rate must equal the root manifest/sync-map sample rate, not necessarily the original stream's rate. Audio stream indices and reference IDs must each be unique within a media item. These are matching references, not export audio. `origin_samples = round((stream_start_time - media_origin_seconds) * sample_rate)`, relative to primary video or the first audio origin if video is absent. It may be negative. The origin must be included when translating a correlation offset back to a source-media offset.

Media `duration` must parse as a finite nonnegative rational number string. Audio stream duration must be positive, and start time must parse as a finite rational value. Every non-error video record requires `video.index`, `width`, `height`, `frame_rate`, `duration`, and `start_time`. Index is a nonnegative integer; dimensions are positive integers; video frame rate and duration must be positive and timing values must parse as finite rational values. Examples include duration `"12.5"`, rate `"30000/1001"`, and signed start time `"-0.04"`; malformed, NaN/infinite and zero-denominator timing values are rejected.

`extraction_failed` means a probed media item has audio but no usable reference extraction; the source may still be playable and must be retained for export. Partial stream failure can leave a usable `ready` item with warnings and fewer references. `no_audio` keeps silent video. `error` records unreadable/unprobeable input and diagnostics.

Other emitted fields may include `config` (including `min_support` in new documents), `extraction_seconds`, `warnings`, `error`, `origin_seconds`, and `creation_time`. Creation timestamps do not independently prove synchronization. Old manifests without a `config` block or without `config.min_support` remain valid and accepted by `match`; matching uses the current Config/CLI/request threshold instead of a saved value.

## sync_map

Required top-level fields: `schema_version`, `sample_rate`, `media`, `groups`, `matches`, `master_tracks`, `aligned_clips`, `unmatched_clips`. Embedded `media` uses the same record structure, allowing export without reopening the manifest or reading extracted WAVs.

Each group requires `id`, `reference_id`, and at least two `members`. Each member contains `media_id`, integer `offset_samples >= 0`, and `confidence` on the schema's **0-100** scale. Offsets are normalized within the group, with the earliest media origin at zero; `reference_id` must identify a member but need not be the earliest member. Confidence is a heuristic score. Do not confuse normalization of offsets with a 0-1 confidence scale.

`matches` contains `a_id`, `b_id`, original stream indices `a_stream`/`b_stream`, `offset_samples`, `offset_seconds`, `confidence`, `accepted`, `reason`, and `evidence`. The offset convention is **start(b) - start(a)**; a positive offset means b starts later. The evidence keys are conditional:

- A candidate that reached local verification includes candidate support and alternative support with the fields produced by the local stage. Early local refusals (`evidence.verified: false`, such as `insufficient_overlap` or `weak_local_verification`) keep only the fields that stage produced and have no `score_components` or drift diagnostics. Candidates that pass local verification (`verified: true`) include verification windows, score components and drift diagnostics; `confidence()` adds `score_components` before the support, span, overlap and ambiguity gates, so checked-but-rejected candidates with `verified: true` (for example `insufficient_evidence`) still carry it. Refinement refusals such as `clock_drift_or_inconsistent_offset` have no `score_components`. Graph processing can change acceptance/reason and add `cycle_residual_samples`.
- For a candidate skipped because recounted `support < min_support`, the top level has `accepted: false`, `confidence: 0.0`, `reason: "insufficient_evidence"` and the voted candidate `offset_samples` (a multiple of the vote bucket). `evidence` contains all candidate fields (`a_stream`, `b_stream`, `offset_samples`, `support`, `span_seconds`, `anchor_first`, `anchor_last`, `anchor_positions`, `alternative_support`) plus `verified: false`, `reason: "insufficient_evidence"` and `verification_skipped: true`. It has **no** verification fields (`overlap_seconds`, `overlap_start_samples`, `overlap_end_samples`, `verification_windows`, `correlation`, `offset_spread_seconds`, `uncertainty_seconds`, `verification_coverage`, `drift_ppm`, `window_offsets_samples`, `raw_window_offsets_samples`) and **no** `score_components`.

`verification_skipped` appears only on skipped records and is `true`; checked records keep the previous field set and have no `verification_skipped` key. Skipped candidates remain in `matches`, but `confidence()` is not called for them. The schema does not require fields inside `matches` entries and stays at `schema_version: "1.0"`. This diagnostic change is **not additive**: consumers that expect verification fields or `score_components` on every `matches` record must be updated. In `unmatched_clips`, `reason` also changes as a consequence of the existing `align()` rule (the first related match at equal confidence, which can now be a skipped record with `reason: "insufficient_evidence"`).

`master_tracks` currently contains **source file-path strings**, one per group's selected reference, not media IDs. `groups[].reference_id` and `aligned_clips[].matched_to_id` provide the reference IDs.

`aligned_clips` records `media_id`, `file_path`, `matched_to` (reference path), `matched_to_id`, signed `offset_samples` and `offset_seconds`, `confidence`, `group_id`, `indirect`, and `alignment_path`. Its offset is **start(file) - start(reference)** and may be negative. Group member offsets are a separate normalized representation: subtract the earliest signed offset in that group. Path confidence is the minimum edge score, with 100 for the reference itself. Groups also emit `relative_timing_known: false` for unknown inter-group timing.

`unmatched_clips` entries require `media_id`, `file_path`, `confidence`, and `reason`. Detailed evidence keys remain extensible; consumers should tolerate additive keys. Newly emitted sync maps include `config.min_support`. `statistics` is an extensible object; in new documents it always includes `skipped_low_support_candidates` (integer >= 0), counting candidates skipped after the support recount, in addition to fingerprints, reference streams, matching seconds, accepted match count, `fingerprinting_seconds`, `verification_seconds`, `fingerprint_cache_hits` and `fingerprint_cache_misses`. Both `config.min_support` and `statistics.skipped_low_support_candidates` are additive: old documents lacking them stay valid, readable and exportable, and `validate()` does not require them. Old sync maps also lack `verification_skipped`; their records remain valid because entry contents are extensible.

Media IDs and group IDs must be unique. Each group's reference must be one of its members. Every media ID must appear exactly once across group memberships and `unmatched_clips`; unknown, repeated and missing assignments are rejected. Do not silently drop unreadable entries from the JSON accounting: the exporter can explicitly report why it cannot create a playable clip. `aligned_clips` and `matches` are diagnostic/derived views rather than additional source occurrences.

Minimal empty documents (valid shape, not useful media jobs):

```json
{"schema_version":"1.0","sample_rate":22050,"input_dir":"/media","temp_dir":"/tmp/run-id","media":[]}
```

```json
{"schema_version":"1.0","sample_rate":22050,"media":[],"groups":[],"matches":[],"master_tracks":[],"aligned_clips":[],"unmatched_clips":[]}
```

Artifacts use UTF-8 JSON with finite numbers. Validation recursively checks floating-point values in nested objects and lists before schema validation, rejecting NaN and infinity even inside extensible evidence fields. Atomic writers use `allow_nan=False`. Config requires timeout and minimum overlap to be finite and positive. Preserve original paths and sample precision when editing artifacts. Unknown schema versions fail clearly. For Windows JSON strings, escape backslashes or use forward slashes. Temporary references are local paths and are not portable attachments.
