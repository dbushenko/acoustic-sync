"""Public contract of acoustic_sync.matching.candidates (spec R-001..R-009).

Every behavioural test drives `candidates()` and nothing else. `_oracle_candidates`
below is a deliberately slow, independent re-implementation written straight from
the specification: it reads the raw index rows with plain SELECTs and aggregates in
plain Python, so it shares no SQL and no helper code with the module under test.
"""
import math
import random
import sqlite3
import sys

import pytest

from acoustic_sync.matching.candidates import candidates
from acoustic_sync.matching.index import FingerprintIndex
from acoustic_sync.runtime import Cancellation, Cancelled


# --- independent reference implementation of R-002..R-009 --------------------

def _sqlite_round(value):
    """SQLite ROUND(): exact halves are rounded away from zero.

    Python's round() rounds halves to even, and R-002 forbids changing the
    direction of the quantisation, so the reference has to follow SQLite here.
    """
    return math.floor(value + 0.5) if value >= 0 else -math.floor(-value + 0.5)


def _oracle_candidates(rows, media, stream_id, sample_rate):
    """Slow reference for R-002..R-009 over raw index rows.

    rows: iterable of (hash, stream, t); media: {stream_id: media_id}.
    """
    bucket = max(1, round(0.02322 * sample_rate))
    counts = {}
    by_hash = {}
    for h, stream, t in rows:
        counts[h] = counts.get(h, 0) + 1
        by_hash.setdefault(h, {}).setdefault(stream, []).append(t)

    # R-002: pairs (q = stream_id, p = target) sharing a hash, target < q,
    # different media_id, hash counted in stats with n <= 100.
    pairs = {}
    for h, per_stream in by_hash.items():
        if counts[h] > 100:
            continue
        q_times = per_stream.get(stream_id)
        if not q_times:
            continue
        for target, p_times in per_stream.items():
            if target >= stream_id or media.get(target) == media.get(stream_id):
                continue
            for q_t in q_times:
                for p_t in p_times:
                    pairs.setdefault(target, []).append((q_t - p_t, q_t))

    best = {}
    for target, differences in pairs.items():
        bins = {}
        for diff, q_t in differences:
            delta = _sqlite_round(diff * 1.0 / bucket)
            entry = bins.setdefault(delta, {"anchors": set(), "first": q_t, "last": q_t})
            entry["anchors"].add(q_t)
            entry["first"] = min(entry["first"], q_t)
            entry["last"] = max(entry["last"], q_t)
        # R-003: at most 24 bins per target, largest tuple first.
        best[target] = sorted(
            ((len(e["anchors"]), delta, e["first"], e["last"])
             for delta, e in bins.items() if len(e["anchors"]) >= 4),
            reverse=True)[:24]

    result = []
    for target in sorted(best):
        modes = []
        # R-004: at most three modes, strict 0.15*sample_rate separation.
        for support, delta, first, last in best[target]:
            offset = delta * bucket
            if any(abs(offset - m["offset_samples"]) < sample_rate * 0.15 for m in modes):
                continue
            modes.append({"a_stream": stream_id, "b_stream": target,
                          "offset_samples": offset, "support": support,
                          "span_seconds": (last - first) / sample_rate,
                          "anchor_first": first, "anchor_last": last})
            if len(modes) == 3:
                break
        # R-005/R-006: recount unique q.t over every pair of this target.
        differences = pairs.get(target, [])
        for mode in modes:
            offset = mode["offset_samples"]
            anchors = sorted({q_t for diff, q_t in differences
                             if abs(diff - offset) <= 2 * bucket})
            if anchors:
                mode["support"] = len(anchors)
                mode["span_seconds"] = (anchors[-1] - anchors[0]) / sample_rate
                # R-007: at most 15 positions, index rounded as Python rounds.
                count = min(15, len(anchors))
                mode["anchor_positions"] = [
                    anchors[round(i * (len(anchors) - 1) / max(1, count - 1))]
                    for i in range(count)]
        # R-008: best support among the other selected modes of the target.
        for mode in modes:
            mode["alternative_support"] = max(
                (other["support"] for other in modes if other is not mode), default=0)
        result.extend(modes)
    return result


# --- index builders -------------------------------------------------------

def _build_index(tmp_path, streams, postings, name="index.sqlite"):
    """Finalized FingerprintIndex from (stream_id, media_id) and (hash, stream, t)."""
    index = FingerprintIndex(tmp_path / name)
    for stream_id, media_id in streams:
        index.add_stream(stream_id, media_id)
    grouped = {}
    for h, stream, t in postings:
        grouped.setdefault(stream, ([], []))
        grouped[stream][0].append(h)
        grouped[stream][1].append(t)
    for stream, (hashes, times) in grouped.items():
        index.add_arrays(stream, hashes, times, 0)
    index.finalize()
    return index


def _bin(q_stream, target, delta, count, sample_rate, hash_base=0):
    """Postings whose differences all land in one quantisation bin.

    Every pair sharing hash `hash_base + i` has the difference `delta * bucket`
    (exactly one bin centre) and contributes one distinct q.t, so the primary
    support of the bin is `count`.
    """
    bucket = max(1, round(0.02322 * sample_rate))
    postings = []
    for i in range(count):
        h = hash_base + i
        postings.append((h, target, i))
        postings.append((h, q_stream, delta * bucket + i))
    return postings


def _rows(index):
    return index.connection.execute(
        "SELECT hash, stream, t FROM postings ORDER BY rowid").fetchall()


def _media(index):
    return dict(index.connection.execute(
        "SELECT id, media_id FROM streams").fetchall())


# --- R-006: support counts distinct q.t, not matching pairs ------------------

