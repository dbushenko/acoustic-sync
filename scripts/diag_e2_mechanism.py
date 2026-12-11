#!/usr/bin/env python3
"""Definitive mechanism probe for the E-2 50pp text-stage loss.

Replicates the benchmark's exact rng draw order for transcripts/durations/
offsets (skipping audio synthesis), builds the oracle segment layout and the
windowed entries exactly as the pipeline does, then instruments the n-gram
index: posting-list sizes, add-time truncation, and what candidates() returns
for a lost source (e2-src-009) at candidate_limit=20 vs unlimited.
"""
from __future__ import annotations

import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np

from tests.fixtures.benchmark_e2 import (
    _SYLLABLES, _WORDS_PER_GROUP, _SENTENCE_WORDS, _SENTENCES_PER_SOURCE,
    _group_vocabulary,
)
from acoustic_sync.textmatch.normalize import normalize
from acoustic_sync.textmatch.pairs import WindowedText, find_text_pairs
from acoustic_sync.textmatch.windows import build_windows
from acoustic_sync.textmatch import index as index_mod

SEED = 20261210
NUM_SOURCES = 20
GROUP_SIZE = 3
MIN_MINUTES, MAX_MINUTES = 5.0, 30.0
MAX_OFFSET = 45
SAMPLE_RATE = 22050  # generate() default; duration is rounded to a sample count


def draw_corpus(disjoint=False):
    """Replicate generate()'s master-rng draw order, minus audio synthesis."""
    master = np.random.default_rng(SEED)
    full_groups = NUM_SOURCES // GROUP_SIZE
    group_sizes = [GROUP_SIZE] * full_groups + [1] * (NUM_SOURCES % GROUP_SIZE)
    sources = []  # (source_id, transcript, duration_seconds, offset)
    for group_index, size in enumerate(group_sizes):
        if disjoint:
            # E2: truly disjoint vocabularies — 384 distinct syllables (8
            # groups x 48), what the fixture comment claims but
            # _group_vocabulary's %24 wraparound does not deliver. len(words)
            # unchanged (16), so rng consumption stays identical.
            pool = [f"{s}#{k}" for k in range(16) for s in _SYLLABLES]
            words = ["".join(pool[48 * group_index + 3 * i + j]
                             for j in range(3))
                     for i in range(_WORDS_PER_GROUP)]
        else:
            words = _group_vocabulary(group_index)
        # _transcript draw order: 8 sentences x 6 integers
        picked = [master.integers(0, len(words), _SENTENCE_WORDS)
                  for _ in range(_SENTENCES_PER_SOURCE)]
        sentences = [" ".join(words[int(i)] for i in row) for row in picked]
        transcript = ". ".join(sentences) + "."
        base_minutes = master.uniform(MIN_MINUTES, MAX_MINUTES)
        # generate() rounds the sample count: round(base_minutes * 60 * rate)
        duration = round(base_minutes * 60.0 * SAMPLE_RATE) / SAMPLE_RATE
        deltas = []
        for _member in range(1, size):
            sign = 1 if master.integers(0, 2) else -1
            deltas.append(sign * int(master.integers(1, MAX_OFFSET + 1)))
        # generate() consumes one master draw per group for audio synthesis
        # (benchmark_e2.py line 154). Skipping it desynchronizes every
        # subsequent group's transcript draw.
        _audio_seed = int(master.integers(0, 2**63))
        for member in range(size):
            offset = 0.0 if member == 0 else float(deltas[member - 1])
            sources.append((f"e2-src-{len(sources):03d}", transcript,
                          duration, offset, group_index))
    return sources


def oracle_segments(duration, offset, shift):
    count = max(1, math.ceil(duration / 30.0))
    piece = duration / count
    base = shift + offset
    return [(base + i * piece, base + (i + 1) * piece) for i in range(count)]


class _Seg:
    def __init__(self, start, end):
        self.start_s = start
        self.end_s = end


def build_entries(sources):
    """Windowed entries exactly as artifact._windowed_entries builds them."""
    shift = max(0.0, -min((off for _sid, _t, _d, off, _g in sources),
                          default=0.0))
    entries = []
    first_text = {}  # source -> first non-empty window text (probe material)
    for sid, transcript, duration, offset, _g in sources:
        segs = oracle_segments(duration, offset, shift)
        norm = normalize(transcript, "ru").text
        windows = build_windows([_Seg(a, b) for a, b in segs], sid, 10.0, 2.0)
        covered = [[] for _ in windows]
        for position, (start, _end) in enumerate(segs):
            for index, window in enumerate(windows):
                if window.start_s <= start <= window.end_s:
                    covered[index].append(position)
                    break
        for window, positions in zip(windows, covered):
            text = "".join(norm for _ in positions)
            entries.append(WindowedText(sid, window.start_s, window.end_s, text))
            if text and sid not in first_text:
                first_text[sid] = text
    return entries, first_text


