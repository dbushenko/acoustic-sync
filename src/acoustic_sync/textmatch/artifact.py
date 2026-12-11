"""Stage-2 artifact boundary (R-017) and parameter-keyed reuse (R-022).

This module is the clean boundary between the pure pair computation
(:func:`acoustic_sync.textmatch.pairs.find_text_pairs`) and the filesystem:
it turns source transcripts into the validated ``text_matches`` document,
writes it atomically (``contracts.atomic_json``) under output protection
(``storage.protect_output``) and reuses a stored artifact when nothing that
influences the result changed.

Artifact layout (``schemas/text_matches.json``): ``schema_version``, ``pairs``
(``{a_id, a_start_s, a_end_s, b_id, b_start_s, b_end_s, similarity, metric}``,
always ``a_id != b_id``, times in source-scale seconds R-003), ``statistics``
(``window_count``, ``comparison_count``, ``pair_count``, ``elapsed_seconds``),
``parameters`` (the reuse-parameter tuple: ``min_similarity``, ``metric``,
``languages``, ``window_seconds``, ``overlap_seconds``,
``max_pairs_per_source``, ``ngram_size``, ``candidate_limit``) and ``reuse_key``.

Reuse-key format (documented, deterministic):

    reuse_key = SHA-256 hex of
        json.dumps([schema_version,
                    [min_similarity, metric, languages, window_seconds,
                     overlap_seconds, max_pairs_per_source, ngram_size,
                     candidate_limit],
                    [per-source input hashes sorted by media_id]],
                   ensure_ascii=False, separators=(",", ":"))

where each per-source input hash is SHA-256 hex of
``json.dumps([language, [[start_s, end_s, text], ...]], ...)`` with the
segments sorted by ``(start_s, end_s, text)``. Every component that can change
the result participates: threshold, metric (n-gram size), window/overlap, pair
cap, candidate bound, declared languages and the transcript content itself.
Any change misses; identical inputs and parameters always produce the same key
(independent of source iteration order and ``PYTHONHASHSEED``).
"""
from dataclasses import dataclass
import hashlib
import json
import math
import time

from ..config import Config
from ..contracts import VERSION, atomic_json, read_json, validate
from ..storage import protect_output
from .pairs import DEFAULT_NGRAM_SIZE, WindowedText, find_text_pairs
from .similarity import metric_name
from .normalize import normalize
from .windows import build_windows


@dataclass(frozen=True)
class SourceTranscript:
    """One source's stage-1 result: identity, language and timed segments.

    ``segments`` is an iterable of objects with ``start_s``/``end_s``/``text``
    attributes (e.g. :class:`acoustic_sync.asr.base.Segment`). Times are
    reference-relative seconds on the source time scale (R-003).
    """
    media_id: str
    language: str
    segments: tuple


def _segment_triplet(segment):
    """Read ``(start_s, end_s, text)`` from a Segment-like object or mapping."""
    if isinstance(segment, dict):
        return float(segment["start_s"]), float(segment["end_s"]), segment["text"]
    return float(segment.start_s), float(segment.end_s), segment.text