def test_candidates_counts_each_anchor_once(tmp_path):
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], [
        # Hash 20 is stored twice in the target stream, so the join produces two
        # pairs for the same q.t=46; support must still count it once.
        (20, 0, 0), (20, 0, 1), (21, 0, 2), (22, 0, 3), (23, 0, 4),
        (20, 1, 46), (21, 1, 47), (22, 1, 48), (23, 1, 49),
    ])
    try:
        result = candidates(index, 1, 1000, Cancellation())
    finally:
        index.close()
    # Five pairs, four distinct q.t, all of them inside one +/-2 bucket window.
    assert result == [{
        "a_stream": 1,
        "b_stream": 0,
        "offset_samples": 46,
        "support": 4,
        "span_seconds": 0.003,
        "anchor_first": 46,
        "anchor_last": 49,
        "anchor_positions": [46, 47, 48, 49],
        "alternative_support": 0,
    }]


# --- R-004: at most three modes, strict 0.15*sample_rate separation ---------

@pytest.mark.parametrize("sample_rate, expected_offsets", [
    # bucket=1, threshold=3.0: offset gap 3 is kept, gap 2 is dropped.
    (20, [6, 3, 0]),
    # bucket=2, threshold=12.0: offset gap 12 is kept, gap 10 is dropped.
    (80, [24, 12, 0]),
])
def test_candidates_mode_threshold_is_strict(tmp_path, sample_rate, expected_offsets):
    deltas = {20: [0, 1, 3, 6], 80: [0, 5, 6, 12]}[sample_rate]
    postings = []
    for base, delta in enumerate(deltas):
        postings += _bin(1, 0, delta, 4, sample_rate, hash_base=base * 10)
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, sample_rate, Cancellation())
    finally:
        index.close()
    assert [mode["offset_samples"] for mode in result] == expected_offsets


# --- R-007: anchor_positions capped at 15 ---------------------------------

def test_candidates_caps_anchor_positions_at_fifteen(tmp_path):
    postings = _bin(1, 0, 4, 40, 1000)
    # _bin puts the target postings at t=0..39 and the queried ones at
    # t=92..131; shift the queried stream so the anchors are 100..139.
    postings = [(h, stream, t + (100 - 92) if stream == 1 else t)
                for h, stream, t in postings]
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, 1000, Cancellation())
    finally:
        index.close()
    assert len(result) == 1
    mode = result[0]
    assert mode["support"] == 40
    assert mode["anchor_first"] == 100
    assert mode["anchor_last"] == 139
    # round(i*39/14) with Python's half-to-even rounding.
    assert mode["anchor_positions"] == [
        100, 103, 106, 108, 111, 114, 117, 120, 122,
        125, 128, 131, 133, 136, 139]


# --- R-008: alternative_support after the recount ---------------------------

def test_candidates_alternative_support_uses_recounted_support(tmp_path):
    # Bins 6 and 7 are 23 samples apart, i.e. below the 150 sample threshold, so
    # only one of them becomes a mode. Both of them still feed the recount of the
    # neighbouring mode (R-005 counts every pair of the target, not only kept bins).
    postings = []
    for base, delta in enumerate([0, 6, 7, 14]):
        postings += _bin(1, 0, delta, 4, 1000, hash_base=base * 10)
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, 1000, Cancellation())
    finally:
        index.close()
    assert [mode["offset_samples"] for mode in result] == [322, 161, 0]
    # Mode 161 covers the window of both bins 6 and 7 -> eight distinct anchors.
    assert [mode["support"] for mode in result] == [4, 8, 4]
    assert [mode["alternative_support"] for mode in result] == [8, 4, 8]


# --- R-002: media_id and stats.n filters ----------------------------------

def test_candidates_requires_different_media_id(tmp_path):
    postings = _bin(1, 0, 2, 4, 1000)
    same = _build_index(tmp_path, [(0, "media-a"), (1, "media-a")], postings,
                        name="same.sqlite")
    try:
        assert candidates(same, 1, 1000, Cancellation()) == []
    finally:
        same.close()
    different = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings,
                             name="different.sqlite")
    try:
        assert len(candidates(different, 1, 1000, Cancellation())) == 1
    finally:
        different.close()


def test_candidates_stats_limit_boundary_is_inclusive(tmp_path):
    # stats.n <= 100 is inclusive: hash 7 stored exactly 100 times still votes,
    # 101 times it is dropped by R-002.
    def build(target_count, name):
        postings = ([(7, 0, i) for i in range(target_count)] +
                    [(7, 1, 46 + i) for i in range(50)])
        return _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings,
                            name=name)

    included = build(50, "included.sqlite")
    try:
        assert candidates(included, 1, 1000, Cancellation()) != []
    finally:
        included.close()
    excluded = build(51, "excluded.sqlite")
    try:
        assert candidates(excluded, 1, 1000, Cancellation()) == []
    finally:
        excluded.close()


def test_candidates_skips_hashes_above_the_stats_limit(tmp_path):
    # Hash 999 is stored 120 times, i.e. stats.n = 120 > 100 -> excluded (R-002).
    postings = [(999, 0, i) for i in range(60)] + [(999, 1, 46 + i) for i in range(60)]
    postings += _bin(1, 0, 2, 4, 1000)
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, 1000, Cancellation())
    finally:
        index.close()
    assert [mode["offset_samples"] for mode in result] == [46]
    assert result[0]["support"] == 4


# --- R-002: p.stream < q.stream ------------------------------------------

def test_candidates_only_pairs_lower_stream_ids(tmp_path):
    # Every stream carries the same four hashes, so any pair of streams matches.
    # R-002 keeps only p.stream < q.stream, which fixes the b_stream ordering.
    postings = []
    for stream in [0, 1, 2]:
        postings += _bin(3, stream, 2, 4, 1000)
    index = _build_index(tmp_path,
                         [(0, "media-a"), (1, "media-b"), (2, "media-c"),
                          (3, "media-d")], postings)
    try:
        assert [m["b_stream"] for m in candidates(index, 1, 1000, Cancellation())] == [0]
        assert [m["b_stream"] for m in candidates(index, 2, 1000, Cancellation())] == [0, 1]
        assert candidates(index, 0, 1000, Cancellation()) == []
        assert candidates(index, 9, 1000, Cancellation()) == []
    finally:
        index.close()


