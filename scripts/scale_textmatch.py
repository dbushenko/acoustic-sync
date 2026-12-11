#!/usr/bin/env python3
"""Synthetic scale probe for the stage-2 text matching (no audio synthesis).

Models the user scale scenario: dozens-to-hundreds of files of equal length,
some of which are duplicate groups (variant recordings of the same content)
and some unique. Content uses the E-2 fixture's injective word-index ->
syllable mapping, so group vocabularies are disjoint and cross-group text
similarity stays below the threshold (verified empirically by the E-2 tests).

Each scenario runs in its own process invocation so peak RSS is per-scenario.

Usage:
    .venv/bin/python scripts/scale_textmatch.py S          # single scenario
    .venv/bin/python scripts/scale_textmatch.py            # all scenarios
"""
from __future__ import annotations

import math
import random
import resource
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.fixtures.benchmark_e2 import _SYLLABLES, _group_vocabulary  # noqa: E402

from acoustic_sync.textmatch.pairs import WindowedText, find_text_pairs  # noqa: E402

WINDOW_SECONDS = 10.0
OVERLAP_SECONDS = 2.0
STRIDE = WINDOW_SECONDS - OVERLAP_SECONDS  # 8 s -> ~450 windows/hour


def _windows_per_file(minutes: float) -> int:
    return max(1, math.ceil(minutes * 60.0 / STRIDE))


def _sentence(rng_words, n_words):
    return " ".join(rng_words[i] for i in n_words)


def build_entries(num_files, group_size, minutes_per_file):
    """Deterministic corpus: duplicate groups + unique files, same syllable pool.

    Group members share one 16-word vocabulary and one sentence layout, so
    their window texts are identical (Dice = 1.0). Unique files get their own
    disjoint vocabulary (injective word-index mapping, i < 576).
    """
    entries = []
    windows = _windows_per_file(minutes_per_file)
    file_index = 0
    group_index = 0
    while file_index < num_files:
        take = min(group_size, num_files - file_index)
        words = _group_vocabulary(group_index)
        # One canonical sentence per group; every member gets the same text.
        sentence = " ".join(words[(3 * k) % len(words)] for k in range(6)) + "."
        text = " ".join([sentence] * 4)  # ~4x repeated: long windows, dense grams
        for _ in range(take):
            media_id = f"scale-{file_index:04d}"
            for w in range(windows):
                start = w * STRIDE
                end = min(start + WINDOW_SECONDS, minutes_per_file * 60.0)
                entries.append(WindowedText(media_id, start, end, text))
            file_index += 1
        group_index += 1
    return entries


def peak_rss_mb():
    # Linux: ru_maxrss is in kilobytes.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def run_scenario(name, num_files, group_size, minutes_per_file, mode):
    entries = build_entries(num_files, group_size, minutes_per_file)
    n = len(entries)
    if mode == "complete":
        kwargs = {"max_pairs_per_source": None, "candidate_limit": None,
                  "max_postings_per_ngram": None}
    else:
        kwargs = {"max_pairs_per_source": 5, "candidate_limit": 20,
                  "max_postings_per_ngram": 100}
    t0 = time.perf_counter()
    result = find_text_pairs(entries, 0.8, kwargs["max_pairs_per_source"],
                             ngram_size=3, candidate_limit=kwargs["candidate_limit"],
                             max_postings_per_ngram=kwargs["max_postings_per_ngram"])
    elapsed = time.perf_counter() - t0

    # Ground truth at source-pair granularity: every cross-file pair inside a
    # duplicate group must be found (identical texts -> Dice 1.0 >= 0.8).
    expected = 0
    i = 0
    while i < num_files:
        take = min(group_size, num_files - i)
        expected += take * (take - 1) // 2
        i += take
    found = {(p.a_id, p.b_id) for p in result.pairs}
    found |= {(p.b_id, p.a_id) for p in result.pairs}
    missing = expected - sum(1 for a, b in found if a < b and _in_same_group(a, b, num_files, group_size))
    print(f"{name:>4} files={num_files:>4} g={group_size:>3} "
          f"minutes={minutes_per_file:>5} mode={mode:<8} "
          f"windows={n:>6} pairs={result.stats.pair_count:>9} "
          f"comparisons={result.stats.comparison_count:>12} "
          f"time={elapsed:>8.2f}s rss={peak_rss_mb():>8.1f}MB "
          f"expected_src_pairs={expected} missing={missing}")


