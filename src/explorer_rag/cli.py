"""Command line: ``explorer-rag index <folder>`` and ``explorer-rag search <query>``."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from . import __version__


def default_db() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or str(
        Path.home() / ".local" / "share"
    )
    return Path(base) / "explorer-rag" / "index.sqlite"


def _embedder(name: str):
    if name == "hash":
        from .embed import HashEmbedder

        return HashEmbedder()
    from .embed import DEFAULT_MODEL, FastEmbedder

    return FastEmbedder(DEFAULT_MODEL if name == "default" else name)


def _open(args):
    from .store import Store

    emb = _embedder(args.model)
    db = Path(args.db) if args.db else default_db()
    db.parent.mkdir(parents=True, exist_ok=True)
    return Store(db, emb.name, emb.dim), emb


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="explorer-rag")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--db", help="index file (default: per-user data dir)")
    parser.add_argument("--model", default="default", help="embedding model, or 'hash' for tests")
    sub = parser.add_subparsers(dest="cmd")
    pi = sub.add_parser("index", help="index a folder (incremental)")
    pi.add_argument("folder")
    ps = sub.add_parser("search", help="hybrid search the index")
    ps.add_argument("query")
    ps.add_argument("-n", "--top", type=int, default=5)
    ps.add_argument("--mode", choices=["bm25", "dense", "hybrid"], default="hybrid")
    args = parser.parse_args(argv)

    if args.cmd == "index":
        from .index import index_folder

        store, emb = _open(args)
        rep = index_folder(store, emb, args.folder)
        s = store.stats()
        print(
            f"added={rep.added} updated={rep.updated} unchanged={rep.unchanged} "
            f"renamed={rep.renamed} removed={rep.removed} errors={len(rep.errors)}"
        )
        for path, why in rep.errors:
            print(f"  error: {path}: {why}")
        print(f"index: {s['files']} files, {s['chunks']} chunks")
        return 0
    if args.cmd == "search":
        from .search import search

        store, emb = _open(args)
        for i, h in enumerate(search(store, emb, args.query, args.top, args.mode), start=1):
            loc = f" p.{h['page']}" if h["page"] else ""
            snippet = " ".join(h["text"].split())[:110]
            print(f"{i}. [{h['score']:.4f}] {h['path']}{loc}\n     {snippet}")
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
