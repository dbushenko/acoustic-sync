# Matching design and interpretation

This describes the `matching/*.py` implementation. See [development](development.md) for measured performance and [Premiere validation](premiere-validation.md) for sample evidence. Source inspection is separate from test execution.

## Candidate search

1. Read per-stream PCM16 mono matching references at a consistent sample rate (22050 Hz by default).
2. Compute spectrograms in 20-second core chunks with three seconds of context. At 22050 Hz, the FFT size is 2048 and hop is 128 (1024/64 at 11025 Hz). Select up to four peaks per 0.1-second bucket and pair each anchor with up to eight subsequent peaks 0.08-2 seconds away. Hash the quantized frequencies and time difference.
3. Store hash occurrences in SQLite with `origin_samples` already added to anchor times. The inverted-index join compares different media only and ignores hashes with more than 100 postings. Vote in approximately 23.22 ms offset bins, retain at most 24 bins per reference pair, and select up to three modes separated by at least 150 ms.
4. Recount distinct supporting anchors within two bins of each mode to handle quantization boundaries. Select up to 15 anchor positions distributed across that support span for local verification. No full all-pair correlation is performed.
5. Apply the support threshold after the recount and before local verification. `support` counts the recounted anchor positions, and a candidate whose support is below `config.min_support` skips `refine()` entirely. Candidates with `support >= min_support` go to local FFT verification, scoring, and the cross-stream acceptance checks. If accepted hypotheses for a media pair disagree by more than one project frame after their direction is normalized, reject them as `ambiguous_stream_or_repeated_content_offsets`.

`min_support` defaults to 8 and accepts integers from 4 to 100000. The lower bound is 4 because the primary candidate query returns no modes below `support >= 4`; a threshold of 4 therefore passes every candidate. The upper bound is a validation policy, not an algorithmic maximum: support has no fixed ceiling, and 100000 is above observed values and high enough to skip every candidate on a small set. Values are never silently clamped. Skipping does not change `candidates()`, the set of up to three modes, candidate fields, `alternative_support`, or the order of records: a skipped mode still counts toward `alternative_support` for stronger modes of the same pair. The same `min_support` value is passed to `confidence()` and gates acceptance there.

Hash indexing avoids mandatory full correlation of every pair, but common hashes and noisy/repetitive recordings can still be expensive. Bounded candidates, windows, workers and timeouts need measured stress tests. No universal speed or memory bound is claimed.

## Parallel matching and the fingerprint cache

Matching uses worker processes when `config.workers > 1`. References are fingerprinted by a bounded process pool, then every reference stream's candidate search, refinement and scoring runs as a separate worker task. The effective pool size is `min(workers, reference count)`; `workers=1` executes the same functions in-process. Each stream still compares only with lower-numbered streams. Results are collected by stream ID and flattened before graph alignment, so worker completion order does not affect offsets, confidence or output order. The `workers` setting therefore bounds both extraction concurrency and matching concurrency.

Fingerprint rows are cached per source reference in integer `hashes`/`times` arrays. The cache key is a SHA-256 over the cache format version, resolved source path, source size, source modification time, audio stream index, reference sample rate and the effective fingerprint settings. Entries live under `.acoustic-sync-cache/fingerprints` in the process working directory by default, are enabled by default and are bounded to 20 GiB by mtime-based LRU eviction. Writes are atomic; reads validate the key, format version, array types and dimensions. A missing, malformed or mismatched entry is treated as a miss and recomputed. Changing the source file, stream, rate or landmark settings selects a new key. `--no-fingerprint-cache` disables reads and writes, `--fingerprint-cache-dir` relocates the cache, and `clear-cache` removes only owned 64-hex `.npz` entries.

The cache removes only the STFT/peak-pair computation. The SQLite index is still rebuilt for the run. Every candidate with `support >= min_support` still goes through the unchanged local verification, confidence gates, ambiguity checks and graph constraints; candidates below the threshold are skipped before verification and never reach those gates. `min_support` is not part of the cache key and does not affect fingerprinting, so changing the threshold neither invalidates the cache nor requires recomputing fingerprints. A cache hit cannot bypass the support gate or make an otherwise rejected pair acceptable. The run statistics expose `fingerprinting_seconds`, `verification_seconds`, `fingerprint_cache_hits` and `fingerprint_cache_misses`; `matching_seconds` remains the total matching stage time.

