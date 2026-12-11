#!/usr/bin/env python3
"""Brute-force verification of the complete-mode zero-miss guarantee.

Builds a small corpus, computes Dice for ALL cross-source window pairs with
the engine's exact similarity(), and checks that find_text_pairs in complete
mode reports every source pair that has at least one window pair reaching the
threshold -- at several thresholds, including values below the 0.8 default.

If `missing` is 0 for every threshold, the structural guarantee holds:
no pair reaching min_similarity can be lost, because no truncation layer
exists in complete mode.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from scale_textmatch import build_event_corpus  # noqa: E402

from acoustic_sync.textmatch.pairs import find_text_pairs  # noqa: E402
from acoustic_sync.textmatch.similarity import similarity  # noqa: E402


def brute_force_expected(entries, threshold):
    """Source pairs with at least one cross-source window pair >= threshold."""
    by_source = {}
    for entry in entries:
        by_source.setdefault(entry.media_id, []).append(entry)
    sources = sorted(by_source)
    expected = set()
    for i, a in enumerate(sources):
        for b in sources[i + 1:]:
            for wa in by_source[a]:
                for wb in by_source[b]:
                    if similarity(wa.text, wb.text) >= threshold:
                        expected.add((a, b))
                        break
                else:
                    continue
                break
    return expected


def main():
    # 12 events x 3 sources x 3-min clips -> 12*3*23 = 828 windows.
    entries = build_event_corpus(num_events=12, group_size=3, clip_minutes=3.0)
    print(f"windows={len(entries)}")
    ok = True
    for threshold in (0.3, 0.5, 0.8):
        expected = brute_force_expected(entries, threshold)
        result = find_text_pairs(entries, threshold, None, ngram_size=3,
                                 candidate_limit=None,
                                 max_postings_per_ngram=None)
        found = {(p.a_id, p.b_id) for p in result.pairs}
        found |= {(p.b_id, p.a_id) for p in result.pairs}
        # Report unordered pairs: expected is (a<b); found may hold both
        # directions of each pair, so normalise before comparing.
        found_unordered = {tuple(sorted((a, b))) for a, b in found}
        missing = expected - found_unordered
        ok &= not missing
        print(f"threshold={threshold}: expected={len(expected)} "
              f"found={len(found_unordered)} missing={len(missing)}")
    print("ZERO-MISS GUARANTEE:", "HOLDS" if ok else "VIOLATED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())