# --- R-001/R-006/R-009: record shape, field set and ordering ----------------

def test_candidates_records_carry_exactly_the_contract_fields(tmp_path):
    postings = []
    for base, stream in enumerate([0, 1, 2]):
        postings += _bin(3, stream, 2, 4, 1000, hash_base=base * 10)
    index = _build_index(tmp_path,
                         [(0, "media-a"), (1, "media-b"), (2, "media-c"),
                          (3, "media-d")], postings)
    try:
        result = candidates(index, 3, 1000, Cancellation())
    finally:
        index.close()
    assert [mode["b_stream"] for mode in result] == [0, 1, 2]
    for mode in result:
        assert set(mode) == {"a_stream", "b_stream", "offset_samples", "support",
                             "span_seconds", "anchor_first", "anchor_last",
                             "anchor_positions", "alternative_support"}
        assert mode["a_stream"] == 3


# --- R-002: SQLite rounds halves away from zero, Python rounds to even -------

def test_candidates_quantisation_follows_sqlite_rounding(tmp_path):
    # sample_rate=80 -> bucket=2, so a difference of 5 quantises to 5/2 = 2.5:
    # SQLite gives 3 (offset 6), Python's round() would give 2 (offset 4).
    postings = [(10 + i, 0, i) for i in range(4)] + \
               [(10 + i, 1, 5 + i) for i in range(4)]
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, 80, Cancellation())
    finally:
        index.close()
    assert [mode["offset_samples"] for mode in result] == [6]
    assert result[0]["support"] == 4


def test_candidates_keeps_negative_offsets_signed(tmp_path):
    # The queried stream is earlier than the target: q.t - p.t is negative.
    postings = [(10 + i, 0, 46 + i) for i in range(4)] + \
               [(10 + i, 1, i) for i in range(4)]
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, 1000, Cancellation())
    finally:
        index.close()
    assert [mode["offset_samples"] for mode in result] == [-46]
    assert result[0]["anchor_first"] == 0
    assert result[0]["anchor_last"] == 3


# --- empty inputs ------------------------------------------------------------

def test_candidates_drops_bins_with_fewer_than_four_anchors(tmp_path):
    # One bin, three distinct q.t: primary support 3 < 4 -> R-002 drops the bin,
    # so the target yields no record at all.
    postings = [(i, 0, i) for i in range(3)] + [(i, 1, 46 + i) for i in range(3)]
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        assert candidates(index, 1, 1000, Cancellation()) == []
    finally:
        index.close()


def test_candidates_returns_nothing_for_empty_and_unknown_streams(tmp_path):
    empty = _build_index(tmp_path, [], [], name="empty.sqlite")
    try:
        assert candidates(empty, 0, 1000, Cancellation()) == []
    finally:
        empty.close()
    registered = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], [],
                              name="registered.sqlite")
    try:
        assert candidates(registered, 1, 1000, Cancellation()) == []
    finally:
        registered.close()
    unmatched = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")],
                             [(7, 0, 0), (8, 1, 46)], name="unmatched.sqlite")
    try:
        assert candidates(unmatched, 1, 1000, Cancellation()) == []
    finally:
        unmatched.close()


# --- determinism ----------------------------------------------------------------

def test_candidates_is_independent_of_insertion_order(tmp_path):
    # Thirty contiguous bins: more than the 24-bin cap of R-003, and the mode
    # scan keeps deltas 29, 22 and 15 (offsets 667, 506, 345) at sample_rate=1000.
    postings = []
    for delta in range(30):
        postings += _bin(1, 0, delta, 4, 1000, hash_base=delta * 10)
    postings += _bin(3, 2, 3, 4, 1000, hash_base=400)
    streams = [(0, "media-a"), (1, "media-b"), (2, "media-c"), (3, "media-d")]

    first = _build_index(tmp_path, streams, postings, name="first.sqlite")
    try:
        expected_one = candidates(first, 1, 1000, Cancellation())
        expected_three = candidates(first, 3, 1000, Cancellation())
    finally:
        first.close()
    assert [mode["offset_samples"] for mode in expected_one] == [667, 506, 345]
    assert [mode["offset_samples"] for mode in expected_three] == [69]

    shuffled = list(reversed(postings))
    second = _build_index(tmp_path, list(reversed(streams)), shuffled,
                          name="second.sqlite")
    try:
        assert candidates(second, 1, 1000, Cancellation()) == expected_one
        assert candidates(second, 3, 1000, Cancellation()) == expected_three
    finally:
        second.close()


# --- R-005/R-006: recount over neighbouring bins keeps the primary ends -------------

def test_candidates_recounts_anchors_across_bins_but_keeps_primary_ends(tmp_path):
    # sample_rate=1000 -> B=23, so the +/-2B window around offset 46 is [0, 92].
    postings = []
    # Primary bin delta=2 (offset 46), support 5: q.t = 100..104.
    for i in range(5):
        postings += [(i, 0, 54 + i), (i, 1, 100 + i)]
    # Neighbour bin delta=3 (offset 69, |69-46| = 23 <= 46), support 4: q.t = 200..203.
    for i in range(4):
        postings += [(10 + i, 0, 131 + i), (10 + i, 1, 200 + i)]
    # The same q.t=103 arrives through a second hash: still one anchor and one
    # support unit (R-005/R-006 count distinct q.t, not pairs or hashes).
    postings += [(31, 0, 57), (31, 1, 103)]
    # A third p.t for q.t=102 inside the window (diff 24): its bin delta=1 has
    # primary support 1, so it is never a mode, but R-005 still counts its pair.
    postings += [(30, 0, 56), (30, 0, 78), (30, 1, 102)]
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, 1000, Cancellation())
    finally:
        index.close()
    assert result == [{
        "a_stream": 1,
        "b_stream": 0,
        "offset_samples": 46,
        "support": 9,
        "span_seconds": 0.103,
        # Primary MIN(q.t)/MAX(q.t) of the bin (100..104), not the recounted
        # anchors' ends (100 / 203).
        "anchor_first": 100,
        "anchor_last": 104,
        "anchor_positions": [100, 101, 102, 103, 104, 200, 201, 202, 203],
        "alternative_support": 0,
    }]