The per-reference worker collects all hash rows for its reference before writing the cache file, and the parent holds one cached entry while inserting it. At 22050 Hz this is roughly 11-12 MiB of arrays per audio hour. Memory therefore scales with the longest reference and the number of workers in addition to the per-process NumPy/SciPy footprint; lower `workers` on memory-constrained machines.

## Local FFT verification

`refinement.py` runs only for candidates with `support >= min_support`. It centers windows on the selected fingerprint landmarks, clips their positions to the overlapping region, and deduplicates coincident positions. Without landmarks it falls back to seven evenly spaced positions. Each window is nominally 0.5 seconds, shortened when overlap requires it; windows shorter than 0.25 seconds are rejected. The search radius is +/-0.12 seconds around the candidate offset.

Both signals receive pre-emphasis `y[n] = x[n] - 0.95*x[n-1]`. The verifier searches one reference around a fixed window from the other using FFT correlation, normalized by local signal energy. It uses the absolute peak, allowing polarity inversion. A usable peak must score at least 0.10 and lie away from the search boundary. At least three usable windows are required; otherwise the result is `weak_local_verification`.

A stationary consensus can exclude isolated false peaks only when at least `max(3, ceil(0.75*N))` of the N usable estimates lie within a radius of `max(2 samples, round(sample_rate * min(0.005 seconds, frame_seconds/4)))` around one estimate. Without that 75% consensus, all estimates remain. The retained median gives the refined offset; raw offsets remain in `raw_window_offsets_samples`, while `window_offsets_samples` contains retained estimates. Three windows need not be independent if their positions are close; coverage is reported separately.

Retained max-minus-min spread greater than one project frame produces `clock_drift_or_inconsistent_offset` and prevents acceptance. `verification_coverage` is the retained position span plus one window divided by candidate overlap, capped at 1. A fitted slope is reported as `drift_ppm`; it is diagnostic, not proof of clock drift. No correction is applied, and this gate is not a guarantee of detecting every drift pattern.

## Confidence and gates

Default acceptance requires verified local evidence and a heuristic score of at least 70 out of 100. `confidence.py` stores these components in `evidence.score_components`:

| Component | Points |
| --- | --- |
| Landmarks | `25 * min(1, support / 20)` |
| Coverage | `20 * min(1, max(span_seconds / max(0.1, overlap_seconds), verification_coverage) * 1.25)` |
| Correlation | `25 * min(1, median_correlation / 0.25)` |
| Consistency | `15 * exp(-offset_spread_seconds / 0.015)` |
| Uniqueness | `15 * max(0, 1 - alternative_support / max(1, support))` |

The sum is capped at 100 and rounded to two decimals. An unverified refinement scores zero. Support below `min_support` (the same configured threshold used for skipping, default 8, passed to `confidence()` by `match_reference()`), landmark span below `min(0.7 seconds, min_overlap)`, or overlap shorter than `min_overlap` caps the score at 49 and returns `insufficient_evidence`. Alternative-mode support at least 80% of the selected mode caps it at 49 with `ambiguous_repeated_content`. A verified score below the configured threshold is `below_confidence_threshold`. These gates remain in effect even when the confidence threshold is lowered. Silence and repetitive tones can produce misleading correlation; one large peak is insufficient.

The score is not a calibrated probability or a percentage of correctly synchronized clips. Lowering `--confidence-threshold` increases acceptance of weak evidence and should trigger manual review. `--min-overlap` controls a minimum overlap requirement, not an assertion that every short match is reliable.

## Diagnostics for skipped candidates

`matches` keeps one record for every candidate returned by `candidates()`, including candidates skipped by the support threshold; skipped candidates are not removed. The record shape is conditional:

- A verified candidate keeps the existing top-level fields and an `evidence` object containing candidate fields, local verification fields and `score_components`; it has no `verification_skipped` key.
- A skipped candidate has top-level `accepted: false`, `confidence: 0.0`, `reason: "insufficient_evidence"`, `offset_samples` equal to the voted candidate offset (a multiple of the vote bucket; refinement never runs), and `offset_seconds = offset_samples / sample_rate`. Its `evidence` contains all candidate fields plus `verified: false`, `reason: "insufficient_evidence"` and `verification_skipped: true`. It has no verification fields (`overlap_seconds`, `overlap_start_samples`, `overlap_end_samples`, `verification_windows`, `correlation`, `offset_spread_seconds`, `uncertainty_seconds`, `verification_coverage`, `drift_ppm`, `window_offsets_samples`, `raw_window_offsets_samples`) and no `score_components`.

