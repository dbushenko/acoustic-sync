"""Disposable, disk-backed inverted index owned exclusively by Module B."""
from pathlib import Path
import sqlite3


class FingerprintIndex:
    def __init__(self, path: Path, temp_store_in_memory: bool = True):
        if type(temp_store_in_memory) is not bool:
            raise TypeError("temp_store_in_memory must be a boolean")
        self.connection = sqlite3.connect(path)
        temp_store = "MEMORY" if temp_store_in_memory else "FILE"
        self.connection.executescript(f"""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            -- Keep temp sorts/groupings in RAM instead of spilling to disk.
            PRAGMA temp_store={temp_store};
            PRAGMA cache_size=-32768;
            CREATE TABLE postings (hash INTEGER NOT NULL, stream INTEGER NOT NULL, t INTEGER NOT NULL);
            CREATE TABLE streams (id INTEGER PRIMARY KEY, media_id TEXT NOT NULL);
        """)

    def add_stream(self, stream: int, media_id: str):
        self.connection.execute("INSERT INTO streams VALUES (?, ?)", (stream, media_id))

    def add(self, stream: int, rows: list[tuple[int, int]], origin: int):
        self.connection.executemany("INSERT INTO postings VALUES (?, ?, ?)", ((h, stream, t+origin) for h, t in rows))
        self.connection.commit()

    def add_arrays(self, stream: int, hashes, times, origin: int):
        """Insert one reference in a single transaction."""
        self.connection.executemany(
            "INSERT INTO postings VALUES (?, ?, ?)",
            ((int(h), stream, int(t) + origin) for h, t in zip(hashes, times)))
        self.connection.commit()

    @classmethod
    def readonly(cls, path, temp_store_in_memory: bool = True):
        """Open a finalized index for concurrent readers in a worker process."""
        if type(temp_store_in_memory) is not bool:
            raise TypeError("temp_store_in_memory must be a boolean")
        self = cls.__new__(cls)
        self.connection = sqlite3.connect(str(path))
        self.connection.execute("PRAGMA query_only=ON")
        # Keep per-worker temp sorts/groupings in RAM instead of writing them to disk.
        temp_store = "MEMORY" if temp_store_in_memory else "FILE"
        self.connection.execute(f"PRAGMA temp_store={temp_store}")
        # Map the read-only database file so worker processes share its pages
        # through the OS page cache; SQLite silently ignores/clamps this if
        # mmap is unavailable.
        self.connection.execute("PRAGMA mmap_size=1073741824")
        self.connection.execute("PRAGMA cache_size=-32768")
        return self

    def finalize(self):
        self.connection.executescript("""
            CREATE INDEX by_hash ON postings(hash);
            CREATE INDEX by_stream ON postings(stream);
            CREATE TABLE stats AS SELECT hash, COUNT(*) AS n FROM postings GROUP BY hash;
            CREATE UNIQUE INDEX stats_hash ON stats(hash);
            ANALYZE;
        """)

    def close(self):
        self.connection.close()