# --- R-003/R-004: tuple ordering (support first) and the three-mode limit -----------

def test_candidates_ranks_bins_by_support_before_delta(tmp_path):
    # delta=0 with support 6 versus delta=20 (offset 460) with support 4: the
    # (support, delta, anchor_first, anchor_last) order picks offset 0 first.
    postings = []
    for i in range(6):
        postings += [(i, 0, 10 + i), (i, 1, 10 + i)]
    for i in range(4):
        postings += [(20 + i, 0, -360 + i), (20 + i, 1, 100 + i)]
    # A far-away bin with primary support 3 is dropped by R-002 and must not
    # reach alternative_support or the anchors.
    for i in range(3):
        postings += [(40 + i, 0, 1080 + i), (40 + i, 1, 2000 + i)]
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, 1000, Cancellation())
    finally:
        index.close()
    assert result == [
        {"a_stream": 1, "b_stream": 0, "offset_samples": 0, "support": 6,
         "span_seconds": 0.005, "anchor_first": 10, "anchor_last": 15,
         "anchor_positions": [10, 11, 12, 13, 14, 15], "alternative_support": 4},
        {"a_stream": 1, "b_stream": 0, "offset_samples": 460, "support": 4,
         "span_seconds": 0.003, "anchor_first": 100, "anchor_last": 103,
         "anchor_positions": [100, 101, 102, 103], "alternative_support": 6},
    ]


def test_candidates_caps_at_twenty_four_bins_and_orders_ties(tmp_path):
    # Thirty contiguous bins with equal-support ties (supports cycle 4/5/6);
    # sample_rate=1000 -> B=23, threshold 150. More than the 24-bin cap of R-003.
    postings = []
    for delta in range(30):
        postings += _bin(1, 0, delta, 4 + delta % 3, 1000, hash_base=delta * 10)
    streams = [(0, "media-a"), (1, "media-b")]
    index = _build_index(tmp_path, streams, postings, name="ordered.sqlite")
    try:
        result = candidates(index, 1, 1000, Cancellation())
        oracle = _oracle_candidates(_rows(index), _media(index), 1, 1000)
    finally:
        index.close()
    assert result == oracle
    # support 6 bins outrank support 5/4 ones; within equal support the higher
    # delta wins; the 150-sample spacing leaves exactly deltas 29, 20 and 11.
    assert [mode["offset_samples"] for mode in result] == [667, 460, 253]
    shuffled = list(postings)
    random.Random(20261221).shuffle(shuffled)
    other = _build_index(tmp_path, list(reversed(streams)), shuffled,
                         name="shuffled.sqlite")
    try:
        assert candidates(other, 1, 1000, Cancellation()) == result
    finally:
        other.close()


def test_candidates_applies_the_twenty_four_bin_cap(tmp_path):
    # sample_rate=1000 -> B=23, threshold 150. Ranks go by support first:
    #   support 20: delta 0        (mode 1, offset 0)
    #   support 19: deltas +-1..+-6 -> within 150 of offset 0, all skipped
    #   support 18: delta 12       (mode 2, offset 276; 276 >= 150 from mode 1)
    #   support 17: deltas 7..11, 13..18 -> within 150 of a mode, all skipped;
    #               delta 7 is rank 25 and delta 20 (support 15, offset 460)
    #               is rank 26, so the 24-bin cap of R-003 drops both.
    # Offset 460 is >= 150 from both modes and would be mode 3 without the cap,
    # so the capped result has exactly two modes.
    counts = {0: 20, 12: 18, 20: 15}
    for delta in [1, 2, 3, 4, 5, 6, -1, -2, -3, -4, -5, -6]:
        counts[delta] = 19
    for delta in [7, 8, 9, 10, 11, 13, 14, 15, 16, 17, 18]:
        counts[delta] = 17
    assert len(counts) == 26
    postings = []
    hash_base = 0
    for delta, support in counts.items():
        postings += _bin(1, 0, delta, support, 1000, hash_base=hash_base)
        hash_base += support
    streams = [(0, "media-a"), (1, "media-b")]
    index = _build_index(tmp_path, streams, postings, name="capped.sqlite")
    try:
        result = candidates(index, 1, 1000, Cancellation())
        oracle = _oracle_candidates(_rows(index), _media(index), 1, 1000)
    finally:
        index.close()
    assert [mode["offset_samples"] for mode in result] == [0, 276]
    assert result == oracle
    other = _build_index(tmp_path, streams, list(reversed(postings)),
                         name="capped-reversed.sqlite")
    try:
        assert candidates(other, 1, 1000, Cancellation()) == result
    finally:
        other.close()


# --- R-009: other streams do not influence the result -------------------------------

def test_candidates_ignores_streams_outside_the_pairs(tmp_path):
    base = _bin(1, 0, 2, 4, 1000)
    # Stream 2 is above the queried stream (excluded by p.stream < q.stream) and
    # shares hashes only with the target, while stream 3 shares no hash at all.
    noise = (_bin(2, 0, 5, 4, 1000, hash_base=100) +
             [(200 + i, 3, i) for i in range(4)])
    streams = [(0, "media-a"), (1, "media-b"), (2, "media-c"), (3, "media-d")]
    quiet = _build_index(tmp_path, streams, base, name="quiet.sqlite")
    try:
        expected = candidates(quiet, 1, 1000, Cancellation())
    finally:
        quiet.close()
    noisy = _build_index(tmp_path, streams, base + noise, name="noisy.sqlite")
    try:
        assert candidates(noisy, 1, 1000, Cancellation()) == expected
    finally:
        noisy.close()
    assert [mode["b_stream"] for mode in expected] == [0]


# --- R-002: negative halves round away from zero ------------------------------------

