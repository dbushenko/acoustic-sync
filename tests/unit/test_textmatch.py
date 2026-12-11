"""Stage-2 text matching: normalization (R-011), windowing (R-012),
similarity (R-013), inverted index (R-014), pairs (R-016/R-017)."""
import logging

import pytest

from acoustic_sync.asr.fake import FakeTranscriber
from acoustic_sync.config import Config
from acoustic_sync.textmatch import (DEFAULT_NGRAM_SIZE, MAX_POSTINGS_PER_NGRAM,
                                     NormalizedText, NgramIndex, TextPair, Window,
                                     WindowedText, build_windows, char_ngram_counts,
                                     find_text_pairs, metric_name, normalize,
                                     similarity, stopwords_for)


def segments_of(count, seconds=1.0):
    return FakeTranscriber(segment_count=count, segment_seconds=seconds).transcribe("x").segments


# --- normalize: case, ё/е, punctuation, quotes -----------------------------

@pytest.mark.parametrize("lang,text,expected", [
    ("ru", "ПРИВЕТ МИР", "привет мир"),
    ("en", "HELLO WORLD", "hello world"),
    ("ru", "МЁД ВЕЧЁР", "мед вечер"),          # ё -> е
    ("en", "ЁЖ", "еж"),                          # ё/е unify under any language
])
def test_normalize_lowercases_and_unifies_yo(lang, text, expected):
    assert normalize(text, lang).text == expected


def test_normalize_en_is_casefolded():
    assert normalize("Straße", "en").text == "strasse"  # casefold: ß -> ss


@pytest.mark.parametrize("lang,expected", [("ru", ("привет", "мир", "тест")),
                                           ("en", ("привет", "мир", "тест"))])
def test_normalize_strips_punctuation_quotes_and_collapses_spaces(lang, expected):
    result = normalize("  «привет»,  \"мир\"! -- ...  тест??  ", lang)
    assert result.text == " ".join(result.tokens)
    assert result.tokens == expected


def test_normalize_en_apostrophe_becomes_separator():
    result = normalize("Don't", "en")
    assert result.tokens == ("don", "t")


def test_normalize_unicode_nfkc_and_symbols():
    result = normalize("ＨＥＬＬＯ ★ WORLD", "en")
    assert result.tokens == ("hello", "world")


# --- normalize: stop-words ------------------------------------------------

def test_normalize_ru_stopwords_removed():
    assert normalize("и не что это?", "ru").text == ""


def test_normalize_en_stopwords_removed():
    assert normalize("the and of it", "en").text == ""


def test_normalize_stopword_sets_are_language_specific():
    # "the" is not an ru stop word, so under ru rules it survives.
    assert normalize("the", "ru").tokens == ("the",)
    # but under en rules it is removed.
    assert normalize("the", "en").tokens == ()


def test_stopwords_for_unknown_language_falls_back_to_en_with_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="acoustic_sync.textmatch"):
        stops = stopwords_for("de")
    assert stops == stopwords_for("en")
    assert any("de" in record.getMessage() for record in caplog.records)


# --- normalize: edge cases -------------------------------------------------

@pytest.mark.parametrize("lang", ["ru", "en"])
@pytest.mark.parametrize("text", ["", "   ", "\t\n", "...", "«»"])
def test_normalize_empty_or_punctuation_only(lang, text):
    result = normalize(text, lang)
    assert result.text == ""
    assert result.tokens == ()


@pytest.mark.parametrize("lang", ["ru", "en"])
@pytest.mark.parametrize("text", ["Привет, мир! Как дела?", "Текст с «кавычками» и - тире.",
                                  "mixed ЁЖ text 123", "a   b\t\nc"])
def test_normalize_is_idempotent(lang, text):
    first = normalize(text, lang)
    second = normalize(first.text, lang)
    assert first == second


@pytest.mark.parametrize("bad", [None, 5, b"bytes", ["x"]])
def test_normalize_rejects_non_string(bad):
    with pytest.raises(ValueError):
        normalize(bad, "ru")


def test_normalize_returns_normalized_text_dataclass():
    result = normalize("Привет", "ru")
    assert isinstance(result, NormalizedText)
    assert result.text == "привет"
    assert result.tokens == ("привет",)


# --- windows: basics ---------------------------------------------------------

def test_windows_empty_transcript():
    assert build_windows([], "media", 10.0, 2.0) == []


