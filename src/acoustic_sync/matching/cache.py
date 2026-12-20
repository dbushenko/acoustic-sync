"""Persistent per-reference fingerprint cache.

Fingerprints are deterministic for a fixed source file, audio stream, reference
sample rate and landmark settings.  Cache entries therefore key on those
inputs instead of on the disposable temporary WAV path.  The cache lives
outside the run directory, so it survives ``tmp_audio`` cleanup and repeated
extraction.  Entries are validated on read; corrupt files are removed and
recomputed.

The on-disk format is an uncompressed NumPy ``.npz`` archive with two int64
arrays (``hashes`` and ``times``) plus the cache-key/version metadata.  Only
plain arrays are loaded (``allow_pickle=False``).  Writes use a temporary file
in the destination directory followed by an atomic replace.
"""
from dataclasses import asdict, is_dataclass
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import zipfile

import numpy as np

CACHE_VERSION = 1
STALE_TEMPORARY_SECONDS = 3600


def fingerprint_cache_key(source_path, size, mtime_ns, stream_index, sample_rate,
                          settings):
    """Return the SHA-256 key for one reference's fingerprints.

    ``settings`` may be a :class:`FingerprintSettings` instance or its mapping.
    Every component that changes the emitted rows participates in the key.
    """
    if type(size) is not int or size < 0:
        raise ValueError("size must be a non-negative integer")
    if type(mtime_ns) is not int or mtime_ns < 0:
        raise ValueError("mtime_ns must be a non-negative integer")
    if type(stream_index) is not int or stream_index < 0:
        raise ValueError("stream_index must be a non-negative integer")
    if type(sample_rate) is not int or sample_rate <= 0:
        raise ValueError("sample_rate must be a positive integer")
    if is_dataclass(settings):
        settings = asdict(settings)
    if not isinstance(settings, dict) or not settings:
        raise ValueError("settings must be a non-empty mapping")
    payload = [CACHE_VERSION, str(Path(source_path).resolve()), size, mtime_ns,
               stream_index, sample_rate,
               {str(key): settings[key] for key in sorted(settings)}]
    canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                           sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _atomic_archive(path: Path, key: str, hashes, times):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp",
                                             dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            np.savez(handle, hashes=hashes, times=times,
                     key=np.array(key, dtype="U64"),
                     version=np.array(CACHE_VERSION, dtype=np.int64))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def write_fingerprints(path, key, hashes, times):
    """Atomically write fingerprint rows and their cache metadata."""
    if not isinstance(key, str) or not key:
        raise ValueError("cache key must be a non-empty string")
    hashes = np.asarray(hashes, dtype=np.int64)
    times = np.asarray(times, dtype=np.int64)
    if hashes.ndim != 1 or times.ndim != 1 or hashes.shape != times.shape:
        raise ValueError("fingerprint arrays must be one-dimensional and equal length")
    if len(hashes) and (hashes.min() < 0 or times.min() < 0):
        raise ValueError("fingerprint arrays must not contain negative values")
    _atomic_archive(path, key, hashes, times)
    return len(hashes)


def read_fingerprints(path, key=None):
    """Load and validate one cache entry; raise on a missing/corrupt entry."""
    with np.load(path, allow_pickle=False) as data:
        if set(data.files) != {"hashes", "times", "key", "version"}:
            raise ValueError("unexpected fingerprint cache fields")
        stored_key = str(data["key"].item())
        version = int(data["version"].item())
        if version != CACHE_VERSION:
            raise ValueError("unsupported fingerprint cache version")
        if key is not None and stored_key != key:
            raise ValueError("fingerprint cache key mismatch")
        hashes = np.asarray(data["hashes"])
        times = np.asarray(data["times"])
    if hashes.dtype != np.int64 or times.dtype != np.int64:
        raise ValueError("fingerprint arrays must be int64")
    if hashes.ndim != 1 or times.ndim != 1 or hashes.shape != times.shape:
        raise ValueError("fingerprint arrays must be one-dimensional and equal length")
    if len(hashes) and (hashes.min() < 0 or times.min() < 0):
        raise ValueError("fingerprint arrays must not contain negative values")
    return hashes, times


class FingerprintCache:
    """Per-entry LRU cache using file mtimes for eviction order."""

    def __init__(self, cache_dir, enabled=True, limit_bytes=0):
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        if type(limit_bytes) is not int or limit_bytes < 0:
            raise ValueError("limit_bytes must be a non-negative integer (0 means unlimited)")
        if enabled and (not isinstance(cache_dir, (str, Path)) or not str(cache_dir)):
            raise ValueError("cache_dir must be a non-empty path when the cache is enabled")
        self.cache_dir = Path(cache_dir)
        self.enabled = enabled
        self.limit_bytes = limit_bytes
        self.hits = 0
        self.misses = 0

    @classmethod
    def from_config(cls, config):
        return cls(config.fingerprint_cache_dir, config.fingerprint_cache_enabled,
                   config.fingerprint_cache_limit_bytes)

    def _entry_path(self, key):
        if not isinstance(key, str) or len(key) != 64 or Path(key).name != key:
            raise ValueError("key must be a plain SHA-256 hex digest")
        return self.cache_dir / f"{key}.npz"

    def entry_path(self, key):
        return self._entry_path(key)

    def get(self, key):
        if not self.enabled:
            self.misses += 1
            return None
        path = self._entry_path(key)
        try:
            hashes, times = read_fingerprints(path, key)
        except FileNotFoundError:
            self.misses += 1
            return None
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            self.misses += 1
            return None
        try:
            os.utime(path, None)
        except OSError:
            pass
        self.hits += 1
        return hashes, times

    def put(self, key, hashes, times):
        if not self.enabled:
            return False
        path = self._entry_path(key)
        write_fingerprints(path, key, hashes, times)
        return True

    def _entries(self):
        """Only entries whose 64-hex stem is ours, never unrelated files/links."""
        if not self.cache_dir.is_dir():
            return []
        result = []
        for entry in self.cache_dir.glob("*.npz"):
            if entry.is_symlink() or not entry.is_file():
                continue
            if len(entry.stem) == 64 and all(c in "0123456789abcdef" for c in entry.stem):
                result.append(entry)
        return result

    def _cleanup_stale_temporaries(self):
        """Remove atomic-write leftovers older than one hour."""
        if not self.cache_dir.is_dir():
            return 0
        cutoff = time.time() - STALE_TEMPORARY_SECONDS
        removed = 0
        for entry in self.cache_dir.glob(".*.npz.*.tmp"):
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
                if entry.stat().st_mtime < cutoff:
                    entry.unlink()
                    removed += 1
            except OSError:
                pass
        return removed

    def total_bytes(self):
        if not self.enabled:
            return 0
        return sum(entry.stat().st_size for entry in self._entries())

    def evict(self):
        """Remove oldest entries until the configured byte limit is met."""
        if not self.enabled:
            return 0
        self._cleanup_stale_temporaries()
        if self.limit_bytes == 0:
            return 0
        entries = sorted(self._entries(), key=lambda path: (path.stat().st_mtime_ns, path.name))
        total = sum(entry.stat().st_size for entry in entries)
        removed = 0
        for entry in entries:
            if total <= self.limit_bytes:
                break
            size = entry.stat().st_size
            try:
                entry.unlink()
            except OSError:
                continue
            total -= size
            removed += 1
        return removed

    def clear(self):
        removed = self._cleanup_stale_temporaries()
        for entry in self._entries():
            try:
                entry.unlink()
                removed += 1
            except OSError:
                pass
        return removed