`statistics.skipped_low_support_candidates` is always present and counts candidates skipped because recounted `support < min_support`, summed over all reference streams. `confidence()` is not called for skipped candidates. A checked candidate with `reason="insufficient_evidence"` from a span or overlap gate is not counted as skipped. The worker payload carries `min_support` with `min_overlap` and `confidence_threshold`; the parent sums per-stream skip counts in stream-ID order. `workers=1` and `workers>1` produce identical records, order and counts.

The diagnostic contract change is not additive: consumers that expect verification fields or `score_components` on every `matches` entry must handle skipped records. See [JSON contracts](json-contracts.md). With the default threshold on the control set, skipped candidates keep their candidate fields, and the four weak candidates whose reference offsets were previously refined (`clock_drift_or_inconsistent_offset`) now report the voted offset instead.

## Unmatched clips

`align()` leaves a media item unmatched when it has no accepted graph edge. Its `reason` is the item's `error` if present; otherwise it is the `reason` of the related match with the highest `confidence`, and among equal confidences the first related match in `matches` order (the `max` keeps the first maximum). If no related match exists, the reason is `no_audio` for items without audio streams and `no_acoustic_match` otherwise.

Because skipped matches remain in `matches` with `confidence: 0.0`, a media whose first related match is a skipped candidate can report `insufficient_evidence` even when it also has a verified-candidate record with zero confidence. At the default threshold on the control set, `media-18` has a skipped first related match (`media-18 -> media-0`) and a checked weak candidate (`media-18 -> media-7`) with `confidence: 0.0`; `media-19` has a skipped first related match (`media-19 -> media-0`) and no checked candidates. Both report `reason: "insufficient_evidence"`, while composition, order, `media_id`, `file_path` and `confidence` of `unmatched_clips` stay unchanged. At `min_support=100000` all candidates are skipped and all 20 media become unmatched. The `align()` rule itself is unchanged.

## Groups, cycles and drift

An edge `a -> b` stores `start(b) - start(a)` in manifest-rate samples: positive means b starts later. Its reverse has the opposite sign. Index times already include stream origins; refinement accounts for those origins when reading WAV positions, so do not apply the origin correction again to the final media offset.

Accepted matches are processed in descending confidence order. An edge joining previously disconnected vertices is added; an edge closing a path is checked against that path's summed offset. A residual greater than one project frame rejects it as `inconsistent_graph_cycle`. A consistent closing edge stays accepted in the match diagnostics but is not added to the adjacency structure. The retained graph therefore provides a spanning forest, not a least-squares timing adjustment.

Within a component, reference selection prefers audio-only media, then higher retained graph degree, longer duration, and relative path as a deterministic tie-breaker. Path confidence is the weakest edge score; the reference's self-path scores 100. `aligned_clips.offset_samples` is signed `start(file) - start(reference)`. Group member offsets subtract the minimum of these signed offsets, making the earliest member zero. For example, relative offsets -22050, 0 and 44100 at 22050 Hz become group offsets 0, 22050 and 66150. Reference selection does not establish a global wall clock. Singletons go to `unmatched_clips`.

Each group records `relative_timing_known: false`: relationships to other groups are unknown. Drift/inconsistency remains in match evidence for manual review without time stretching or inventing absolute time. The exporter packs sections with a two-second gap, labels disconnected-group markers `[RELATIVE_TIMING_UNKNOWN]`, and labels orphan section markers `[NOT_SYNCED]`. Clip names retain their original filenames. All original audio channels are enabled.

## Validation scenarios

Cover known positive/negative offsets, stream timestamp shifts, different sample rates, gain/noise changes, silence, periodic signals, minimal overlap, long clips, disconnected groups, inconsistent cycles, clock drift, no-audio video, and failed reference extraction. Check both accepted offsets and rejection behavior. See [development](development.md) for the CI scope.

The saved sample sync map contains nine aligned media in two groups and four unmatched media. The matching-only benchmark records 100 eight-second sources, 20 groups and zero unmatched sources. Test counts and control-set measurements, including the effect of `min_support` on the saved 20-source set, are recorded in the [validation report](validation-report.md) and [development](development.md); values recorded there before the support-threshold change are historical. These results do not establish Premiere acceptance or calibrated real-world accuracy.