def test_windows_single_segment_covers_it():
    windows = build_windows(segments_of(1, 3.0), "media", 10.0, 2.0)
    assert len(windows) == 1
    window = windows[0]
    assert isinstance(window, Window)
    assert (window.media_id, window.index) == ("media", 0)
    assert (window.start_s, window.end_s) == (0.0, 3.0)


def test_windows_bounds_snap_to_segment_boundaries():
    segments = segments_of(5, 1.0)
    boundaries = {0.0, 1.0, 2.0, 3.0, 4.0, 5.0}
    windows = build_windows(segments, "media", 2.0, 0.5)
    assert windows
    for window in windows:
        assert window.start_s in boundaries
        assert window.end_s in boundaries
    assert [w.index for w in windows] == list(range(len(windows)))
    assert all(w.media_id == "media" for w in windows)


def test_windows_have_approximate_length_and_overlap():
    windows = build_windows(segments_of(10, 1.0), "media", 2.0, 0.5)
    # Interior windows reach the configured length; the trailing window ends
    # at the last segment boundary and may be shorter (≈ заданной, R-012).
    for window in windows[:-1]:
        assert window.end_s - window.start_s >= 2.0 - 1e-9
    assert windows[-1].end_s == 10.0 and windows[-1].start_s >= 8.0
    for previous, following in zip(windows, windows[1:]):
        assert previous.end_s - following.start_s >= 0.5 - 1e-9  # overlap honoured


def test_windows_cover_transcript_without_gaps():
    segments = segments_of(8, 1.5)
    windows = build_windows(segments, "media", 4.0, 1.0)
    assert windows
    assert windows[0].start_s == 0.0
    assert windows[-1].end_s == 12.0
    for previous, following in zip(windows, windows[1:]):
        assert following.start_s <= previous.end_s  # no gap between windows


def test_windows_zero_overlap_tiles_without_overlap():
    windows = build_windows(segments_of(5, 1.0), "media", 2.0, 0.0)
    assert [(w.start_s, w.end_s) for w in windows] == [(0.0, 2.0), (2.0, 4.0), (4.0, 5.0)]


@pytest.mark.parametrize("window,overlap", [
    (0.0, 0.5), (-1.0, 0.5), (float("nan"), 0.5), (float("inf"), 0.5), (True, 0.5),
    (2.0, -0.5), (2.0, 2.0), (2.0, 3.0), (2.0, float("nan")), (2.0, True),
])
def test_windows_reject_invalid_parameters(window, overlap):
    with pytest.raises(ValueError):
        build_windows(segments_of(2, 1.0), "media", window, overlap)


def test_windows_reject_invalid_media_id():
    with pytest.raises(ValueError):
        build_windows(segments_of(1, 1.0), "", 10.0)


def test_windows_reject_invalid_segment_times():
    from acoustic_sync.asr.base import Segment
    with pytest.raises(ValueError):
        build_windows([Segment(-1.0, 1.0, "x")], "media", 10.0)
    with pytest.raises(ValueError):
        build_windows([Segment(2.0, 1.0, "x")], "media", 10.0)


# --- config integration --------------------------------------------------------

def test_config_window_defaults_match_plan():
    config = Config()
    assert config.text_window_seconds == 10.0
    assert config.text_overlap_seconds == 2.0


@pytest.mark.parametrize("field,value", [
    ("text_window_seconds", 0.0), ("text_window_seconds", -1.0),
    ("text_window_seconds", float("nan")), ("text_window_seconds", True),
    ("text_overlap_seconds", -1.0), ("text_overlap_seconds", 10.0),
    ("text_overlap_seconds", float("inf")), ("text_overlap_seconds", True),
])
def test_config_rejects_invalid_window_fields(field, value):
    with pytest.raises(ValueError):
        Config(**{field: value})

# --- similarity (R-013): metric, bounds, validation ----------------------------

def test_similarity_identical_is_exactly_one():
    text = normalize("Привет, мир! Как дела?", "ru").text
    assert similarity(text, text) == 1.0
    assert similarity("hello world", "hello world") == 1.0


def test_similarity_is_symmetric_and_deterministic():
    a = normalize("привет мир", "ru").text
    b = normalize("привет мирк", "ru").text
    first = similarity(a, b)
    assert similarity(b, a) == first
    assert [similarity(a, b) for _ in range(5)] == [first] * 5


def test_similarity_empty_cases():
    assert similarity("", "") == 1.0        # identical degenerate texts
    assert similarity("", "привет") == 0.0  # one side has no content
    assert similarity("ab", "cd") == 0.0    # both shorter than the n-gram size


