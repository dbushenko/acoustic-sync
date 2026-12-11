"""Narrow the acoustic search to text-pair predictions (R-018, stage t07).

When stage 2 produced a ``text_matches`` artifact, the acoustic stage must not
search every source pair: only the pairs listed in the artifact are verified,
and candidate offsets are accepted only inside the predicted window
``(a_start_s - b_start_s) * sample_rate ± text_pad_seconds`` samples around the
text-implied offset. Text similarity never enters confidence (R-019); it only
bounds the search. With no text pairs (or ``asr_mode=off``) the full acoustic
search runs exactly as before, and with ``config.acoustic_fallback`` enabled
sources absent from the artifact keep the full search too.
"""


def pair_windows(text_pairs, sample_rate, pad_seconds):
    """Map record orientation ``(a_id, b_id)`` to inclusive offset windows.

    Keys follow the sync-map record orientation: for a record ``a_id=X,
    b_id=Y`` the text-implied offset is ``(text_start(X) - text_start(Y)) *
    sample_rate`` samples, where ``text_start`` is the pair's start time for
    that media. Each unordered pair contributes both orientations, centred at
    ``(a_start_s - b_start_s) * sample_rate`` and its negation, each widened
    by ``round(pad_seconds * sample_rate)`` samples on both sides. Self-pairs
    (forbidden by the artifact contract) are ignored.
    """
    pad = int(round(pad_seconds * sample_rate))
    windows = {}
    for pair in text_pairs:
        a_id, b_id = pair["a_id"], pair["b_id"]
        if a_id == b_id:
            continue
        centre = int(round((pair["a_start_s"] - pair["b_start_s"]) * sample_rate))
        for key, value in (((a_id, b_id), centre), ((b_id, a_id), -centre)):
            windows.setdefault(key, []).append((value - pad, value + pad))
    return windows


def narrow_hypotheses(hypotheses, references, windows, allow_unlisted):
    """Keep only hypotheses whose offset lies inside a predicted text window.

    ``allow_unlisted`` (the ``acoustic_fallback`` checkbox) additionally keeps
    hypotheses for source pairs absent from the artifact so they receive the
    full, un-narrowed search; otherwise only artifact pairs are searched.
    """
    kept = []
    for candidate in hypotheses:
        bounds = windows.get((references[candidate["a_stream"]]["media_id"],
                              references[candidate["b_stream"]]["media_id"]))
        if bounds is None:
            if allow_unlisted:
                kept.append(candidate)
            continue
        offset = candidate["offset_samples"]
        if any(lo <= offset <= hi for lo, hi in bounds):
            kept.append(candidate)
    return kept


def unconfirmed_rejections(text_pairs, matches, sample_rate):
    """R-020: one rejected record per text pair without acoustic confirmation.

    A text pair is confirmed when the acoustic stage produced any record for its
    source pair (accepted or rejected by the gates); only pairs with no record at
    all — no fingerprint overlap, or every hypothesis filtered out of the window —
    are rejected here, with ``accepted=false`` and a reason.
    """
    confirmed = set()
    for record in matches:
        confirmed.add((record["a_id"], record["b_id"]))
        confirmed.add((record["b_id"], record["a_id"]))
    rejections = []
    for pair in text_pairs:
        key = (pair["a_id"], pair["b_id"])
        if pair["a_id"] == pair["b_id"] or key in confirmed:
            continue
        centre = int(round((pair["a_start_s"] - pair["b_start_s"]) * sample_rate))
        rejections.append({"a_id": pair["a_id"], "b_id": pair["b_id"],
                           "a_stream": None, "b_stream": None,
                           "offset_samples": centre, "confidence": 0.0,
                           "accepted": False, "reason": "text_pair_not_confirmed_acoustically",
                           "evidence": {}, "offset_seconds": centre / sample_rate})
    return rejections
