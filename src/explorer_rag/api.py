"""Loopback-only HTTP daemon. Token on every endpoint except /health; Host header allow-list."""

from __future__ import annotations

import hmac
import os
import secrets
import threading
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .index import index_folder
from .llm import ask as ask_folder
from .llm import synthesize
from .search import search

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


class FolderBody(BaseModel):
    path: str


class SearchBody(BaseModel):
    query: str
    top: int = 10
    mode: str = "hybrid"
    folder: str | None = None


class AskBody(BaseModel):
    question: str
    top: int = 6
    folder: str | None = None


def _hostname(host_header: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1'; '[::1]:8765' -> '[::1]'."""
    if host_header.startswith("["):
        return host_header[: host_header.find("]") + 1]
    return host_header.rsplit(":", 1)[0] if ":" in host_header else host_header


def load_or_create_token(path: Path) -> str:
    """Per-install random token, stored owner-only next to the index."""
    if path.exists():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    tok = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok)
    return tok


def create_app(store, embedder, token: str, chat=None, watcher_factory=None, allowed_hosts=None):
    """``watcher_factory(reindex)`` -> object with add/remove/stop, or None to disable watching."""
    hosts = set(allowed_hosts or LOOPBACK_HOSTS)
    lock = threading.Lock()  # one SQLite connection shared by request threads and the watcher
    folders: set[str] = set()
    status = {"last_report": None}

    def reindex(root: str):
        with lock:
            rep = index_folder(store, embedder, root)
            status["last_report"] = {
                "root": root, "added": rep.added, "updated": rep.updated, "removed": rep.removed,
                "renamed": rep.renamed, "errors": len(rep.errors),
            }
        return rep

    watcher = watcher_factory(reindex) if watcher_factory else None
    app = FastAPI(title="explorer-rag", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.reindex = reindex
    app.state.watcher = watcher

    @app.middleware("http")
    async def host_guard(request: Request, call_next):
        if _hostname(request.headers.get("host", "")) not in hosts:
            return JSONResponse({"detail": "bad host"}, status_code=403)
        return await call_next(request)

    def auth(request: Request):
        h = request.headers.get("authorization", "")
        given = h[7:] if h.lower().startswith("bearer ") else ""
        if not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(401, "missing or bad token")

    def in_scope(folder: str | None) -> str | None:
        if folder is None:
            return None
        p = str(Path(folder).resolve())
        if not any(p == f or p.startswith(f + os.sep) for f in folders):
            raise HTTPException(403, "folder is not an indexed scope")
        return p

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/status", dependencies=[Depends(auth)])
    def get_status():
        with lock:
            return {**store.stats(), "folders": sorted(folders), "last_report": status["last_report"]}

    @app.post("/folders", dependencies=[Depends(auth)])
    def add_folder(body: FolderBody):
        p = Path(body.path).resolve()
        if not p.is_dir():
            raise HTTPException(400, "not a directory")
        root = str(p)
        folders.add(root)
        rep = reindex(root)
        if watcher:
            watcher.add(root)
        return {"folder": root, "added": rep.added, "errors": len(rep.errors)}

    @app.delete("/folders", dependencies=[Depends(auth)])
    def drop_folder(body: FolderBody):
        root = str(Path(body.path).resolve())
        if root not in folders:
            raise HTTPException(404, "unknown folder")
        folders.discard(root)
        if watcher:
            watcher.remove(root)
        with lock:
            n = 0
            for r in store.all_files():
                if r["path"].startswith(root + os.sep):
                    store.delete_file(r["id"])
                    n += 1
            store.commit()
        return {"removed_files": n}

    @app.post("/search", dependencies=[Depends(auth)])
    def do_search(body: SearchBody):
        if body.mode not in ("bm25", "dense", "hybrid"):
            raise HTTPException(400, "mode must be bm25, dense or hybrid")
        scope = in_scope(body.folder)
        with lock:
            hits = search(store, embedder, body.query, top=body.top * 4 if scope else body.top, mode=body.mode)
        if scope:
            hits = [h for h in hits if h["path"].startswith(scope + os.sep)][: body.top]
        return {"hits": hits}

    @app.post("/ask", dependencies=[Depends(auth)])
    def do_ask(body: AskBody):
        scope = in_scope(body.folder)
        with lock:
            hits_out = ask_folder(store, embedder, body.question, chat=None, top=body.top, folder=scope)
        return synthesize(hits_out, chat)  # LLM call runs outside the DB lock

    return app