def test_candidates_quantises_negative_halves_like_sqlite(tmp_path):
    # sample_rate=80 -> bucket=2; q.t - p.t = -5 gives -2.5, SQLite ROUND gives
    # -3 (offset -6) while Python's round() would give -2 (offset -4).
    postings = [(10 + i, 0, 5 + i) for i in range(4)] + \
               [(10 + i, 1, i) for i in range(4)]
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings)
    try:
        result = candidates(index, 1, 80, Cancellation())
    finally:
        index.close()
    assert result == [{
        "a_stream": 1,
        "b_stream": 0,
        "offset_samples": -6,
        "support": 4,
        "span_seconds": 3 / 80,
        "anchor_first": 0,
        "anchor_last": 3,
        "anchor_positions": [0, 1, 2, 3],
        "alternative_support": 0,
    }]


# --- oracle agreement on randomised indexes -----------------------------------------

@pytest.mark.parametrize("sample_rate", [20, 80, 1000, 11025, 22050])
@pytest.mark.parametrize("seed", range(4))
def test_candidates_matches_slow_oracle(tmp_path, sample_rate, seed):
    rng = random.Random(seed * 7919 + sample_rate)
    stream_count = rng.randint(2, 5)
    media_pool = ["media-a", "media-b", "media-a", "media-c"]
    streams = [(i, rng.choice(media_pool)) for i in range(stream_count)]
    hash_pool = list(range(rng.randint(2, 20)))
    postings = []
    for stream_id, _ in streams:
        for _ in range(rng.randint(1, 40)):
            postings.append((rng.choice(hash_pool), stream_id, rng.randint(-20, 300)))
    # One hash above the stats.n <= 100 limit, one hash with a single posting.
    for _ in range(120):
        postings.append((999, rng.choice(streams)[0], rng.randint(-20, 300)))
    index = _build_index(tmp_path, streams, postings)
    try:
        rows = _rows(index)
        media = _media(index)
        for stream_id in range(stream_count):
            assert candidates(index, stream_id, sample_rate, Cancellation()) == \
                _oracle_candidates(rows, media, stream_id, sample_rate)
    finally:
        index.close()

# --- R-010/R-014/R-015: readonly connection, SQL parameters and pair passes ---

class _ConnectionProbe:
    """Delegating sqlite3 connection wrapper recording executed statements."""

    def __init__(self, connection, max_parameters):
        self._connection = connection
        self.max_parameters = max_parameters
        self.statements = []

    def execute(self, sql, parameters=()):
        parameters = tuple(parameters)
        assert sql.count("?") == len(parameters), (sql, parameters)
        assert len(parameters) <= self.max_parameters, (
            f"SQL got {len(parameters)} parameters (limit {self.max_parameters}): {sql.strip()}")
        self.statements.append(sql)
        return self._connection.execute(sql, parameters)

    def __getattr__(self, name):
        return getattr(self._connection, name)


class _IndexProbe:
    """Index stand-in exposing the probed connection (candidates uses only that)."""

    def __init__(self, connection):
        self.connection = connection


