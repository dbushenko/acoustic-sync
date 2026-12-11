"""Stage-2 text matching: normalization (R-011), windowing (R-012),
similarity (R-013), inverted index (R-014), pairs (R-016/R-017) and the
``text_matches`` artifact boundary with parameter-keyed reuse (R-017/R-022)."""
from .artifact import (SourceTranscript, load_text_matches, parameters_from_config,
                       reuse_key, save_text_matches, source_input_hash,
                       stage2_document, stage2_parameters, stage2_run)
from .index import MAX_POSTINGS_PER_NGRAM, NgramIndex
from .pairs import MatchResult, MatchStats, TextPair, WindowedText, find_text_pairs
from .similarity import DEFAULT_NGRAM_SIZE, char_ngram_counts, metric_name, similarity
from .normalize import KNOWN_LANGUAGES, NormalizedText, normalize, stopwords_for
from .windows import Window, build_windows

__all__ = ["DEFAULT_NGRAM_SIZE", "KNOWN_LANGUAGES", "MAX_POSTINGS_PER_NGRAM",
           "MatchResult", "MatchStats", "NgramIndex", "NormalizedText", "SourceTranscript",
           "TextPair", "Window", "WindowedText", "build_windows", "char_ngram_counts",
           "find_text_pairs", "load_text_matches", "metric_name", "normalize",
           "parameters_from_config", "reuse_key", "save_text_matches",
           "similarity", "source_input_hash", "stage2_document", "stage2_parameters",
           "stage2_run", "stopwords_for"]
