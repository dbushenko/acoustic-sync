"""Validated, serializable pipeline configuration."""
from dataclasses import asdict, dataclass, field
import os
import math

DEFAULT_WORKERS = min(8, os.cpu_count() or 1)
DEFAULT_FINGERPRINT_CACHE_LIMIT_BYTES = 20 * 1024 ** 3
DEFAULT_MIN_SUPPORT = 8
MIN_SUPPORT_MIN = 4
MIN_SUPPORT_MAX = 100000


def default_fingerprint_cache_dir():
    """Project-visible default that follows the process working directory."""
    return os.path.join(os.getcwd(), ".acoustic-sync-cache", "fingerprints")


@dataclass(frozen=True)
class Config:
    sample_rate: int = 22050
    confidence_threshold: float = 70.0
    workers: int = DEFAULT_WORKERS
    timeout: float = 3600.0
    fps: str = "25"
    keep_temp: bool = False
    min_overlap: float = 1.0
    fingerprint_cache_enabled: bool = True
    fingerprint_cache_dir: str = field(default_factory=default_fingerprint_cache_dir)
    fingerprint_cache_limit_bytes: int = DEFAULT_FINGERPRINT_CACHE_LIMIT_BYTES
    min_support: int = DEFAULT_MIN_SUPPORT

    def __post_init__(self):
        if type(self.sample_rate) is not int or type(self.workers) is not int:
            raise ValueError("sample_rate and workers must be integers")
        if type(self.keep_temp) is not bool:
            raise ValueError("keep_temp must be a boolean")
        if type(self.fingerprint_cache_enabled) is not bool:
            raise ValueError("fingerprint_cache_enabled must be a boolean")
        if type(self.fingerprint_cache_dir) is not str or (self.fingerprint_cache_enabled and not self.fingerprint_cache_dir):
            raise ValueError("fingerprint_cache_dir must be a non-empty string when the cache is enabled")
        if type(self.fingerprint_cache_limit_bytes) is not int or self.fingerprint_cache_limit_bytes < 0:
            raise ValueError("fingerprint_cache_limit_bytes must be a non-negative integer (0 means unlimited)")
        if any(type(v) not in (int, float) for v in (self.timeout, self.min_overlap, self.confidence_threshold)):
            raise ValueError("timeout, min_overlap and confidence threshold must be numbers, not booleans")
        if self.sample_rate not in (11025, 22050):
            raise ValueError("sample_rate must be 11025 or 22050")
        if not 0 <= self.confidence_threshold <= 100:
            raise ValueError("confidence threshold must be between 0 and 100")
        if not 1 <= self.workers <= 64:
            raise ValueError("workers must be between 1 and 64")
        if not all(math.isfinite(v) and v > 0 for v in (self.timeout, self.min_overlap)):
            raise ValueError("timeout and min_overlap must be finite and positive")
        if type(self.min_support) is not int or not MIN_SUPPORT_MIN <= self.min_support <= MIN_SUPPORT_MAX:
            raise ValueError(
                f"min_support must be an integer between {MIN_SUPPORT_MIN} and {MIN_SUPPORT_MAX}"
            )

    def to_dict(self):
        return asdict(self)