def _in_same_group(a_id, b_id, num_files, group_size):
    a, b = int(a_id.split("-")[1]), int(b_id.split("-")[1])
    # groups are contiguous blocks of group_size file indices
    return a // group_size == b // group_size


def _event_words(event, n_words=16):
    """Stochastic vocabulary per event: random syllable triples from the shared
    pool. Different events share syllables binomially — like real transcripts
    sharing function words — so cross-event candidate density is realistic."""
    rng = random.Random(event)
    return ["".join(rng.choice(_SYLLABLES) for _ in range(3))
            for _ in range(n_words)]


def build_event_corpus(num_events, group_size, clip_minutes):
    """User-structure corpus: each event = group_size sources (cameras +
    recorder) recording the same conversation as <=5-min clips. Group members
    share one vocabulary and identical text; groups are small (2-3 sources).
    """
    entries = []
    windows = _windows_per_file(clip_minutes)
    sentence_words = 6
    for event in range(num_events):
        words = _event_words(event)
        sentence = " ".join(words[(3 * k) % len(words)]
                           for k in range(sentence_words)) + "."
        text = " ".join([sentence] * 4)
        for member in range(group_size):
            media_id = f"ev{event:04d}-src{member}"
            for w in range(windows):
                start = w * STRIDE
                end = min(start + STRIDE + OVERLAP_SECONDS,
                         clip_minutes * 60.0)
                entries.append(WindowedText(media_id, start, end, text))
    return entries


def run_event_scenario(name, num_events, group_size, clip_minutes, mode):
    entries = build_event_corpus(num_events, group_size, clip_minutes)
    n = len(entries)
    if mode == "complete":
        kwargs = {"max_pairs_per_source": None, "candidate_limit": None,
                  "max_postings_per_ngram": None}
    else:
        kwargs = {"max_pairs_per_source": 5, "candidate_limit": 20,
                  "max_postings_per_ngram": 100}
    t0 = time.perf_counter()
    result = find_text_pairs(entries, 0.8, kwargs["max_pairs_per_source"],
                             ngram_size=3, candidate_limit=kwargs["candidate_limit"],
                             max_postings_per_ngram=kwargs["max_postings_per_ngram"])
    elapsed = time.perf_counter() - t0
    # Expected source pairs: one per unordered pair inside each event group.
    expected = num_events * group_size * (group_size - 1) // 2
    found = {(p.a_id, p.b_id) for p in result.pairs}
    found |= {(p.b_id, p.a_id) for p in result.pairs}
    missing = expected - sum(1 for a, b in found if a < b)
    print(f"{name:>4} events={num_events:>4} g={group_size} "
          f"clip={clip_minutes:>4}min mode={mode:<8} "
          f"windows={n:>6} pairs={result.stats.pair_count:>9} "
          f"comparisons={result.stats.comparison_count:>12} "
          f"time={elapsed:>8.2f}s rss={peak_rss_mb():>8.1f}MB "
          f"expected_src_pairs={expected} missing={missing}")


SCENARIOS = [
    ("S", 20, 5, 30.0),
    ("M", 50, 5, 30.0),
    ("L", 100, 5, 30.0),
    ("XL", 100, 20, 30.0),
    # 36 unique files = the syllable-space injectivity bound (576 words / 16).
    ("U", 36, 1, 30.0),
]

# User structure: per day ~2-3 h video (1-2 cameras, <=5-min clips) + audio.
# day = 30 events x 3 sources x 5 min; week = 7 days; month = 30 days.
# day10/day20: user's stated max day, 10 and 20 h of source material
# (N = material_hours * 450 windows; E*g*38 windows at 5-min clips).
EVENT_SCENARIOS = [
    ("day", 30, 3, 5.0),
    ("day10", 40, 3, 5.0),
    ("day20", 80, 3, 5.0),
    ("week", 210, 3, 5.0),
    ("month", 900, 3, 5.0),
]


def main():
    wanted = sys.argv[1:] or [name for name, *_ in SCENARIOS]
    for name, num_files, group_size, minutes in SCENARIOS:
        if name not in wanted:
            continue
        for mode in ("complete", "bounded"):
            run_scenario(name, num_files, group_size, minutes, mode)
    for name, num_events, group_size, clip_minutes in EVENT_SCENARIOS:
        if name not in wanted:
            continue
        for mode in ("complete", "bounded"):
            run_event_scenario(name, num_events, group_size, clip_minutes, mode)


if __name__ == "__main__":
    main()