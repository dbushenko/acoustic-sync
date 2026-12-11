"""Text normalization for stage-2 fuzzy comparison (R-009, R-011).

Canonicalization pipeline, identical in spirit for both languages:
NFKC -> casefold -> ё/е unification -> punctuation/separator removal ->
whitespace collapsing -> stop-word filtering (per-language sets applied to
the declared source language, R-009). The function is deterministic and
idempotent: normalizing an already-normalized text changes nothing.
"""
from dataclasses import dataclass
import logging
import unicodedata

from ..asr.base import KNOWN_LANGUAGES

log = logging.getLogger("acoustic_sync.textmatch")

# Two independent stop-word sets (R-011), applied by the declared source
# language. Curated defaults; kept small and reviewable on purpose.
STOPWORDS = {
    "ru": frozenset("""
        и в во не что он на я с со как а то все она так его но да ты к у же вы
        по один они мы меня ее ней если уже для нет из или был чтобы еще когда
        этот тот себя свой весь там потом это бы нигде ничего кого кому кем
        мне нас нас ним ними себе своих своим своими было была были будет
    """.split()),
    "en": frozenset("""
        the a an and or but of to in on at for with is are was were be been being
        it its this that these those as from by do does did have has had i you he
        she we they me him her us them my your his our their not no so if then
        than there here when where what which who whom how why all any both each
        few more most other some such nor only own same too very can will just
        should now
    """.split()),
}


@dataclass(frozen=True)
class NormalizedText:
    """Result of normalization: the canonical text and its token sequence."""
    text: str
    tokens: tuple


def stopwords_for(lang):
    """Stop-word set for ``lang``; anything other than ru/en uses the en set
    with a warning (R-009: unexpected languages are accepted, not rejected)."""
    if lang not in STOPWORDS:
        log.warning("Unknown normalization language %r (expected ru or en); using en rules", lang)
        return STOPWORDS["en"]
    return STOPWORDS[lang]


def normalize(text, lang):
    """Canonicalize ``text`` for comparison and return text + token sequence.

    Deterministic and idempotent (R-011): ``normalize(normalize(t).text, lang)``
    yields the same result. Non-string input is rejected.
    """
    if type(text) is not str:
        raise ValueError("text must be a string")
    stops = stopwords_for(lang)
    # NFKC folds compatibility forms (fullwidth, ligatures...), casefold gives
    # a robust locale-independent lowercase, then ё/е unify to one letter.
    folded = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    tokens = []
    for char in folded:
        category = unicodedata.category(char)
        # Keep letters and digits (and their marks); every punctuation mark,
        # separator, symbol or control character becomes a whitespace break.
        if category[0] in ("L", "N", "M"):
            tokens.append(char)
        else:
            tokens.append(" ")
    words = []
    for word in "".join(tokens).split():
        if word not in stops:
            words.append(word)
    return NormalizedText(" ".join(words), tuple(words))