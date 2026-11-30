"""Idempotent folder indexer: hash-based change detection, rename re-pointing, error rows."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from .chunk import chunk_text
from .extract import SUPPORTED, ExtractError, extract


@dataclass
class IndexReport:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    renamed: int = 0
    removed: int = 0
    errors: list = field(default_factory=list)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _walk(root: Path):
    """Yield supported files under root; skip hidden entries and symlinks (no escaping scope)."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and not (Path(dirpath) / d).is_symlink()]
        for name in filenames:
            p = Path(dirpath) / name
            if name.startswith(".") or p.is_symlink() or p.suffix.lower() not in SUPPORTED:
                continue
            yield p


def index_folder(store, embedder, root: str | Path, size: int = 800, overlap: int = 120) -> IndexReport:
    root = Path(root).resolve()
    rep = IndexReport()
    seen: set[str] = set()
    for p in sorted(_walk(root)):
        path = str(p)
        seen.add(path)
        st = p.stat()
        row = store.get_file(path)
        if row and row["size"] == st.st_size and row["mtime"] == st.st_mtime:
            rep.unchanged += 1
            continue
        sha = _sha256(p)
        if row and row["sha256"] == sha and row["status"] == "ok":
            store.db.execute("UPDATE files SET mtime=? WHERE id=?", (st.st_mtime, row["id"]))
            rep.unchanged += 1
            continue
        if not row:
            moved = [r for r in store.files_by_hash(sha) if not Path(r["path"]).exists()]
            if moved:
                store.repoint(moved[0]["id"], path, st.st_mtime)
                rep.renamed += 1
                continue
        try:
            pages = extract(p)
            chunks = []
            for page, text in pages:
                chunks.extend(chunk_text(text, page, size, overlap))
            vecs = embedder.embed([c.text for c in chunks]) if chunks else []
            fid = store.upsert_file(path, st.st_size, st.st_mtime, sha)
            store.add_chunks(fid, chunks, vecs)
            rep.updated += 1 if row else 0
            rep.added += 0 if row else 1
        except ExtractError as exc:
            store.upsert_file(path, st.st_size, st.st_mtime, sha, "error", str(exc)[:200])
            rep.errors.append((path, str(exc)[:200]))
        store.commit()
    for r in store.all_files():
        if r["path"].startswith(str(root) + os.sep) and r["path"] not in seen:
            store.delete_file(r["id"])
            rep.removed += 1
    store.commit()
    return rep
