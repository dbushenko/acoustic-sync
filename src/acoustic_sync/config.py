"""Validated, serializable pipeline configuration."""
from dataclasses import asdict, dataclass
import os
import math

ASR_MODES = ("off", "faster-whisper")
DEFAULT_CACHE_LIMIT_BYTES = 20 * 1024 ** 3
DEFAULT_CACHE_DIR = os.path.join(os.getcwd(), ".acoustic-sync-cache", "transcripts")


@dataclass(frozen=True)
class Config:
    sample_rate: int = 22050
    confidence_threshold: float = 70.0
    workers: int = min(4, os.cpu_count() or 1)
    timeout: float = 3600.0
    fps: str = "25"
    keep_temp: bool = False
    min_overlap: float = 1.0
    asr_mode: str = "faster-whisper"
    asr_model: str = "small"
    asr_device: str = "cpu"
    asr_language: str = "auto"
    min_similarity: float = 0.8
    # None means "complete": no per-source cap, no candidate cap, no posting
    # cap — every text pair reaching min_similarity is found (quadratic work
    # on duplicate-heavy corpora is the price of zero text-stage misses).
    max_pairs_per_source: int | None = None
    candidate_limit: int | None = None
    max_postings_per_ngram: int | None = None
    text_window_seconds: float = 10.0
    text_overlap_seconds: float = 2.0
    text_pad_seconds: float = 2.0
    acoustic_fallback: bool = False
    cache_enabled: bool = True
    cache_dir: str = DEFAULT_CACHE_DIR
    cache_limit_bytes: int = DEFAULT_CACHE_LIMIT_BYTES

    def __post_init__(self):
        if type(self.sample_rate) is not int or type(self.workers) is not int:
            raise ValueError("sample_rate and workers must be integers")
        if type(self.keep_temp) is not bool:
            raise ValueError("keep_temp must be a boolean")
        if type(self.acoustic_fallback) is not bool or type(self.cache_enabled) is not bool:
            raise ValueError("acoustic_fallback and cache_enabled must be booleans")
        if type(self.asr_mode) is not str or self.asr_mode not in ASR_MODES:
            raise ValueError("asr_mode must be one of: off, faster-whisper")
        if any(type(v) is not str or not v for v in (self.asr_model, self.asr_device, self.asr_language)):
            raise ValueError("asr_model, asr_device and asr_language must be non-empty strings")
        if type(self.cache_dir) is not str or (self.cache_enabled and not self.cache_dir):
            raise ValueError("cache_dir must be a non-empty string when the cache is enabled")
        if type(self.cache_limit_bytes) is not int or self.cache_limit_bytes < 0:
            raise ValueError("cache_limit_bytes must be a non-negative integer (0 means unlimited)")
        if any(type(v) not in (int, float) for v in (self.timeout, self.min_overlap, self.confidence_threshold, self.min_similarity)):
            raise ValueError("timeout, min_overlap, confidence threshold and min_similarity must be numbers, not booleans")
        if not math.isfinite(self.min_similarity) or not 0 <= self.min_similarity <= 1:
            raise ValueError("min_similarity must be between 0 and 1")
        if self.max_pairs_per_source is not None and (type(self.max_pairs_per_source) is not int
                                                      or self.max_pairs_per_source < 1):
            raise ValueError("max_pairs_per_source must be None or an integer >= 1")
        if self.candidate_limit is not None and (type(self.candidate_limit) is not int
                                                 or self.candidate_limit < 0):
            raise ValueError("candidate_limit must be None or a non-negative integer")
        if self.max_postings_per_ngram is not None and (type(self.max_postings_per_ngram) is not int
                                                        or self.max_postings_per_ngram < 1):
            raise ValueError("max_postings_per_ngram must be None or an integer >= 1")
        if type(self.text_window_seconds) is bool or type(self.text_overlap_seconds) is bool:
            raise ValueError("text_window_seconds and text_overlap_seconds must be numbers, not booleans")
        if type(self.text_window_seconds) not in (int, float) or not math.isfinite(self.text_window_seconds) or self.text_window_seconds <= 0:
            raise ValueError("text_window_seconds must be a finite positive number")
        if type(self.text_overlap_seconds) not in (int, float) or not math.isfinite(self.text_overlap_seconds) or self.text_overlap_seconds < 0:
            raise ValueError("text_overlap_seconds must be a finite non-negative number")
        if self.text_overlap_seconds >= self.text_window_seconds:
            raise ValueError("text_overlap_seconds must be less than text_window_seconds")
        if type(self.text_pad_seconds) is bool or type(self.text_pad_seconds) not in (int, float) or not math.isfinite(self.text_pad_seconds) or self.text_pad_seconds < 0:
            raise ValueError("text_pad_seconds must be a finite non-negative number")
        if self.sample_rate not in (11025, 22050):
            raise ValueError("sample_rate must be 11025 or 22050")
        if not 0 <= self.confidence_threshold <= 100:
            raise ValueError("confidence threshold must be between 0 and 100")
        if not 1 <= self.workers <= 64:
            raise ValueError("workers must be between 1 and 64")
        if not all(math.isfinite(v) and v > 0 for v in (self.timeout, self.min_overlap)):
            raise ValueError("timeout and min_overlap must be finite and positive")

    def to_dict(self):
        return asdict(self)
