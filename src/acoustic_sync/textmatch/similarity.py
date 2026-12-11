"""Similarity measure for stage-2 text pairs (R-013).

Metric choice (documented decision): weighted Dice coefficient over character
n-gram multisets of the normalized text (spaces included). Rationale:

- The spec allows either n-gram similarity or normalized edit distance and
  requires exactly one metric per run. Character n-grams are consistent with
  the inverted index used for candidate selection (R-014), robust to small
  ASR errors (an inserted/deleted character damages only n adjacent grams),
  deterministic and cheap: the same gram counts feed both the index and the
  exact score.
- Dice coefficient 2*|A n B| / (|A| + |B|) over multisets is symmetric,
  bounded in [0, 1] and equals exactly 1.0 for identical texts; it needs no
  threshold of its own. The acceptance gate is ``min_similarity`` from the
  config (default 0.8, validated in 0..1 by Config).

Degenerate cases, documented and tested:

- both texts normalize to the same string (including the empty string) -> 1.0
  ("identical texts give 1.0", R-013);
- both texts yield no comparable grams but differ (e.g. shorter than the
  n-gram size) -> 0.0: no evidence of similarity;
- one side empty -> 0.0.
"""
from collections import Counter

DEFAULT_NGRAM_SIZE = 3


def metric_name(ngram_size=DEFAULT_NGRAM_SIZE):
    """Stable metric identifier recorded with every pair and artifact (R-017)."""
    _validate_ngram_size(ngram_size)
    return f"char_ngram{ngram_size}"


def _validate_ngram_size(ngram_size):
    if type(ngram_size) is not int or ngram_size < 1:
        raise ValueError("ngram_size must be an integer >= 1")


def char_ngram_counts(text, ngram_size=DEFAULT_NGRAM_SIZE):
    """Multiset of character n-grams of the normalized ``text``.

    ``text`` must be an already-normalized string (see :func:`.normalize`);
    n-grams are taken over the raw character sequence including the spaces
    between words, so the measure is language-agnostic.
    """
    if type(text) is not str:
        raise ValueError("text must be a string")
    _validate_ngram_size(ngram_size)
    if len(text) < ngram_size:
        return Counter()
    return Counter(text[i:i + ngram_size] for i in range(len(text) - ngram_size + 1))


def similarity(text_a, text_b, ngram_size=DEFAULT_NGRAM_SIZE):
    """Weighted Dice similarity of two normalized texts, in [0, 1] (R-013).

    Deterministic: equal inputs always yield the same value; the same pair of
    texts gives the same result in either argument order.
    """
    counts_a = char_ngram_counts(text_a, ngram_size)
    counts_b = char_ngram_counts(text_b, ngram_size)
    if not counts_a and not counts_b:
        # No comparable content on either side.
        return 1.0 if text_a == text_b else 0.0
    if not counts_a or not counts_b:
        return 0.0
    shared = sum((counts_a & counts_b).values())
    total = sum(counts_a.values()) + sum(counts_b.values())
    return 2.0 * shared / total
