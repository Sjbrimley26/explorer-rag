import time

import pytest
from fastapi.testclient import TestClient

from explorer_rag.api import create_app, load_or_create_token
from explorer_rag.embed import HashEmbedder
from explorer_rag.llm import citation_validity, cited_numbers
from explorer_rag.store import Store
from explorer_rag.watch import FolderWatcher, wait_for

TOKEN = "t" * 20
H = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def docs(tmp_path):
    d = tmp_path / "docs"
    d.mkdir()
    (d / "bread.txt").write_text("Sourdough bread needs a starter, flour, water and salt.")
    (d / "space.md").write_text("The rover drilled rock samples on the red planet Mars.")
    return d


def make(tmp_path, chat=None, watcher=None):
    e = HashEmbedder()
    s = Store(tmp_path / "i.sqlite", e.name, e.dim, shared=True)
    app = create_app(s, e, TOKEN, chat=chat, watcher_factory=watcher)
    return TestClient(app, base_url="http://127.0.0.1:8765"), s


def test_auth_and_host_guard(tmp_path):
    c, _ = make(tmp_path)
    assert c.get("/health").json() == {"ok": True}
    assert c.get("/status").status_code == 401
    assert c.get("/status", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/status", headers=H).status_code == 200
    bad = c.get("/health", headers={"Host": "evil.example.com"})
    assert bad.status_code == 403  # DNS-rebinding guard


def test_folder_index_search_and_scope(tmp_path, docs):
    c, _ = make(tmp_path)
    assert c.post("/folders", json={"path": str(docs / "nope")}, headers=H).status_code == 400
    r = c.post("/folders", json={"path": str(docs)}, headers=H)
    assert r.status_code == 200 and r.json()["added"] == 2
    hits = c.post("/search", json={"query": "sourdough starter", "top": 3}, headers=H).json()["hits"]
    assert hits[0]["path"].endswith("bread.txt")
    # a folder outside the registered scopes is refused
    out = c.post("/search", json={"query": "x", "folder": str(tmp_path)}, headers=H)
    assert out.status_code == 403
    ok = c.post("/search", json={"query": "mars rover", "folder": str(docs)}, headers=H)
    assert ok.status_code == 200 and ok.json()["hits"]
    assert c.request("DELETE", "/folders", json={"path": str(docs)}, headers=H).json()["removed_files"] == 2
    assert c.get("/status", headers=H).json()["files"] == 0


def test_ask_with_and_without_llm(tmp_path, docs):
    def good(messages):
        assert "Excerpts" in messages[1]["content"]
        return "Sourdough needs a starter [1]."

    c, _ = make(tmp_path, chat=good)
    c.post("/folders", json={"path": str(docs)}, headers=H)
    r = c.post("/ask", json={"question": "what does sourdough need?"}, headers=H).json()
    assert r["llm_up"] and r["citations"]["valid"] and r["sources"]

    def down(messages):
        raise ConnectionError("llm down")

    (tmp_path / "b").mkdir()
    c3, _ = make(tmp_path / "b", chat=down)
    c3.post("/folders", json={"path": str(docs)}, headers=H)
    r = c3.post("/ask", json={"question": "sourdough"}, headers=H).json()
    assert not r["llm_up"] and r["answer"] is None and r["sources"]  # retrieval survives


def test_citation_validity():
    assert cited_numbers("a [1] b [2, 3] c [1][4]") == [1, 2, 3, 1, 4]
    assert citation_validity("yes [1][2]", 3)["valid"]
    v = citation_validity("yes [7]", 3)
    assert not v["valid"] and v["invalid"] == [7]
    assert not citation_validity("no citation", 3)["valid"]
    assert citation_validity("not found in these files", 3)["refused"]


def test_token_file_created_once_owner_only(tmp_path):
    p = tmp_path / "sub" / "token"
    t1 = load_or_create_token(p)
    assert len(t1) >= 32 and load_or_create_token(p) == t1
    assert oct(p.stat().st_mode & 0o777) == "0o600"


def test_watcher_incremental_index(tmp_path, docs):
    c, store = make(tmp_path, watcher=lambda re: FolderWatcher(re, quiet=0.3))
    c.post("/folders", json={"path": str(docs)}, headers=H)
    try:
        assert store.stats()["files"] == 2
        (docs / "new.txt").write_text("Tide tables for harbour pilots.")
        assert wait_for(lambda: store.stats()["files"] == 3, 10)
        (docs / "bread.txt").unlink()
        assert wait_for(lambda: store.stats()["files"] == 2, 10)
        hits = c.post("/search", json={"query": "harbour tide pilots"}, headers=H).json()["hits"]
        assert hits[0]["path"].endswith("new.txt")
    finally:
        c.app.state.watcher.stop()
        time.sleep(0.1)