def _read_snapshot(connection):
    return (
        connection.execute(
            "SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall(),
        connection.execute("SELECT hash, stream, t FROM postings ORDER BY rowid").fetchall(),
        connection.execute("SELECT hash, n FROM stats ORDER BY hash").fetchall(),
        connection.execute("SELECT id, media_id FROM streams ORDER BY id").fetchall(),
    )


def test_candidates_matches_writable_result_through_readonly_index(tmp_path):
    postings = []
    for base, stream in enumerate([0, 1, 2]):
        postings += _bin(3, stream, 2, 4, 1000, hash_base=base * 10)
    postings += _bin(3, 0, 8, 4, 1000, hash_base=100)
    streams = [(0, "media-a"), (1, "media-b"), (2, "media-c"), (3, "media-d")]
    path = tmp_path / "readonly-source.sqlite"
    writable = _build_index(tmp_path, streams, postings, name=path.name)
    try:
        expected = candidates(writable, 3, 1000, Cancellation())
    finally:
        writable.close()
    assert expected != []

    readonly = FingerprintIndex.readonly(path)
    try:
        before = _read_snapshot(readonly.connection)
        trace = []
        readonly.connection.set_trace_callback(trace.append)
        try:
            result = candidates(readonly, 3, 1000, Cancellation())
            # Same connection stays usable for plain SELECTs afterwards.
            stats_count = readonly.connection.execute("SELECT COUNT(*) FROM stats").fetchone()[0]
            after = _read_snapshot(readonly.connection)
        finally:
            readonly.connection.set_trace_callback(None)
    finally:
        readonly.close()
    assert result == expected
    assert stats_count > 0
    assert before == after
    verbs = {statement.split(None, 1)[0].upper() for statement in trace if statement.strip()}
    assert verbs <= {"SELECT"}, verbs


def test_candidates_readonly_empty_index_and_zero_stream(tmp_path):
    path = tmp_path / "readonly-empty.sqlite"
    empty = _build_index(tmp_path, [], [], name=path.name)
    empty.close()
    readonly = FingerprintIndex.readonly(path)
    try:
        assert candidates(readonly, 0, 1000, Cancellation()) == []
        assert readonly.connection.execute("SELECT COUNT(*) FROM postings").fetchone()[0] == 0
    finally:
        readonly.close()


def test_writable_index_keeps_temp_data_in_memory(tmp_path):
    index = FingerprintIndex(tmp_path / "writable-pragmas.sqlite")
    try:
        temp_store = index.connection.execute("PRAGMA temp_store").fetchone()[0]
    finally:
        index.close()
    assert temp_store == 2


def test_writable_index_can_keep_temp_data_on_disk(tmp_path):
    index = FingerprintIndex(tmp_path / "writable-disk-pragmas.sqlite", temp_store_in_memory=False)
    try:
        temp_store = index.connection.execute("PRAGMA temp_store").fetchone()[0]
    finally:
        index.close()
    assert temp_store == 1


def test_readonly_index_can_keep_temp_data_on_disk_and_keeps_mmap(tmp_path):
    path = tmp_path / "readonly-disk-pragmas.sqlite"
    _build_index(tmp_path, [(0, "media-a")], [(7, 0, 0)], name=path.name).close()
    default = FingerprintIndex.readonly(path)
    on_disk = FingerprintIndex.readonly(path, temp_store_in_memory=False)
    try:
        temp_store = on_disk.connection.execute("PRAGMA temp_store").fetchone()[0]
        row = on_disk.connection.execute("PRAGMA mmap_size").fetchone()
        on_disk_mmap = row[0] if row else 0
        row = default.connection.execute("PRAGMA mmap_size").fetchone()
        default_mmap = row[0] if row else 0
    finally:
        on_disk.close()
        default.close()
    assert temp_store == 1
    assert on_disk_mmap == default_mmap


def test_readonly_index_keeps_temp_data_in_memory_and_enables_mmap(tmp_path):
    path = tmp_path / "readonly-pragmas.sqlite"
    _build_index(tmp_path, [(0, "media-a")], [(7, 0, 0)], name=path.name).close()
    readonly = FingerprintIndex.readonly(path)
    try:
        temp_store = readonly.connection.execute("PRAGMA temp_store").fetchone()[0]
        row = readonly.connection.execute("PRAGMA mmap_size").fetchone()
        mmap_size = row[0] if row else 0
        options = {}
        for option in readonly.connection.execute("PRAGMA compile_options"):
            name, _, value = option[0].partition("=")
            options[name] = value
    finally:
        readonly.close()
    # temp_store 2 = MEMORY. SQLite clamps PRAGMA mmap_size to the hard
    # SQLITE_MAX_MMAP_SIZE limit and reports the effective value. Without the
    # compile option SQLite defaults to 0x7fff0000 on platforms that support
    # mmap and to 0 on the others; MAX_MMAP_SIZE=0 or OMIT_MMAP disables mmap.
    assert temp_store == 2
    max_mmap = options.get("MAX_MMAP_SIZE")
    if "OMIT_MMAP" in options:
        expected_mmap = 0
    elif max_mmap is not None:
        expected_mmap = min(1024 ** 3, int(max_mmap, 0))
    elif sys.platform.startswith(("linux", "win", "darwin", "sunos", "dragonfly")):
        expected_mmap = min(1024 ** 3, 0x7FFF0000)
    else:
        expected_mmap = 0
    assert mmap_size == expected_mmap


def test_candidates_sql_parameters_do_not_grow_with_target_count(tmp_path):
    # 30 targets that all survive the top-24 aggregation. The prototype sent
    # every target in one IN (?, ?, ...) list; the limit below fails that.
    target_count = 30
    postings = []
    for target in range(target_count):
        postings += _bin(target_count, target, 2, 4, 1000, hash_base=target * 10)
    streams = [(target, f"media-{target}") for target in range(target_count)]
    streams.append((target_count, "media-query"))
    index = _build_index(tmp_path, streams, postings, name="many-targets.sqlite")
    try:
        probe = _ConnectionProbe(index.connection, max_parameters=4)
        result = candidates(_IndexProbe(probe), target_count, 1000, Cancellation())
        assert [mode["b_stream"] for mode in result] == list(range(target_count))
        assert probe.statements
    finally:
        index.close()


def test_candidates_executes_no_anchor_query_for_empty_targets(tmp_path):
    # stream_id=0 has no lower target: only the primary aggregation runs and
    # gets a constant (bucket, stream_id) pair, never an empty IN list.
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")],
                         _bin(1, 0, 2, 4, 1000), name="zero-stream.sqlite")
    try:
        probe = _ConnectionProbe(index.connection, max_parameters=4)
        assert candidates(_IndexProbe(probe), 0, 1000, Cancellation()) == []
        assert len(probe.statements) == 1
    finally:
        index.close()


def test_candidates_extracts_target_pairs_once_regardless_of_mode_count(tmp_path):
    # Same single target, but one case selects one mode and the other three
    # widely separated modes. The number of executed statements must not grow
    # with the number of selected modes (R-014).
    single_postings = _bin(1, 0, 2, 4, 1000)
    triple_postings = []
    for base, delta in enumerate([0, 10, 20]):
        triple_postings += _bin(1, 0, delta, 4, 1000, hash_base=base * 10)
    streams = [(0, "media-a"), (1, "media-b")]

    single = _build_index(tmp_path, streams, single_postings, name="single-mode.sqlite")
    try:
        single_probe = _ConnectionProbe(single.connection, max_parameters=4)
        single_result = candidates(_IndexProbe(single_probe), 1, 1000, Cancellation())
        single_count = len(single_probe.statements)
    finally:
        single.close()
    triple = _build_index(tmp_path, streams, triple_postings, name="triple-mode.sqlite")
    try:
        triple_probe = _ConnectionProbe(triple.connection, max_parameters=4)
        triple_result = candidates(_IndexProbe(triple_probe), 1, 1000, Cancellation())
        triple_count = len(triple_probe.statements)
    finally:
        triple.close()
    assert len(single_result) == 1
    assert [mode["offset_samples"] for mode in triple_result] == [460, 230, 0]
    assert single_count == triple_count == 2


# --- R-011: cancellation and progress-handler cleanup -----------------------

class _ProgressProbe:
    """Delegating connection wrapper recording set_progress_handler and SQL."""

    def __init__(self, connection):
        self._connection = connection
        self.handler_calls = []
        self.statements = []

    def execute(self, sql, parameters=()):
        self.statements.append(sql)
        return self._connection.execute(sql, parameters)

    def set_progress_handler(self, handler, interval):
        self.handler_calls.append((handler, interval))
        return self._connection.set_progress_handler(handler, interval)

    def __getattr__(self, name):
        return getattr(self._connection, name)


class _RecordingOnlyProbe(_ProgressProbe):
    """Records handler calls without installing them, isolating loop checks."""

    def set_progress_handler(self, handler, interval):
        self.handler_calls.append((handler, interval))
        return None


