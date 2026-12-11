"""Deterministic generator for the E-2 reference benchmark set (R-024, R-025).

E-2 is ~20 synthetic sources of 5-30 minutes with offsets that are known at
generation time. Part of the sources form variant groups: identical content
shifted by a known integer number of seconds (the group base has offset 0, so
a variant group also contains an exact duplicate of its base). The remaining
sources are independent: distinct seeded audio and a disjoint phrase
vocabulary, which gives the text stage clear negative cases.

Everything derives from a single seeded ``numpy`` RNG in a fixed draw order,
so the same seed produces byte-identical WAV files and ground truth. The WAV
payload depends only on the seed; ``manifest.json`` additionally carries file
mtime/size from the filesystem and is therefore not part of the bit-identity
contract.

Offset convention (matches the engine's ``aligned_clips.offset_samples``
sign): ``offset_seconds = start(b) - start(a)``; positive means the content
of source b begins later than the content of source a.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
from scipy import signal

from acoustic_sync.contracts import atomic_json
from tests.fixtures.audio import manifest_for, write_wav

# Fixed two-character syllables: every word is a concatenation of three of
# them, selected by a global word index, so different groups get disjoint
# vocabularies (text-stage negative cases between groups).
_SYLLABLES = ("ар", "ел", "ит", "ок", "ун", "ес", "ом", "ир",
              "ет", "ос", "ур", "им", "ат", "он", "ез", "ил",
              "аб", "ор", "эн", "ис", "ол", "ан", "ум", "ов")
_WORDS_PER_GROUP = 16
_SENTENCE_WORDS = 6
_SENTENCES_PER_SOURCE = 8


def _validate(num_sources, group_size, min_minutes, max_minutes,
              sample_rate, max_offset_seconds):
    if type(num_sources) is not int or num_sources < 0:
        raise ValueError("num_sources must be a non-negative integer")
    if type(group_size) is not int or group_size < 1:
        raise ValueError("group_size must be an integer >= 1")
    if type(sample_rate) is not int or sample_rate not in (11025, 22050):
        raise ValueError("sample_rate must be 11025 or 22050")
    for value, name in ((min_minutes, "min_minutes"), (max_minutes, "max_minutes")):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError(f"{name} must be a non-negative number")
    if max_minutes < min_minutes:
        raise ValueError("max_minutes must be >= min_minutes")
    if type(max_offset_seconds) is not int or max_offset_seconds < 1:
        raise ValueError("max_offset_seconds must be an integer >= 1")
    # The word-index -> syllable-triple mapping is injective for i < 576,
    # which is what keeps group vocabularies disjoint; larger corpora would
    # wrap the second coordinate and silently re-introduce shared words.
    num_groups = -(-num_sources // group_size)
    if num_groups * _WORDS_PER_GROUP > len(_SYLLABLES) ** 2:
        raise ValueError("corpus too large: at most "
                         f"{len(_SYLLABLES) ** 2 // _WORDS_PER_GROUP} disjoint "
                         "word groups fit the syllable space")


def _group_vocabulary(group_index):
    """Disjoint word list for one group; words are index-addressable.

    The syllable triple ``(i % 24, i // 24, (5i + 3) % 24)`` is injective in
    the global word index ``i`` for ``i < 576`` (the first two coordinates
    determine ``i``), so groups using disjoint index ranges get disjoint word
    lists — the property a naive single-coordinate ``i % 24`` mapping loses to
    wraparound (groups then share whole words, and cross-group text
    similarity can exceed ``min_similarity``, turning benchmark negatives into
    false positives).
    """
    base = group_index * _WORDS_PER_GROUP
    words = []
    for index in range(base, base + _WORDS_PER_GROUP):
        words.append("".join(_SYLLABLES[coordinate] for coordinate in
                             (index % len(_SYLLABLES),
                              index // len(_SYLLABLES),
                              (5 * index + 3) % len(_SYLLABLES))))
    return words


def _transcript(rng, words):
    sentences = []
    for _ in range(_SENTENCES_PER_SOURCE):
        picked = rng.integers(0, len(words), _SENTENCE_WORDS)
        sentences.append(" ".join(words[int(index)] for index in picked))
    return ". ".join(sentences) + "."


def _synthesize(n_samples, rate, rng):
    """Deterministic dense chirp/noise content, same shape as fixtures.audio.recording."""
    x = np.zeros(n_samples, dtype=np.float32)
    if n_samples <= 0:
        return x
    for start in np.arange(0, n_samples / rate, 0.13):
        duration = rng.uniform(0.10, 0.5)
        begin = round(start * rate)
        n = min(round(duration * rate), n_samples - begin)
        if n <= 0:
            continue
        t = np.arange(n) / rate
        f = rng.uniform(180, 7000)
        event = (signal.chirp(t, f, duration, f * rng.uniform(0.7, 1.3))
                 * np.sin(np.pi * np.arange(n) / n) ** 2)
        x[begin:begin + n] += (event * rng.uniform(0.1, 0.6)).astype(np.float32)
    high = min(7000.0, rate / 2.0 - 50.0)
    noise = rng.normal(0, 0.015, n_samples)
    sos = signal.butter(3, [200.0, high], btype="bandpass", fs=rate, output="sos")
    x += signal.sosfilt(sos, noise).astype(np.float32)
    peak = float(np.max(np.abs(x)))
    if peak > 0:
        x *= np.float32(0.75 / peak)
    return x


def _shift(x, delta_seconds, rate):
    """Move content by delta seconds: positive delta delays b relative to a."""
    delta = int(round(delta_seconds * rate))
    n = len(x)
    out = np.zeros(n, dtype=x.dtype)
    if delta == 0:
        return x.copy()
    if delta > 0:
        keep = max(0, n - delta)
        out[delta:delta + keep] = x[:keep]
    else:
        keep = max(0, n + delta)
        out[:keep] = x[-delta:-delta + keep]
    return out


def _empty_manifest(output_dir, rate):
    return {"schema_version": "1.0", "sample_rate": rate, "media": [],
            "input_dir": str(output_dir), "temp_dir": str(output_dir)}


def generate(output_dir, *, seed=20261210, num_sources=20, min_minutes=5.0,
             max_minutes=30.0, sample_rate=22050, group_size=3,
             max_offset_seconds=45):
    """Write the E-2 set (WAV files, ground_truth.json, manifest.json) and
    return the ground-truth document. Deterministic for a given seed."""
    _validate(num_sources, group_size, min_minutes, max_minutes,
              sample_rate, max_offset_seconds)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    master = np.random.default_rng(seed)

    # Grouping: full variant groups first, leftover sources are independent.
    full_groups = num_sources // group_size
    group_sizes = [group_size] * full_groups + [1] * (num_sources % group_size)

    sources = []
    expected_offsets = []
    paths = []
    source_index = 0
    for group_index, size in enumerate(group_sizes):
        group_id = f"e2-group-{group_index:03d}"
        words = _group_vocabulary(group_index)
        transcript = _transcript(master, words)
        base_minutes = master.uniform(min_minutes, max_minutes)
        base_samples = round(base_minutes * 60 * sample_rate)
        # Signed integer offsets, variant members only (base has offset 0).
        deltas = []
        for member in range(1, size):
            sign = 1 if master.integers(0, 2) else -1
            deltas.append(sign * int(master.integers(1, max_offset_seconds + 1)))
        audio_seed = int(master.integers(0, 2**63))
        base_audio = _synthesize(base_samples, sample_rate,
                                 np.random.default_rng(audio_seed))
        for member in range(size):
            if member == 0:
                samples = base_audio
                role = "base" if size > 1 else "independent"
            else:
                samples = _shift(base_audio, deltas[member - 1], sample_rate)
                role = "variant"
            source_id = f"e2-src-{source_index:03d}"
            file_name = f"{source_id}.wav"
            path = output_dir / file_name
            write_wav(path, samples, rate=sample_rate)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            sources.append({"id": source_id, "file": file_name, "group": group_id,
                            "role": role, "duration_seconds": len(samples) / sample_rate,
                            "sha256": digest, "transcript": transcript})
            paths.append(path)
            source_index += 1
        if size > 1:
            base_id = sources[source_index - size]["id"]
            for member, delta in enumerate(deltas, start=1):
                expected_offsets.append({"a_id": base_id,
                                         "b_id": sources[source_index - size + member]["id"],
                                         "offset_seconds": delta, "group": group_id})

    ground_truth = {"schema_version": "1.0", "benchmark": "E-2", "seed": seed,
                    "sample_rate": sample_rate, "num_sources": num_sources,
                    "group_size": group_size,
                    "duration_range_minutes": [min_minutes, max_minutes],
                    "max_offset_seconds": max_offset_seconds,
                    "offset_convention": "offset_seconds = start(b) - start(a); positive means b starts later",
                    "sources": sources, "expected_offsets": expected_offsets}
    atomic_json(output_dir / "ground_truth.json", ground_truth)
    if paths:
        atomic_json(output_dir / "manifest.json", manifest_for(paths, rate=sample_rate))
    else:
        atomic_json(output_dir / "manifest.json", _empty_manifest(output_dir, sample_rate))
    return ground_truth