def test_similarity_different_languages_below_threshold():
    ru = normalize("привет как дела", "ru").text
    en = normalize("hello how are you", "en").text
    assert similarity(ru, en) < 0.8


def test_similarity_different_texts_below_threshold():
    a = normalize("привет мир", "ru").text
    b = normalize("совершенно другой текст", "ru").text
    assert 0.0 <= similarity(a, b) < 0.8


def test_similarity_partial_overlap_between_bounds():
    a = normalize("привет мир как дела", "ru").text
    b = normalize("привет мир", "ru").text
    assert 0.0 < similarity(a, b) < 1.0


def test_similarity_validation():
    with pytest.raises(ValueError):
        similarity(None, "x")
    with pytest.raises(ValueError):
        similarity("x", 5)
    for bad_n in (0, -1, True, 2.5, "3"):
        with pytest.raises(ValueError):
            similarity("abcd", "abce", bad_n)


def test_char_ngram_counts():
    assert dict(char_ngram_counts("abcd", 2)) == {"ab": 1, "bc": 1, "cd": 1}
    assert dict(char_ngram_counts("ab", 3)) == {}
    assert dict(char_ngram_counts("", 3)) == {}


def test_metric_name_reflects_ngram_size():
    assert metric_name(3) == "char_ngram3"
    assert metric_name(DEFAULT_NGRAM_SIZE) == "char_ngram3"
    with pytest.raises(ValueError):
        metric_name(0)


# --- inverted index (R-014): candidates, limits, determinism -------------------

def _index_of(*items):
    index = NgramIndex(3)
    for source, key, text in items:
        index.add(source, key, text)
    return index


def test_index_candidates_are_cross_source_only():
    index = _index_of(("a", ("a", 0), "привет мир"),
                      ("b", ("b", 0), "привет мир"),
                      ("a", ("a", 1), "другой текст"))
    candidates = index.candidates("a", "привет мир", 10)
    assert ("b", 0) in candidates
    assert all(key[0] == "b" for key in candidates)  # same source excluded


def test_index_ranks_by_overlap_and_respects_limit():
    index = _index_of(("a", ("a", 0), "target text"),
                      ("b", ("b", 0), "target text"),   # identical: best overlap
                      ("c", ("c", 0), "targat text"))   # one character off
    assert index.candidates("a", "target text", 1) == [("b", 0)]
    assert index.candidates("a", "target text", 10) == [("b", 0), ("c", 0)]


def test_index_limit_zero_and_empty_text():
    index = _index_of(("a", ("a", 0), "x"), ("b", ("b", 0), "x"))
    assert index.candidates("a", "x", 0) == []
    empty = _index_of(("a", ("a", 0), ""), ("b", ("b", 0), ""))
    assert empty.candidates("a", "", 10) == []


def test_index_is_deterministic():
    index = _index_of(("a", ("a", 0), "привет мир"),
                      ("b", ("b", 0), "привет мир"),
                      ("c", ("c", 0), "привет мирк"))
    first = index.candidates("a", "привет мир", 10)
    assert index.candidates("a", "привет мир", 10) == first


def test_index_rejects_invalid_input():
    index = NgramIndex(3)
    with pytest.raises(ValueError):
        index.add("", ("a", 0), "x")
    with pytest.raises(ValueError):
        index.add("a", ("a", 0), None)
    with pytest.raises(ValueError):
        index.candidates("a", "x", -1)
    with pytest.raises(ValueError):
        index.candidates("a", "x", True)
    with pytest.raises(ValueError):
        NgramIndex(0)


def test_index_posting_list_overflow_does_not_crash():
    # F-01 regression: more than MAX_POSTINGS_PER_NGRAM entries sharing one gram
    # overflow the posting list; before the fix this raised AttributeError
    # (typo'd counter name) and crashed the whole find_text_pairs run.
    index = NgramIndex(3)
    text = normalize("одинаковый текст для всех источников", "ru").text
    total = MAX_POSTINGS_PER_NGRAM + 20
    for i in range(total):
        index.add(f"src{i:04d}", (f"src{i:04d}", 0), text)
    assert index.entry_count == total
    assert index.ignored_gram_count > 0  # cap engaged, counter tracked correctly
    candidates = index.candidates("src0000", text, 10)  # must not raise
    assert len(candidates) <= 10
    assert all(key[0] != "src0000" for key in candidates)