def source_input_hash(source):
    """SHA-256 hex over one source's language and segment content (R-022).

    Segments are sorted by ``(start_s, end_s, text)`` before hashing, so the
    hash is independent of the segment order in the transcript.
    """
    if type(source.media_id) is not str or not source.media_id:
        raise ValueError("media_id must be a non-empty string")
    if type(source.language) is not str or not source.language:
        raise ValueError("language must be a non-empty string")
    triplets = sorted(_segment_triplet(s) for s in source.segments)
    payload = json.dumps([source.language, [list(t) for t in triplets]],
                         ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def reuse_key(parameters, source_hashes):
    """Deterministic reuse key (R-022); see the module docstring for the format.

    ``parameters`` is the mapping built by :func:`stage2_parameters`;
    ``source_hashes`` is an iterable of per-source SHA-256 hex strings. The key
    does not depend on source order: hashes are sorted before hashing.
    """
    if type(parameters) is not dict:
        raise ValueError("parameters must be a dict")
    hashes = sorted(source_hashes)
    if any(type(h) is not str or len(h) != 64 for h in hashes):
        raise ValueError("source hashes must be SHA-256 hex strings")
    payload = json.dumps([VERSION, _parameter_tuple(parameters), hashes],
                         ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_PARAMETER_ORDER = ("min_similarity", "metric", "languages", "window_seconds",
                    "overlap_seconds", "max_pairs_per_source", "ngram_size",
                    "candidate_limit", "max_postings_per_ngram")


def _parameter_tuple(parameters):
    """Validate the parameter mapping and return its values in fixed order."""
    missing = [name for name in _PARAMETER_ORDER if name not in parameters]
    if missing:
        raise ValueError(f"parameters missing: {', '.join(missing)}")
    min_similarity = parameters["min_similarity"]
    if type(min_similarity) is bool or type(min_similarity) not in (int, float) \
            or not math.isfinite(min_similarity) or not 0.0 <= min_similarity <= 1.0:
        raise ValueError("min_similarity must be a number within 0..1")
    if type(parameters["metric"]) is not str or not parameters["metric"]:
        raise ValueError("metric must be a non-empty string")
    languages = parameters["languages"]
    if type(languages) is not list or any(type(v) is not str or not v for v in languages):
        raise ValueError("languages must be a list of non-empty strings")
    for name in ("window_seconds", "overlap_seconds"):
        value = parameters[name]
        if type(value) is bool or type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")
    if parameters["window_seconds"] <= 0:
        raise ValueError("window_seconds must be positive")
    if parameters["overlap_seconds"] < 0 or parameters["overlap_seconds"] >= parameters["window_seconds"]:
        raise ValueError("overlap_seconds must satisfy 0 <= overlap < window_seconds")
    if type(parameters["ngram_size"]) is not int or parameters["ngram_size"] < 1:
        raise ValueError("ngram_size must be an integer >= 1")
    for name, minimum in (("max_pairs_per_source", 1), ("candidate_limit", 0),
                          ("max_postings_per_ngram", 1)):
        value = parameters[name]
        if value is not None and (type(value) is not int or value < minimum):
            raise ValueError(f"{name} must be None or an integer >= {minimum}")
    return [parameters[name] for name in _PARAMETER_ORDER]


def stage2_parameters(min_similarity, max_pairs_per_source, window_seconds,
                      overlap_seconds, ngram_size, candidate_limit, languages,
                      max_postings_per_ngram=None):
    """Build and validate the parameter mapping stored in the artifact."""
    if type(languages) not in (list, tuple):
        raise ValueError("languages must be a list")
    languages = sorted(set(languages))
    parameters = {
        "min_similarity": float(min_similarity),
        "metric": metric_name(ngram_size),
        "languages": languages,
        "window_seconds": float(window_seconds),
        "overlap_seconds": float(overlap_seconds),
        "max_pairs_per_source": max_pairs_per_source,
        "ngram_size": ngram_size,
        "candidate_limit": candidate_limit,
        "max_postings_per_ngram": max_postings_per_ngram,
    }
    _parameter_tuple(parameters)
    return parameters


def parameters_from_config(config):
    """Stage-2 parameter mapping derived from a :class:`Config`."""
    if type(config) is not Config:
        raise ValueError("config must be a Config instance")
    return stage2_parameters(config.min_similarity, config.max_pairs_per_source,
                              config.text_window_seconds, config.text_overlap_seconds,
                              DEFAULT_NGRAM_SIZE, config.candidate_limit, [],
                              config.max_postings_per_ngram)


def _windowed_entries(sources, window_seconds, overlap_seconds):
    """Normalize every segment and assemble comparison windows (R-011, R-012).

    Each segment's text is normalized with the source's declared language;
    windows come from :func:`build_windows` (bounds snap to segment
    boundaries) and each window's text is the concatenation of the normalized
    texts of the segments it covers, assigned deterministically by start time.
    """
    entries = []
    for source in sources:
        if type(source) is not SourceTranscript:
            raise ValueError("sources must be SourceTranscript instances")
        segments = sorted((_segment_triplet(s) for s in source.segments),
                          key=lambda t: (t[0], t[1], t[2]))
        windows = build_windows([_SegmentView(*t) for t in segments],
                                source.media_id, window_seconds, overlap_seconds)
        texts = [normalize(text, source.language).text for _, _, text in segments]
        # Each segment start is a window boundary; assign it to the first
        # window whose interval contains it (deterministic, windows tile in order).
        covered = [[] for _ in windows]
        for position, (start, _end, _text) in enumerate(segments):
            for index, window in enumerate(windows):
                if window.start_s <= start and start <= window.end_s:
                    covered[index].append(position)
                    break
        for window, positions in zip(windows, covered):
            entries.append(WindowedText(source.media_id, window.start_s,
                                        window.end_s, "".join(texts[p] for p in positions)))
    return entries


class _SegmentView:
    """Attribute view over a ``(start_s, end_s, text)`` triplet for build_windows."""
    __slots__ = ("start_s", "end_s", "text")

    def __init__(self, start_s, end_s, text):
        self.start_s = start_s
        self.end_s = end_s
        self.text = text


def stage2_document(sources, parameters):
    """Compute the ``text_matches`` document for ``sources`` (pure, no I/O).

    ``sources`` is an iterable of :class:`SourceTranscript`; ``parameters`` is
    the mapping from :func:`stage2_parameters` (or
    :func:`parameters_from_config`). The result is validated against
    ``schemas/text_matches.json`` by ``contracts.validate`` and carries the
    ``reuse_key`` for the given parameters and source content.
    """
    sources = list(sources)
    if any(type(s) is not SourceTranscript for s in sources):
        raise ValueError("sources must be SourceTranscript instances")
    hashes = [source_input_hash(s) for s in sources]
    languages = sorted({s.language for s in sources})
    parameters = dict(parameters)
    if "languages" not in parameters or parameters.get("languages") != languages:
        parameters["languages"] = languages
    key = reuse_key(parameters, hashes)
    started = time.monotonic()
    entries = _windowed_entries(sources, parameters["window_seconds"],
                                parameters["overlap_seconds"])
    result = find_text_pairs(entries, parameters["min_similarity"],
                             parameters["max_pairs_per_source"],
                             ngram_size=parameters["ngram_size"],
                             candidate_limit=parameters["candidate_limit"],
                             max_postings_per_ngram=parameters["max_postings_per_ngram"])
    elapsed = time.monotonic() - started
    pairs = [{"a_id": p.a_id, "a_start_s": p.a_start_s, "a_end_s": p.a_end_s,
              "b_id": p.b_id, "b_start_s": p.b_start_s, "b_end_s": p.b_end_s,
              "similarity": p.similarity, "metric": p.metric} for p in result.pairs]
    document = {
        "schema_version": VERSION,
        "pairs": pairs,
        "statistics": {"window_count": result.stats.window_count,
                       "comparison_count": result.stats.comparison_count,
                       "pair_count": result.stats.pair_count,
                       "elapsed_seconds": elapsed},
        "parameters": parameters,
        "reuse_key": key,
    }
    return validate(document, "text_matches")


def load_text_matches(path):
    """Read and validate a stored ``text_matches`` artifact."""
    return read_json(path, "text_matches")


def save_text_matches(path, document, protected_paths=(), forbidden_roots=()):
    """Validate and atomically write the artifact, guarding the destination."""
    validate(document, "text_matches")
    return atomic_json(protect_output(path, protected_paths, suffix=".json",
                                       forbidden_roots=forbidden_roots), document)


def stage2_run(sources, parameters, artifact_path=None, reuse=True,
               protected_paths=(), forbidden_roots=()):
    """Boundary entry point: transcripts in, validated artifact out (R-017/R-022).

    When ``artifact_path`` is given and ``reuse`` is enabled, a stored artifact
    whose ``reuse_key`` matches the key computed from ``parameters`` and the
    source content is returned as-is — no windowing, normalization or pair
    comparison runs (R-022 hit). On a miss (no file, changed parameters,
    changed transcripts, corrupt document) the artifact is recomputed, validated
    and written atomically. With ``artifact_path=None`` the document is only
    computed, never stored.
    """
    if artifact_path is not None and reuse:
        import jsonschema
        try:
            stored = read_json(artifact_path, "text_matches")
        except (OSError, ValueError, jsonschema.ValidationError):
            stored = None
        if stored is not None:
            sources = list(sources)
            hashes = [source_input_hash(s) for s in sources]
            parameters = dict(parameters)
            parameters["languages"] = sorted({s.language for s in sources})
            if stored["reuse_key"] == reuse_key(parameters, hashes):
                return stored
    document = stage2_document(sources, parameters)
    if artifact_path is not None:
        save_text_matches(artifact_path, document, protected_paths, forbidden_roots)
    return document