"""LRU transcript cache (R-005, R-006).

Key: SHA-256 over the deterministic component tuple
``(resolved audio path, size, mtime_ns, sample_rate, engine, model, language,
schema_version)`` — see :func:`cache_key`. Changing any component misses, and
the tuple is stable across runs, so the cache survives ``cleanup_temp`` of the
run directory. Entries are ``<key>.json`` documents validated with
``contracts.validate(kind="transcript")``; LRU order is the entry file mtime
(touched on every hit), eviction removes oldest entries until the total size
is within ``limit_bytes`` (0 = unlimited). Only ``*.json`` files inside the
cache directory are ever removed, so media and run directories are untouched.
"""
import hashlib
import json
import os
from pathlib import Path

import jsonschema

from acoustic_sync.contracts import VERSION, atomic_json, validate


def cache_key(path, size, mtime_ns, sample_rate, engine, model, language,
              schema_version=VERSION):
    """Deterministic cache key; every component participates (R-005)."""
    if type(size) is not int or size < 0:
        raise ValueError("size must be a non-negative integer")
    if type(mtime_ns) is not int or mtime_ns < 0:
        raise ValueError("mtime_ns must be a non-negative integer")
    if not all(isinstance(v, str) and v for v in (str(path), engine, model, language)):
        raise ValueError("path, engine, model and language must be non-empty strings")
    payload = json.dumps([str(Path(path).resolve()), size, mtime_ns, sample_rate,
                          engine, model, language, schema_version],
                         ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def make_document(entry):
    """Wrap one transcript entry into a validated transcript document."""
    document = {"schema_version": VERSION, "transcripts": [entry]}
    return validate(document, "transcript")


class TranscriptCache:
    def __init__(self, cache_dir, enabled=True, limit_bytes=0):
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        if type(limit_bytes) is not int or limit_bytes < 0:
            raise ValueError("limit_bytes must be a non-negative integer (0 means unlimited)")
        if not isinstance(cache_dir, (str, Path)) or (enabled and not str(cache_dir)):
            raise ValueError("cache_dir must be a non-empty path when the cache is enabled")
        self.cache_dir = Path(cache_dir)
        self.enabled = enabled
        self.limit_bytes = limit_bytes
        self.hits = 0
        self.misses = 0

    @classmethod
    def from_config(cls, config):
        return cls(config.cache_dir, config.cache_enabled, config.cache_limit_bytes)

    def _entry_path(self, key):
        if not isinstance(key, str) or not key or Path(key).name != key:
            raise ValueError("key must be a plain file name component")
        return self.cache_dir / f"{key}.json"

    def get(self, key):
        """Return the validated document or None (miss); touches LRU on hit."""
        if not self.enabled:
            self.misses += 1
            return None
        path = self._entry_path(key)
        try:
            with path.open(encoding="utf-8") as handle:
                document = validate(json.load(handle), "transcript")
        except FileNotFoundError:
            self.misses += 1
            return None
        except (OSError, ValueError, jsonschema.ValidationError) as error:
            # Corrupt or stale-schema entry: drop it so it cannot shadow a hit.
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
        return document

    def put(self, key, document):
        """Validate and store one transcript document, then enforce the LRU limit."""
        if not self.enabled:
            return False
        validate(document, "transcript")
        atomic_json(self._entry_path(key), document)
        self._evict()
        return True

    def _evict(self):
        if self.limit_bytes == 0 or not self.cache_dir.is_dir():
            return
        entries = sorted(self.cache_dir.glob("*.json"),
                         key=lambda p: (p.stat().st_mtime_ns, p.name))
        total = sum(entry.stat().st_size for entry in entries)
        for entry in entries:
            if total <= self.limit_bytes:
                break
            try:
                total -= entry.stat().st_size
                entry.unlink()
            except OSError:
                pass

    def clear(self):
        """Remove cache entries only; returns the number of deleted files."""
        removed = 0
        if self.cache_dir.is_dir():
            for entry in self.cache_dir.glob("*.json"):
                try:
                    entry.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed

    def total_bytes(self):
        if not self.cache_dir.is_dir():
            return 0
        return sum(entry.stat().st_size for entry in self.cache_dir.glob("*.json"))