class _InterruptingConnection(_ProgressProbe):
    """Calls the installed progress handler before SQL like SQLite does."""

    def execute(self, sql, parameters=()):
        self.statements.append(sql)
        handler = next((handler for handler, _ in reversed(self.handler_calls)
                        if handler is not None), None)
        if handler is not None:
            try:
                interrupted = handler()
            except BaseException:
                # Python's sqlite3 converts handler exceptions into this error.
                raise sqlite3.OperationalError("interrupted")
            if interrupted:
                raise sqlite3.OperationalError("interrupted")
        return self._connection.execute(sql, parameters)


class _FailingConnection(_ProgressProbe):
    """Connection wrapper whose first SQL execution raises a given error."""

    def __init__(self, connection, error):
        super().__init__(connection)
        self._error = error
        self._failures = 1

    def execute(self, sql, parameters=()):
        if self._failures:
            self._failures -= 1
            raise self._error
        return super().execute(sql, parameters)


class _CheckCountingCancellation(Cancellation):
    """Sets the cancellation flag on exactly the N-th check() call."""

    def __init__(self, cancel_at):
        super().__init__()
        self.cancel_at = cancel_at
        self.checks = 0

    def check(self):
        self.checks += 1
        if self.checks >= self.cancel_at:
            super().cancel()
        super().check()


class _FileCancellingCancellation(Cancellation):
    """Creates the cancellation file on exactly the N-th check() call."""

    def __init__(self, path, cancel_at):
        super().__init__(path)
        self.cancel_at = cancel_at
        self.checks = 0

    def check(self):
        self.checks += 1
        if self.checks == self.cancel_at:
            self.path.write_text("cancel", encoding="utf-8")
        super().check()


class _FailingAfterFirstCheck:
    """Cancellation stub whose check() starts raising a non-cancellation error."""

    def __init__(self):
        self.checks = 0

    def check(self):
        self.checks += 1
        if self.checks > 1:
            raise RuntimeError("cancellation probe failed")


def _primary_cancel_index(tmp_path, name):
    # Three targets with support 4 each: the primary aggregation yields three
    # rows, so a cancellation on the first row check is deterministic.
    postings = []
    for target in range(3):
        postings += _bin(3, target, 2, 4, 1000, hash_base=target * 10)
    streams = [(0, "media-a"), (1, "media-b"), (2, "media-c"), (3, "media-d")]
    return _build_index(tmp_path, streams, postings, name=name)


@pytest.mark.parametrize("index_kind", ["empty", "nonempty"])
@pytest.mark.parametrize("cancel_kind", ["flag", "file"])
def test_candidates_detects_cancellation_before_call(tmp_path, index_kind, cancel_kind):
    if index_kind == "empty":
        index = _build_index(tmp_path, [], [], name="before-empty.sqlite")
        stream_id = 0
    else:
        index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")],
                             _bin(1, 0, 2, 4, 1000), name="before-full.sqlite")
        stream_id = 1
    path = tmp_path / "cancel.flag"
    if cancel_kind == "flag":
        cancel = Cancellation()
        cancel.cancel()
    else:
        path.write_text("cancel", encoding="utf-8")
        cancel = Cancellation(path)
    probe = _ProgressProbe(index.connection)
    try:
        with pytest.raises(Cancelled):
            candidates(_IndexProbe(probe), stream_id, 1000, cancel)
        # Nothing was executed and no progress handler was installed.
        assert probe.handler_calls == []
        assert probe.statements == []
        assert index.connection.execute("SELECT 1").fetchone() == (1,)
    finally:
        index.close()


@pytest.mark.parametrize("cancel_kind", ["flag", "file"])
def test_candidates_cancels_during_primary_aggregation(tmp_path, cancel_kind):
    index = _primary_cancel_index(tmp_path, "cancel-primary.sqlite")
    path = tmp_path / "cancel.flag"
    if cancel_kind == "flag":
        cancel = _CheckCountingCancellation(2)
    else:
        cancel = _FileCancellingCancellation(path, 2)
    probe = _ProgressProbe(index.connection)
    try:
        with pytest.raises(Cancelled):
            candidates(_IndexProbe(probe), 3, 1000, cancel)
        # Entry check (1) + first primary row (2): the aggregation query was the
        # only statement, no anchor recount ran and no partial result escaped.
        assert cancel.checks == 2
        assert len(probe.statements) == 1
        assert probe.handler_calls[0][0] is not None
        assert probe.handler_calls[-1] == (None, 0)
        assert index.connection.execute("SELECT COUNT(*) FROM postings").fetchone()[0] > 0
        # The same connection and a fresh cancellation still work afterwards.
        assert candidates(_IndexProbe(probe), 3, 1000, Cancellation()) != []
        assert probe.handler_calls[-1] == (None, 0)
    finally:
        index.close()


@pytest.mark.parametrize("cancel_kind", ["flag", "file"])
def test_candidates_cancels_during_pair_recount(tmp_path, cancel_kind):
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")],
                         _bin(1, 0, 2, 4, 1000), name="cancel-recount.sqlite")
    path = tmp_path / "cancel.flag"
    if cancel_kind == "flag":
        cancel = _CheckCountingCancellation(4)
    else:
        cancel = _FileCancellingCancellation(path, 4)
    probe = _ProgressProbe(index.connection)
    try:
        with pytest.raises(Cancelled):
            candidates(_IndexProbe(probe), 1, 1000, cancel)
        # Entry (1), primary row (2), target loop (3), first pair row (4).
        assert cancel.checks == 4
        assert len(probe.statements) == 2
        assert probe.handler_calls[0][0] is not None
        assert probe.handler_calls[-1] == (None, 0)
        assert index.connection.execute("SELECT COUNT(*) FROM postings").fetchone()[0] == 8
        assert candidates(_IndexProbe(probe), 1, 1000, Cancellation()) != []
        assert probe.handler_calls[-1] == (None, 0)
    finally:
        index.close()