def test_find_pairs_posting_overflow_scenario_does_not_crash():
    # End-to-end repro class of F-01: 50 sources × 10 windows of the same text,
    # so frequent trigrams exceed the posting-list cap; previously crashed.
    text = normalize("привет мир как дела", "ru").text
    entries = []
    for i in range(50):
        entries.extend(windowed(f"src{i:02d}", 10, text))
    result = find_text_pairs(entries, 0.8, 5)
    assert result.stats.window_count == 500
    assert result.pairs
    for pair in result.pairs:
        assert pair.a_id != pair.b_id
        assert pair.similarity == 1.0


# --- find_text_pairs (R-016/R-017): pairs, merging, capping, order ------------

def windowed(media_id, count, text, start=0.0, span=10.0):
    return [WindowedText(media_id, start + i * span, start + (i + 1) * span, text)
            for i in range(count)]


def test_find_pairs_identical_texts_cross_sources():
    text = normalize("привет мир как дела", "ru").text
    result = find_text_pairs(windowed("s1", 2, text) + windowed("s2", 2, text), 0.8, 5)
    assert result.stats.window_count == 4
    assert result.pairs
    for pair in result.pairs:
        assert pair.a_id != pair.b_id
        assert pair.similarity == 1.0
        assert pair.metric == "char_ngram3"
        assert pair.a_id <= pair.b_id  # canonical orientation


def test_find_pairs_single_source_and_empty_input():
    text = normalize("привет", "ru").text
    assert find_text_pairs(windowed("s1", 3, text), 0.8, 5).pairs == ()
    empty = find_text_pairs([], 0.8, 5)
    assert empty.pairs == ()
    assert (empty.stats.window_count, empty.stats.comparison_count,
            empty.stats.pair_count) == (0, 0, 0)


def test_find_pairs_different_texts_below_threshold():
    a = normalize("привет мир", "ru").text
    b = normalize("совершенно другой текст", "ru").text
    assert find_text_pairs(windowed("s1", 1, a) + windowed("s2", 1, b), 0.8, 5).pairs == ()


def test_find_pairs_threshold_is_monotonic():
    text_a = normalize("привет мир как дела", "ru").text
    text_b = normalize("привет мир", "ru").text
    entries = windowed("s1", 2, text_a) + windowed("s2", 1, text_b)
    counts = [len(find_text_pairs(entries, threshold, 100).pairs)
              for threshold in (0.0, 0.3, 0.6, 0.7, 0.9, 1.0)]
    assert counts == sorted(counts, reverse=True)
    assert counts[0] >= 1


def test_find_pairs_caps_per_source():
    text = normalize("привет мир как дела", "ru").text
    entries = windowed("s1", 5, text) + windowed("s2", 1, text)
    result = find_text_pairs(entries, 0.8, 2)
    per_source = {}
    for pair in result.pairs:
        per_source[pair.a_id] = per_source.get(pair.a_id, 0) + 1
        per_source[pair.b_id] = per_source.get(pair.b_id, 0) + 1
    assert all(count <= 2 for count in per_source.values())
    assert len(result.pairs) <= 2


def test_find_pairs_merges_overlapping_windows():
    text = normalize("привет мир как дела", "ru").text
    entries = [WindowedText("s1", 0.0, 10.0, text),
               WindowedText("s1", 8.0, 18.0, text),
               WindowedText("s2", 0.0, 10.0, text)]
    result = find_text_pairs(entries, 0.8, 5)
    assert len(result.pairs) == 1
    pair = result.pairs[0]
    assert (pair.a_start_s, pair.a_end_s) == (0.0, 18.0)  # [min, max] rule
    assert (pair.b_start_s, pair.b_end_s) == (0.0, 10.0)
    assert pair.similarity == 1.0


def test_find_pairs_merges_via_shared_b_window():
    # R-016 merges windows of one source of a pair: here the two A windows only
    # touch, but they share the identical B window, so the B-side overlap merges
    # them (documented behaviour, pinned by this test).
    text = normalize("привет мир как дела", "ru").text
    entries = [WindowedText("s1", 0.0, 10.0, text),
               WindowedText("s1", 10.0, 20.0, text),
               WindowedText("s2", 0.0, 10.0, text)]
    result = find_text_pairs(entries, 0.8, 5)
    assert len(result.pairs) == 1
    assert (result.pairs[0].a_start_s, result.pairs[0].a_end_s) == (0.0, 20.0)


