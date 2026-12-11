"""Measurement harness for t11 (R-024..R-027).

Two pieces:

* ``OracleTranscriber`` — a deterministic ``Transcriber`` stand-in that returns
  the E-2 ground-truth transcript of the source whose PCM payload matches the
  reference WAV, with segment timing shifted by the *true* generation offset.
  Real ASR timestamps are file-relative, so for shifted duplicates every file
  gets identical timing; the oracle instead encodes the known offsets into the
  timing, which is what stage 2 needs to form useful narrowing windows. It lets
  us measure the narrowing mechanism (M1/M2/M3) without paying real ASR cost
  for ~350 minutes of synthetic audio on CPU.
* ``evaluate`` — sign-robust offset evaluation against ``ground_truth.json``.
  QA finding t10-qa-1: the engine's ``offset_samples`` sign is inverted versus
  the docs/matching.md convention ("positive = b starts later"), so a signed
  comparison would fail systematically; we compare magnitudes and also record
  the signed deviation (after convention normalization) as evidence.
"""
from __future__ import annotations

import hashlib
import math
import wave
from pathlib import Path

from acoustic_sync.asr.base import Segment, Transcriber, TranscriptionResult

ENGINE_ORACLE = "oracle-e2"


def payload_sha256(path) -> str:
    """SHA-256 of the raw PCM frames of a mono PCM16 WAV (headers excluded).

    ffmpeg re-encodes WAV input with identical sample format bit-exactly, so the
    payload digest identifies the source file regardless of container headers.
    """
    digest = hashlib.sha256()
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError(f"expected mono PCM16 reference, got {wav.getnchannels()}ch/{wav.getsampwidth()*8}bit")
        while True:
            chunk = wav.readframes(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


class OracleTranscriber(Transcriber):
    """Ground-truth transcription stand-in used for the t11 measurements.

    ``transcribe`` maps the reference WAV back to its E-2 source by PCM payload
    digest (fallback: duration, only unambiguous for non-duplicate lengths) and
    returns segments whose start times encode the true offset of that source
    relative to its group base. A global shift keeps every ``start_s >= 0``
    (pairs validation) while preserving all time *differences*.
    """

    engine = ENGINE_ORACLE
    model = "ground-truth"

    def __init__(self, ground_truth_dir, ground_truth=None, *, segment_seconds=30.0, language="ru"):
        self.calls = 0
        self.language = language
        self.segment_seconds = segment_seconds
        gt_dir = Path(ground_truth_dir)
        truth = ground_truth or _load_ground_truth(gt_dir)
        self._truth = truth
        self._by_payload: dict[str, dict] = {}
        self._by_duration: dict[float, list[dict]] = {}
        self.offsets: dict[str, float] = {}
        for source in truth["sources"]:
            path = gt_dir / source["file"]
            self._by_payload[payload_sha256(path)] = source
            self._by_duration.setdefault(round(source["duration_seconds"], 6), []).append(source)
        for record in truth["expected_offsets"]:
            self.offsets[record["b_id"]] = float(record["offset_seconds"])
            self.offsets.setdefault(record["a_id"], 0.0)
        for source in truth["sources"]:
            self.offsets.setdefault(source["id"], 0.0)
        # Common shift so that every segment start is >= 0 without changing any
        # pairwise difference (which is what the narrowing windows consume).
        self._shift = max(0.0, -min(self.offsets.values()))

    def _source_for(self, audio_path) -> dict:
        self.calls += 1
        source = self._by_payload.get(payload_sha256(audio_path))
        if source is not None:
            return source
        with wave.open(str(audio_path), "rb") as wav:
            duration = wav.getnframes() / wav.getframerate()
        candidates = self._by_duration.get(round(duration, 6), [])
        if len(candidates) == 1:
            return candidates[0]
        raise LookupError(f"oracle cannot map reference {audio_path} to a ground-truth source "
                          f"(payload digest unknown, duration {duration:.3f}s matches {len(candidates)} sources)")

    def transcribe(self, audio_path):
        source = self._source_for(audio_path)
        duration = source["duration_seconds"]
        text = source.get("transcript", "")
        count = max(1, math.ceil(duration / self.segment_seconds))
        piece = duration / count
        base = self._shift + self.offsets.get(source["id"], 0.0)
        segments = tuple(Segment(start_s=base + i * piece, end_s=base + (i + 1) * piece, text=text)
                         for i in range(count))
        return TranscriptionResult(language=self.language, duration_seconds=duration, segments=segments)


def _load_ground_truth(gt_dir):
    import json
    with open(gt_dir / "ground_truth.json", encoding="utf-8") as handle:
        return json.load(handle)


def evaluate(sync, ground_truth, tolerance_seconds=1.0):
    """M2/M3 metrics of a sync map against E-2 ground truth.

    Sign-robust per QA t10-qa-1: magnitudes are compared with ``abs`` on both
    sides; the signed deviation after convention normalization (``-engine``) is
    reported separately as evidence of the engine's sign convention.
    """
    gt_by_id = {source["id"]: source for source in ground_truth["sources"]}
    gt_of_media = {media["id"]: Path(media["relative_path"]).stem
                   for media in sync["media"]}
    expected = ground_truth["expected_offsets"]
    accepted = {}
    for record in sync.get("matches", []):
        if not record.get("accepted", False):
            continue
        key = frozenset((gt_of_media.get(record["a_id"], record["a_id"]),
                         gt_of_media.get(record["b_id"], record["b_id"])))
        accepted[key] = record

    correct_signed, correct_abs, errors_abs, errors_signed = [], [], [], []
    found = 0
    for record in expected:
        pair = frozenset((record["a_id"], record["b_id"]))
        match = accepted.get(pair)
        if match is None:
            continue
        found += 1
        engine_off = match["offset_seconds"]
        wanted = record["offset_seconds"]
        error_abs = abs(abs(engine_off) - abs(wanted))
        errors_abs.append(error_abs)
        errors_signed.append(-engine_off - wanted)  # convention-normalized (-engine == docs convention per t10-qa-1)
        if error_abs <= tolerance_seconds:
            correct_abs.append(True)
        else:
            correct_abs.append(False)
        if abs(-engine_off - wanted) <= tolerance_seconds:
            correct_signed.append(True)
        else:
            correct_signed.append(False)

    # Source-level correctness (R-025a): every accepted pair of the source is
    # within tolerance. Independent sources are correct iff they stayed unmatched.
    matched_sources = {gt_of_media.get(r["a_id"], r["a_id"]) for r in sync.get("matches", []) if r.get("accepted")} | \
                      {gt_of_media.get(r["b_id"], r["b_id"]) for r in sync.get("matches", []) if r.get("accepted")}
    per_source_ok: dict[str, bool] = {}
    for source_id in gt_by_id:
        pairs = [record for record in expected
                 if record["a_id"] == source_id or record["b_id"] == source_id]
        if not pairs:
            per_source_ok[source_id] = source_id not in matched_sources
            continue
        ok = True
        for record in pairs:
            match = accepted.get(frozenset((record["a_id"], record["b_id"])))
            if match is None or abs(abs(match["offset_seconds"]) - abs(record["offset_seconds"])) > tolerance_seconds:
                ok = False
                break
        per_source_ok[source_id] = ok

    # Group recovery: every ground-truth group is exactly one sync group.
    group_sets = {frozenset(gt_of_media.get(member["media_id"], member["media_id"])
                            for member in group["members"])
                  for group in sync.get("groups", [])}
    expected_groups = {}
    for source in ground_truth["sources"]:
        expected_groups.setdefault(source["group"], set()).add(source["id"])
    groups_recovered = sum(1 for members in expected_groups.values()
                           if len(members) > 1 and frozenset(members) in group_sets)
    expected_multi_groups = sum(1 for members in expected_groups.values() if len(members) > 1)

    false_pairs = sum(1 for record in sync.get("matches", [])
                      if record.get("accepted")
                      and gt_of_media.get(record["a_id"]) and gt_of_media.get(record["b_id"])
                      and gt_of_media[record["a_id"]] != gt_of_media[record["b_id"]]
                      and gt_by_id[gt_of_media[record["a_id"]]]["group"]
                      != gt_by_id[gt_of_media[record["b_id"]]]["group"])

    mean_abs = sum(errors_abs) / len(errors_abs) if errors_abs else None
    max_abs = max(errors_abs) if errors_abs else None
    mean_signed = sum(errors_signed) / len(errors_signed) if errors_signed else None
    return {
        "expected_offsets": len(expected),
        "found_offsets": found,
        "pair_completeness": found / len(expected) if expected else None,
        "correct_within_tolerance_abs": sum(correct_abs),
        "correct_within_tolerance_signed": sum(correct_signed),
        "correct_fraction_abs": sum(correct_abs) / len(expected) if expected else None,
        "mean_abs_error_seconds": mean_abs,
        "max_abs_error_seconds": max_abs,
        "mean_signed_error_normalized_seconds": mean_signed,
        "sources_correct": sum(per_source_ok.values()),
        "sources_total": len(per_source_ok),
        "sources_correct_fraction": sum(per_source_ok.values()) / len(per_source_ok) if per_source_ok else None,
        "groups_recovered": groups_recovered,
        "groups_expected": expected_multi_groups,
        "false_cross_group_pairs": false_pairs,
        "unmatched": len(sync.get("unmatched_clips", [])),
        "accepted_matches": sum(1 for r in sync.get("matches", []) if r.get("accepted")),
        "statistics": sync.get("statistics", {}),
    }