def test_candidates_checks_cancellation_every_4096_recount_pairs(tmp_path):
    # 4100 pairs streamed by the recount query: check calls are entry (1),
    # primary row (2), target loop (3), recount row 0 (4) and recount row 4096
    # (5). Without a periodic in-loop check the cancellation would only fire
    # after the whole stream and the call would return a partial result.
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")],
                         _bin(1, 0, 2, 4100, 1000), name="recount-spacing.sqlite")
    probe = _RecordingOnlyProbe(index.connection)
    cancel = _CheckCountingCancellation(5)
    try:
        with pytest.raises(Cancelled):
            candidates(_IndexProbe(probe), 1, 1000, cancel)
        assert cancel.checks == 5
        assert len(probe.statements) == 2
        assert probe.handler_calls[-1] == (None, 0)
        assert candidates(_IndexProbe(probe), 1, 1000, Cancellation()) != []
    finally:
        index.close()


def test_candidates_clears_progress_handler_after_success_and_repeat(tmp_path):
    postings = _bin(1, 0, 2, 4, 1000)
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings,
                         name="handler-success.sqlite")
    probe = _ProgressProbe(index.connection)
    try:
        first = candidates(_IndexProbe(probe), 1, 1000, Cancellation())
        assert first
        assert any(handler is not None and interval > 0
                   for handler, interval in probe.handler_calls)
        assert probe.handler_calls[-1] == (None, 0)
        assert index.connection.execute(
            "SELECT hash, stream, t FROM postings ORDER BY rowid").fetchall()
        assert candidates(_IndexProbe(probe), 1, 1000, Cancellation()) == first
        assert probe.handler_calls[-1] == (None, 0)
    finally:
        index.close()


@pytest.mark.parametrize("error", [
    sqlite3.OperationalError("interrupted"),
    RuntimeError("unexpected SQL failure"),
], ids=["sqlite-interrupt", "foreign-error"])
def test_candidates_clears_progress_handler_after_sql_error(tmp_path, error):
    postings = _bin(1, 0, 2, 4, 1000)
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings,
                         name="handler-error.sqlite")
    probe = _FailingConnection(index.connection, error)
    try:
        with pytest.raises(type(error)) as raised:
            candidates(_IndexProbe(probe), 1, 1000, Cancellation())
        assert raised.value is error
        assert probe.handler_calls[0][0] is not None
        assert probe.handler_calls[-1] == (None, 0)
        # No handler is left behind and the connection answers plain SELECTs.
        assert index.connection.execute("SELECT 1").fetchone() == (1,)
        assert len(candidates(_IndexProbe(probe), 1, 1000, Cancellation())) == 1
        assert probe.handler_calls[-1] == (None, 0)
    finally:
        index.close()


def test_candidates_progress_handler_interrupts_only_on_cancellation(tmp_path):
    index = _build_index(tmp_path, [], [], name="handler-interrupt.sqlite")
    probe = _ProgressProbe(index.connection)
    cancel = Cancellation()
    try:
        assert candidates(_IndexProbe(probe), 0, 1000, cancel) == []
        handler = next(handler for handler, _ in probe.handler_calls if handler is not None)
        assert handler() == 0
        cancel.cancel()
        assert handler() == 1
    finally:
        index.close()


def test_candidates_progress_handler_does_not_mask_foreign_exceptions(tmp_path):
    index = _build_index(tmp_path, [], [], name="handler-foreign.sqlite")
    probe = _ProgressProbe(index.connection)
    # The entry check passes; a later check from the progress handler raises a
    # non-cancellation error, which must propagate instead of returning 1.
    assert candidates(_IndexProbe(probe), 0, 1000, _FailingAfterFirstCheck()) == []
    handler = next(handler for handler, _ in probe.handler_calls if handler is not None)
    with pytest.raises(RuntimeError, match="cancellation probe failed"):
        handler()
    assert probe.handler_calls[-1] == (None, 0)
    index.close()


def test_candidates_progress_handler_does_not_mask_foreign_sql_errors(tmp_path):
    # Simulates SQLite aborting the statement because the progress callback
    # asked for an interrupt: the original error from cancel.check() must win
    # over OperationalError("interrupted").
    postings = _bin(1, 0, 2, 4, 1000)
    index = _build_index(tmp_path, [(0, "media-a"), (1, "media-b")], postings,
                         name="handler-foreign-sql.sqlite")
    probe = _InterruptingConnection(index.connection)
    try:
        with pytest.raises(RuntimeError, match="cancellation probe failed"):
            candidates(_IndexProbe(probe), 1, 1000, _FailingAfterFirstCheck())
        assert probe.handler_calls[-1] == (None, 0)
        assert index.connection.execute("SELECT 1").fetchone() == (1,)
        assert candidates(_IndexProbe(probe), 1, 1000, Cancellation()) != []
        assert probe.handler_calls[-1] == (None, 0)
    finally:
        index.close()


def test_match_cancellation_file_during_matching_leaves_no_sync_map(tmp_path):
    from acoustic_sync.config import Config
    from acoustic_sync.contracts import atomic_json
    from acoustic_sync.matching.engine import match
    from tests.fixtures.audio import manifest_for, recording, write_wav

    rate = 22050
    paths = [tmp_path / "first.wav", tmp_path / "second.wav"]
    write_wav(paths[0], recording(2, rate=rate))
    write_wav(paths[1], recording(2, rate=rate, seed=6))
    manifest_path = tmp_path / "manifest.json"
    atomic_json(manifest_path, manifest_for(paths, rate=rate))
    cancel_file = tmp_path / "cancel.flag"
    sync_path = tmp_path / "sync.json"

    def progress(stage, completed, total, name):
        if stage == "matching":
            cancel_file.write_text("cancel", encoding="utf-8")

    with pytest.raises(Cancelled):
        match(manifest_path, sync_path,
              Config(workers=1, fingerprint_cache_enabled=False),
              Cancellation(cancel_file), progress)
    assert not sync_path.exists()
    assert not list(tmp_path.glob("fingerprints-*"))
    assert not list(tmp_path.glob("sync.json*"))