def test_find_pairs_touching_windows_of_both_sides_merge_to_one():
    # Fully tiled zero-overlap windowing on both sides collapses into a single
    # prediction (deterministic consequence of the either-side merge rule).
    text = normalize("привет мир как дела", "ru").text
    entries = windowed("s1", 2, text) + windowed("s2", 2, text)
    result = find_text_pairs(entries, 0.8, 5)
    assert len(result.pairs) == 1
    assert (result.pairs[0].a_start_s, result.pairs[0].a_end_s) == (0.0, 20.0)
    assert (result.pairs[0].b_start_s, result.pairs[0].b_end_s) == (0.0, 20.0)


def test_find_pairs_sorted_by_similarity_then_tiebreaks():
    text_full = normalize("привет мир как дела", "ru").text
    text_part = normalize("привет мир", "ru").text
    entries = (windowed("s_a", 1, text_full) + windowed("s_b", 1, text_full)
               + windowed("s_c", 1, text_part))
    result = find_text_pairs(entries, 0.5, 5)
    scores = [pair.similarity for pair in result.pairs]
    assert scores == sorted(scores, reverse=True)
    # F-04: exact total order pinned (similarity desc, then a_start, a_end,
    # b_id, b_start, b_end, a_id). Here the two equal-similarity pairs
    # ("s_a","s_c") and ("s_b","s_c") resolve strictly by a_id.
    assert [(p.a_id, p.b_id) for p in result.pairs] == [
        ("s_a", "s_b"), ("s_a", "s_c"), ("s_b", "s_c")]


def test_find_pairs_input_order_does_not_matter():
    text = normalize("привет мир", "ru").text
    entries = windowed("s1", 2, text) + windowed("s2", 1, text)
    first = find_text_pairs(entries, 0.8, 5)
    second = find_text_pairs(list(reversed(entries)), 0.8, 5)
    assert first.pairs == second.pairs


def test_find_pairs_comparisons_are_bounded():
    text = normalize("привет мир как дела", "ru").text
    entries = windowed("s1", 10, text) + windowed("s2", 10, text)
    result = find_text_pairs(entries, 0.8, 100, candidate_limit=2)
    assert result.stats.comparison_count <= 20 * 2  # windows * candidate_limit


def test_find_pairs_rejects_invalid_parameters():
    entries = windowed("s1", 1, "x")
    for bad_threshold in (-0.1, 1.1, float("nan"), float("inf"), True, "0.8"):
        with pytest.raises(ValueError):
            find_text_pairs(entries, bad_threshold, 5)
    for bad_cap in (0, -1, True, 2.5):
        with pytest.raises(ValueError):
            find_text_pairs(entries, 0.8, bad_cap)
    with pytest.raises(ValueError):
        find_text_pairs(entries, 0.8, 5, candidate_limit=-1)
    with pytest.raises(ValueError):
        find_text_pairs(entries, 0.8, 5, candidate_limit=True)
    with pytest.raises(ValueError):
        find_text_pairs(entries, 0.8, 5, ngram_size=0)


def test_find_pairs_rejects_invalid_entries():
    with pytest.raises(ValueError):
        find_text_pairs([("s1", 0.0, 1.0, "x")], 0.8, 5)  # not WindowedText
    with pytest.raises(ValueError):
        find_text_pairs([WindowedText("", 0.0, 1.0, "x")], 0.8, 5)
    with pytest.raises(ValueError):
        find_text_pairs([WindowedText("s1", 0.0, 1.0, None)], 0.8, 5)
    with pytest.raises(ValueError):
        find_text_pairs([WindowedText("s1", -1.0, 1.0, "x")], 0.8, 5)
    with pytest.raises(ValueError):
        find_text_pairs([WindowedText("s1", 2.0, 1.0, "x")], 0.8, 5)


# --- config integration: complete-mode defaults (R-016) ------------------------

def test_config_complete_mode_default_and_validation():
    # Complete mode is the default: no per-source cap, no candidate cap, no
    # posting cap — every text pair reaching min_similarity is found.
    config = Config()
    assert config.max_pairs_per_source is None
    assert config.candidate_limit is None
    assert config.max_postings_per_ngram is None
    for bad in (0, -1, True, 2.5, "5"):
        with pytest.raises(ValueError):
            Config(max_pairs_per_source=bad)
    for bad in (-1, True, 2.5, "5"):
        with pytest.raises(ValueError):
            Config(candidate_limit=bad)
    for bad in (0, -1, True, 2.5, "5"):
        with pytest.raises(ValueError):
            Config(max_postings_per_ngram=bad)
