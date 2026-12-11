"""Inverted n-gram index for bounded candidate selection (R-014).

Stage 2 must not compare every window against every window of every other
source. The index maps each character n-gram to the windows (keys) that
contain it; for a query window only windows from *other* sources sharing at
least one n-gram become candidates. The caller bounds the number of candidates
per window (``limit``), so the number of exact similarity evaluations grows
linearly in the number of windows for realistic texts, not quadratically.

Ranking of candidates uses the multiset overlap ``sum(min(count_query,
count_candidate))`` over shared grams, with a deterministic tie-break on the
caller-provided key, so repeated queries over the same index return the same
order. A posting list longer than the configured cap stops accepting keys
(same bounded-index precedent as the acoustic matcher, which ignores hashes
with more than 100 postings): ultra-common grams cannot be ranked reliably
anyway, and recall for such pathological texts is not guaranteed — an
inherent limit of any bounded-candidate search.

Two bounds trade recall for work. ``max_postings`` caps posting lists (a
truncated list can hide candidates that share ultra-common grams); ``limit``
caps candidates per query. Setting both to ``None`` makes the candidate stage
complete: every cross-source window sharing at least one gram becomes a
candidate, so any pair whose exact similarity reaches the caller's threshold
is found — at the cost of quadratic work on duplicate-heavy corpora.
"""
from collections import Counter, defaultdict

from .similarity import DEFAULT_NGRAM_SIZE, _validate_ngram_size

MAX_POSTINGS_PER_NGRAM = 100


def _gram_counts(text, ngram_size):
    return Counter(text[i:i + ngram_size] for i in range(max(0, len(text) - ngram_size + 1)))


class NgramIndex:
    """Inverted index from character n-grams to entry keys, grouped by source.

    Keys are opaque but must be mutually comparable (they are used for the
    deterministic tie-break); :mod:`acoustic_sync.textmatch.pairs` uses
    ``(media_id, index)`` tuples.
    """

    def __init__(self, ngram_size=DEFAULT_NGRAM_SIZE,
                 max_postings=MAX_POSTINGS_PER_NGRAM):
        _validate_ngram_size(ngram_size)
        if max_postings is not None and (type(max_postings) is not int
                                         or max_postings < 1):
            raise ValueError("max_postings must be None or an integer >= 1")
        self._ngram_size = ngram_size
        self._max_postings = max_postings
        self._entries = 0
        self._counts = {}            # key -> Counter of grams
        self._source_of = {}         # key -> source
        self._postings = defaultdict(list)  # gram -> [key, ...] (capped)
        self._ignored_gram_count = 0

    @property
    def ngram_size(self):
        return self._ngram_size

    @property
    def entry_count(self):
        """Number of indexed entries."""
        return self._entries

    @property
    def ignored_gram_count(self):
        """Number of gram occurrences dropped by the posting-list cap (diagnostic)."""
        return self._ignored_gram_count

    def add(self, source, key, text):
        """Index one entry: its ``source``, a comparable ``key`` and normalized ``text``."""
        if type(source) is not str or not source:
            raise ValueError("source must be a non-empty string")
        if type(text) is not str:
            raise ValueError("text must be a string")
        if key in self._source_of:
            raise ValueError(f"duplicate entry key: {key!r}")
        counts = _gram_counts(text, self._ngram_size)
        self._counts[key] = counts
        self._source_of[key] = source
        for gram in counts:
            postings = self._postings[gram]
            if self._max_postings is None or len(postings) < self._max_postings:
                postings.append(key)
            else:
                self._ignored_gram_count += 1
        self._entries += 1

    def scored_candidates(self, source, text, limit):
        """(key, overlap) pairs for up to ``limit`` candidate windows.

        ``overlap`` is the multiset overlap ``sum(min(count_query,
        count_candidate))`` over shared grams — the exact quantity the Dice
        coefficient is built from, so callers that need the score can derive
        ``2 * overlap / (total_query + total_candidate)`` without recomputing
        gram counts. ``limit=None`` returns every cross-source candidate in
        insertion order (deterministic for a deterministic index build); an
        integer ``limit`` returns the top-ranked ones, ordered by overlap
        descending with a deterministic tie-break on the key.
        """
        if limit is not None and (type(limit) is not int or limit < 0):
            raise ValueError("limit must be None or a non-negative integer")
        if limit == 0:
            return []
        if type(text) is not str:
            raise ValueError("text must be a string")
        query = _gram_counts(text, self._ngram_size)
        scores = Counter()
        for gram, qcount in query.items():
            for key in self._postings.get(gram, ()):
                if self._source_of[key] == source:
                    continue  # only cross-source pairs (R-017: a_id != b_id)
                scores[key] += min(qcount, self._counts[key][gram])
        if not scores:
            return []
        if limit is None:
            return list(scores.items())
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        return ranked[:limit]

    def candidates(self, source, text, limit):
        """Keys of up to ``limit`` candidate windows from *other* sources.

        Candidates are ranked by shared-gram overlap (descending) with a
        deterministic tie-break on the key, so repeated queries over the same
        index return the same order. ``limit`` must be ``None`` (every
        candidate, insertion order) or a non-negative integer; ``limit=0``
        yields no candidates (and therefore no comparisons).
        """
        return [key for key, _ in self.scored_candidates(source, text, limit)]