def main():
    sources = draw_corpus()
    offsets = {sid: off for sid, _t, _d, off, _g in sources}
    shift = max(0.0, -min(offsets.values()))

    entries, first_text = build_entries(sources)

    per_source = {}
    for e in entries:
        per_source[e.media_id] = per_source.get(e.media_id, 0) + 1
    print(f"entries: {len(entries)} total; per-source window counts:")
    print("  " + ", ".join(f"{k.split('-')[-1]}:{v}" for k, v in sorted(per_source.items())))
    nonempty = {sid: 0 for sid in per_source}
    per_source_grams = {sid: set() for sid in per_source}
    all_grams = set()
    for e in entries:
        if e.text:
            nonempty[e.media_id] += 1
            grams = {e.text[i:i + 3] for i in range(len(e.text) - 2)}
            per_source_grams[e.media_id].update(grams)
            all_grams.update(grams)
    sizes = sorted(len(g) for g in per_source_grams.values())
    print(f"distinct trigrams per source (all windows): min={sizes[0]} max={sizes[-1]}")
    print(f"distinct trigrams corpus-wide: {len(all_grams)}")
    print("non-empty windows per source: "
          + ", ".join(f"{k.split('-')[-1]}:{v}" for k, v in sorted(nonempty.items())))

    # Index exactly as find_text_pairs builds it (same order: media_id, start, end).
    ordered = sorted(entries, key=lambda e: (e.media_id, e.start_s, e.end_s))
    idx = index_mod.NgramIndex(3)
    total_chars = sum(len(e.text) for e in ordered)
    print(f"DEBUG pre-index: entries={len(ordered)} total_chars={total_chars} "
          f"nonempty={sum(1 for e in ordered if e.text)}")
    for position, e in enumerate(ordered):
        idx.add(e.media_id, (e.media_id, position), e.text)
    print(f"DEBUG post-index: entry_count={idx.entry_count} ignored={idx.ignored_gram_count}")
    sizes = sorted((len(idx._postings[g]) for g in idx._postings), reverse=True)
    print(f"posting lists: {len(idx._postings)} grams; top sizes: {sizes[:8]}; "
          f"capped(>=100): {sum(1 for s in sizes if s >= 100)}")

    # What does a lost source see at limit=20 vs unlimited?
    # Probe with the FIRST NON-EMPTY window text: the last windows of each
    # source are empty by fixture geometry (30s oracle segments vs 10s
    # windows), so a last-entry-per-source probe would query '' and see none.
    for probe in ("e2-src-009", "e2-src-000"):
        text = first_text.get(probe, "")
        print(f"{probe}: windows={per_source.get(probe, 0)} "
              f"nonempty={nonempty.get(probe, 0)} probe_len={len(text)}")
        for limit in (20, 10**7):
            keys = idx.candidates(probe, text, limit)
            by_src = {}
            for key in keys:
                by_src[key[0]] = by_src.get(key[0], 0) + 1
            print(f"  limit={limit}: {len(keys)} candidates; "
                  f"sources: {dict(sorted(by_src.items()))}")
        # Posting reachability for the probe's grams: which sources can the
        # query even reach through the (capped) posting lists?
        q = Counter(text[i:i + 3] for i in range(len(text) - 2))
        reachable = set()
        capped = 0
        for gram in q:
            postings = idx._postings.get(gram, ())
            if len(postings) >= 100:
                capped += 1
            for key in postings:
                reachable.add(idx._source_of[key])
        print(f"  query grams={len(q)} capped_grams={capped}; "
              f"reachable sources via postings: "
              f"{sorted(s.split('-')[-1] for s in reachable)}")

    # Ground truth expectation: base<->variant pairs per group.
    expected = set()
    by_group = {}
    for sid, _t, _d, _off, g in sources:
        by_group.setdefault(g, []).append(sid)
    for g, sids in sorted(by_group.items()):
        if len(sids) > 1:
            base = sids[0]
            for other in sids[1:]:
                expected.add(tuple(sorted((base, other))))
    print(f"expected base<->variant pairs: {len(expected)}")

    def report(name, result):
        found = {(p.a_id, p.b_id) for p in result.pairs}
        matched = sum(1 for a, b in expected
                      if (a, b) in found or (b, a) in found)
        lost = sorted({s for a, b in expected
                       if (a, b) not in found and (b, a) not in found
                       for s in (a, b)})
        sims = sorted({round(p.similarity, 4) for p in result.pairs})
        print(f"{name}: pairs={len(result.pairs)} src-pairs={len(found)} "
              f"matched_expected={matched}/{len(expected)} "
              f"lost_sources={[s.split('-')[-1] for s in lost]} "
              f"comparisons={result.stats.comparison_count} sims={sims[:6]}")

    # End-to-end: reproduce the run matrix on the real entries.
    report("A default(0.8,20)",
           find_text_pairs(entries, 0.8, 5, 3, candidate_limit=20))
    report("D unlimited(0.8,1e7)",
           find_text_pairs(entries, 0.8, 5, 3, candidate_limit=10**7))

    # E1: is the posting cap alone responsible? uncap it, keep limit=20.
    old_cap = index_mod.MAX_POSTINGS_PER_NGRAM
    index_mod.MAX_POSTINGS_PER_NGRAM = 10**9
    report("E1 uncap postings, limit=20",
           find_text_pairs(entries, 0.8, 5, 3, candidate_limit=20))
    index_mod.MAX_POSTINGS_PER_NGRAM = old_cap

    # E2: truly disjoint vocabularies (what the fixture comment claims).
    sources2 = draw_corpus(disjoint=True)
    entries2, _ = build_entries(sources2)
    report("E2 disjoint vocab, limit=20",
           find_text_pairs(entries2, 0.8, 5, 3, candidate_limit=20))


if __name__ == "__main__":
    main()