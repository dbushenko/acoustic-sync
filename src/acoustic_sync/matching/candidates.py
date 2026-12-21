"""Offset voting through indexed hash joins, with bounded per-pair hypotheses."""
import heapq
import sqlite3
from acoustic_sync.runtime import Cancellation, Cancelled


def _select_modes(stream_id, target, heap, bucket, sample_rate):
    """Pick up to three separated modes of one target (R-003/R-004)."""
    modes = []
    for support, delta, first, last in sorted(heap, reverse=True):
        offset = delta * bucket
        if any(abs(offset - mode["offset_samples"]) < sample_rate * 0.15 for mode in modes):
            continue
        modes.append({"a_stream": stream_id, "b_stream": target, "offset_samples": offset,
                      "support": support, "span_seconds": (last-first)/sample_rate,
                      "anchor_first": first, "anchor_last": last})
        if len(modes) == 3:
            break
    return modes


def _recount_anchors(connection, stream_id, target, modes, bucket, cancel):
    """Stream the target's R-002 pairs once and collect every mode's anchors (R-005).

    The SQL keeps a fixed parameter list (current stream and one target); rows
    are iterated instead of materialised, so memory is bounded by the anchor
    sets of the current target and released when the call returns.
    """
    query = """
        SELECT q.t, p.t
        FROM postings q JOIN stats s ON s.hash=q.hash
        JOIN postings p ON p.hash=q.hash
        JOIN streams a ON a.id=q.stream JOIN streams b ON b.id=p.stream
        WHERE q.stream=? AND p.stream=? AND p.stream<q.stream
          AND a.media_id<>b.media_id AND s.n<=100
    """
    anchors = [set() for _ in modes]
    for checked, (qt, pt) in enumerate(connection.execute(query, (stream_id, target))):
        if not checked % 4096:
            cancel.check()
        difference = qt - pt
        for index, mode in enumerate(modes):
            if abs(difference - mode["offset_samples"]) <= 2 * bucket:
                anchors[index].add(qt)
    return anchors


def candidates(index, stream_id: int, sample_rate: int, cancel: Cancellation):
    # A cancellation raised before the call must be visible even when the index
    # is empty or the query would return immediately (R-011).
    cancel.check()
    connection = index.connection
    bucket = max(1, round(0.02322 * sample_rate))
    # Interrupt long SQLite operations when a UI/CLI cancellation arrives. Only
    # Cancelled is turned into an SQLite interrupt; any other error raised by
    # cancel.check() is remembered and re-raised so SQLite's interrupt error
    # cannot mask it.
    handler_error = None

    def interrupt():
        nonlocal handler_error
        try:
            cancel.check()
        except Cancelled:
            return 1
        except BaseException as error:
            handler_error = error
            raise
        return 0
    query = """
        SELECT p.stream, CAST(ROUND((q.t-p.t)*1.0/?) AS INTEGER) AS delta,
               COUNT(DISTINCT q.t) AS support, MIN(q.t), MAX(q.t)
        FROM postings q JOIN stats s ON s.hash=q.hash
        JOIN postings p ON p.hash=q.hash
        JOIN streams a ON a.id=q.stream JOIN streams b ON b.id=p.stream
        WHERE q.stream=? AND p.stream<q.stream AND a.media_id<>b.media_id AND s.n<=100
        GROUP BY p.stream, delta HAVING support>=4
    """
    best = {}
    result = []
    try:
        connection.set_progress_handler(interrupt, 10000)
        try:
            for target, delta, support, first, last in connection.execute(query, (bucket, stream_id)):
                cancel.check()
                heap = best.setdefault(target, [])
                item = (support, delta, first, last)
                if len(heap) < 24:
                    heapq.heappush(heap, item)
                elif item > heap[0]:
                    heapq.heapreplace(heap, item)
            # One pair extraction per surviving target feeds all of its modes
            # (R-014); the per-mode recount used to repeat the full hash join.
            for target in sorted(best):
                cancel.check()
                modes = _select_modes(stream_id, target, best[target], bucket, sample_rate)
                # Release the target's bins before streaming its pairs; only the
                # anchor sets of the current target stay live.
                del best[target]
                for mode, anchors in zip(modes, _recount_anchors(
                        connection, stream_id, target, modes, bucket, cancel)):
                    # Recount unique anchors across neighbouring quantization bins.
                    # A true offset near a bin boundary must not lose half its evidence.
                    if anchors:
                        ordered = sorted(anchors)
                        mode["support"] = len(ordered)
                        mode["span_seconds"] = (ordered[-1]-ordered[0])/sample_rate
                        # Cap verification work independently of recording duration.
                        count = min(15, len(ordered))
                        mode["anchor_positions"] = [
                            ordered[round(i*(len(ordered)-1)/max(1, count-1))] for i in range(count)]
                for mode in modes:
                    mode["alternative_support"] = max(
                        (other["support"] for other in modes if other is not mode), default=0)
                    result.append(mode)
        except sqlite3.OperationalError:
            if handler_error is not None:
                raise handler_error
            raise
    finally:
        connection.set_progress_handler(None, 0)
    return result
