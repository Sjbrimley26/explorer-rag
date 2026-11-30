"""One SQLite file: files, chunks, FTS5 (BM25) and sqlite-vec (dense). Versioned by user_version."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import numpy as np
import sqlite_vec

SCHEMA_VERSION = 1


class ModelMismatch(Exception):
    pass


def _fts_query(q: str) -> str:
    toks = re.findall(r"\w+", q.lower())
    return " OR ".join(f'"{t}"' for t in toks)


class Store:
    def __init__(self, path: str | Path, model: str, dim: int, shared: bool = False):
        """``shared=True`` lets several threads use the connection (the daemon serialises with a lock)."""
        self.path = str(path)
        self.db = sqlite3.connect(self.path, check_same_thread=not shared)
        self.db.enable_load_extension(True)
        sqlite_vec.load(self.db)
        self.db.enable_load_extension(False)
        self.db.row_factory = sqlite3.Row
        self._migrate(model, dim)

    # -- schema ---------------------------------------------------------------------------
    def _migrate(self, model: str, dim: int) -> None:
        d = self.db
        ver = d.execute("PRAGMA user_version").fetchone()[0]
        if ver < 1:
            d.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS files(
                    id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, size INTEGER,
                    mtime REAL, sha256 TEXT, status TEXT NOT NULL DEFAULT 'ok', reason TEXT);
                CREATE TABLE IF NOT EXISTS chunks(
                    id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id),
                    ord INTEGER, text TEXT NOT NULL, page INTEGER, start INTEGER, "end" INTEGER);
                CREATE INDEX IF NOT EXISTS chunks_file ON chunks(file_id);
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
                    USING fts5(text, content='chunks', content_rowid='id');
                """
            )
            d.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        cur = dict(d.execute("SELECT key, value FROM meta").fetchall())
        if cur.get("model") not in (None, model) or cur.get("dim") not in (None, str(dim)):
            self.reset()  # model change: full re-embed, never a mix
        d.execute("INSERT OR REPLACE INTO meta VALUES('model', ?)", (model,))
        d.execute("INSERT OR REPLACE INTO meta VALUES('dim', ?)", (str(dim),))
        d.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0("
            f"embedding float[{dim}] distance_metric=cosine)"
        )
        d.commit()

    def reset(self) -> None:
        d = self.db
        d.execute("DROP TABLE IF EXISTS chunks_vec")
        d.execute("DELETE FROM chunks")
        d.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('delete-all')")
        d.execute("DELETE FROM files")
        d.commit()

    def close(self) -> None:
        self.db.close()

    # -- files ----------------------------------------------------------------------------
    def get_file(self, path: str):
        return self.db.execute("SELECT * FROM files WHERE path=?", (path,)).fetchone()

    def files_by_hash(self, sha: str):
        return self.db.execute("SELECT * FROM files WHERE sha256=?", (sha,)).fetchall()

    def all_files(self):
        return self.db.execute("SELECT * FROM files").fetchall()

    def repoint(self, file_id: int, new_path: str, mtime: float) -> None:
        self.db.execute("UPDATE files SET path=?, mtime=? WHERE id=?", (new_path, mtime, file_id))

    def upsert_file(self, path, size, mtime, sha, status="ok", reason=None) -> int:
        row = self.get_file(path)
        if row:
            self.delete_chunks(row["id"])
            self.db.execute(
                "UPDATE files SET size=?, mtime=?, sha256=?, status=?, reason=? WHERE id=?",
                (size, mtime, sha, status, reason, row["id"]),
            )
            return row["id"]
        cur = self.db.execute(
            "INSERT INTO files(path,size,mtime,sha256,status,reason) VALUES(?,?,?,?,?,?)",
            (path, size, mtime, sha, status, reason),
        )
        return cur.lastrowid

    def delete_file(self, file_id: int) -> None:
        self.delete_chunks(file_id)
        self.db.execute("DELETE FROM files WHERE id=?", (file_id,))

    # -- chunks ---------------------------------------------------------------------------
    def delete_chunks(self, file_id: int) -> None:
        for r in self.db.execute("SELECT id, text FROM chunks WHERE file_id=?", (file_id,)).fetchall():
            self.db.execute(
                "INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES('delete', ?, ?)",
                (r["id"], r["text"]),
            )
            self.db.execute("DELETE FROM chunks_vec WHERE rowid=?", (r["id"],))
        self.db.execute("DELETE FROM chunks WHERE file_id=?", (file_id,))

    def add_chunks(self, file_id: int, chunks, vectors: np.ndarray) -> None:
        for ord_, (c, v) in enumerate(zip(chunks, vectors)):
            cur = self.db.execute(
                'INSERT INTO chunks(file_id, ord, text, page, start, "end") VALUES(?,?,?,?,?,?)',
                (file_id, ord_, c.text, c.page, c.start, c.end),
            )
            cid = cur.lastrowid
            self.db.execute("INSERT INTO chunks_fts(rowid, text) VALUES(?,?)", (cid, c.text))
            self.db.execute(
                "INSERT INTO chunks_vec(rowid, embedding) VALUES(?, ?)",
                (cid, np.asarray(v, dtype=np.float32).tobytes()),
            )

    def commit(self) -> None:
        self.db.commit()

    # -- retrieval ------------------------------------------------------------------------
    def bm25(self, query: str, k: int):
        q = _fts_query(query)
        if not q:
            return []
        rows = self.db.execute(
            "SELECT rowid AS id FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY rank LIMIT ?",
            (q, k),
        ).fetchall()
        return [r["id"] for r in rows]

    def dense(self, qvec: np.ndarray, k: int):
        rows = self.db.execute(
            "SELECT rowid AS id FROM chunks_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance",
            (np.asarray(qvec, dtype=np.float32).tobytes(), k),
        ).fetchall()
        return [r["id"] for r in rows]

    def chunk_info(self, ids):
        out = {}
        for i in ids:
            r = self.db.execute(
                'SELECT c.id, c.text, c.page, c.start, c."end", f.path FROM chunks c '
                "JOIN files f ON f.id=c.file_id WHERE c.id=?",
                (i,),
            ).fetchone()
            if r:
                out[i] = dict(r)
        return out

    def stats(self) -> dict:
        d = self.db
        return {
            "files": d.execute("SELECT COUNT(*) FROM files WHERE status='ok'").fetchone()[0],
            "errors": d.execute("SELECT COUNT(*) FROM files WHERE status='error'").fetchone()[0],
            "chunks": d.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
        }
