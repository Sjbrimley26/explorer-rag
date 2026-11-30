"""BEIR evaluation: BM25 vs dense vs hybrid through the real library path.

Usage: python eval/beir_eval.py scifact|nfcorpus [--limit-queries N]
Downloads the public BEIR zip (SHA256 pinned below), indexes every document with the library's
chunker/store/embedder, runs the test-split queries per mode and writes eval/results/<name>.json.
Scores are document-level: chunk hits collapse to their best-ranked document.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import time
import urllib.request
import zipfile
from pathlib import Path

from explorer_rag.chunk import chunk_text
from explorer_rag.embed import DEFAULT_MODEL, FastEmbedder
from explorer_rag.search import search
from explorer_rag.store import Store

BASE = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/{}.zip"
SHA256 = {
    "scifact": "536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165",
    "nfcorpus": "efe5be03f8c5b86a5870102d0599d227c8c6e2484328e68c6522560385671b0b",
}
CACHE = Path.home() / ".cache" / "er-eval"
RESULTS = Path(__file__).parent / "results"
MODES = ("bm25", "dense", "hybrid")


def fetch(name: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    z = CACHE / f"{name}.zip"
    if not z.exists():
        urllib.request.urlretrieve(BASE.format(name), z)
    digest = hashlib.sha256(z.read_bytes()).hexdigest()
    if digest != SHA256[name]:
        raise SystemExit(f"{name}: sha256 mismatch ({digest})")
    out = CACHE / name
    if not out.exists():
        with zipfile.ZipFile(z) as zf:
            zf.extractall(CACHE)
    return out


def load(d: Path):
    corpus = {}
    for line in (d / "corpus.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        corpus[r["_id"]] = (r.get("title", "") + "\n" + r.get("text", "")).strip()
    queries = {}
    for line in (d / "queries.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        queries[r["_id"]] = r["text"]
    qrels: dict[str, dict[str, int]] = {}
    with open(d / "qrels" / "test.tsv", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if int(row["score"]) > 0:
                qrels.setdefault(row["query-id"], {})[row["corpus-id"]] = int(row["score"])
    return corpus, queries, qrels


def build_index(corpus, embedder, db_path) -> Store:
    store = Store(db_path, embedder.name, embedder.dim)
    ids = list(corpus)
    pending = []  # (doc_id, chunks)
    for did in ids:
        pending.append((did, chunk_text(corpus[did])))
    flat = [c.text for _, cs in pending for c in cs]
    vecs = embedder.embed(flat)
    i = 0
    for did, cs in pending:
        fid = store.upsert_file(did, 0, 0.0, did)
        store.add_chunks(fid, cs, vecs[i : i + len(cs)])
        i += len(cs)
    store.commit()
    return store


def ndcg_at(ranked, rel, k):
    dcg = sum(rel.get(d, 0) / math.log2(i + 2) for i, d in enumerate(ranked[:k]))
    ideal = sorted(rel.values(), reverse=True)[:k]
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    return dcg / idcg if idcg else 0.0


def recall_at(ranked, rel, k):
    return len(set(ranked[:k]) & set(rel)) / len(rel)


def evaluate(store, embedder, queries, qrels, mode):
    nd, r10, r100 = [], [], []
    for qid, rel in qrels.items():
        if qid not in queries:
            continue
        hits = search(store, embedder, queries[qid], top=300, mode=mode, pool=300)
        ranked, seen = [], set()
        for h in hits:
            if h["path"] not in seen:
                seen.add(h["path"])
                ranked.append(h["path"])
        nd.append(ndcg_at(ranked, rel, 10))
        r10.append(recall_at(ranked, rel, 10))
        r100.append(recall_at(ranked, rel, 100))
    n = len(nd)
    return {"ndcg@10": sum(nd) / n, "recall@10": sum(r10) / n, "recall@100": sum(r100) / n, "queries": n}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", choices=sorted(SHA256))
    ap.add_argument("--limit-queries", type=int, default=0)
    a = ap.parse_args()
    d = fetch(a.dataset)
    corpus, queries, qrels = load(d)
    if a.limit_queries:
        qrels = dict(list(qrels.items())[: a.limit_queries])
    embedder = FastEmbedder(DEFAULT_MODEL)
    t0 = time.time()
    db = CACHE / f"{a.dataset}-{embedder.name.replace('/', '_')}.db"  # reused: embedding is the slow part
    if db.exists():
        store = Store(db, embedder.name, embedder.dim)
        if store.stats()["files"] != len(corpus):
            store.close()
            db.unlink()
    if not db.exists():
        store = build_index(corpus, embedder, db)
    t_index = time.time() - t0
    stats = store.stats()
    res = {}
    for mode in MODES:
        t1 = time.time()
        res[mode] = evaluate(store, embedder, queries, qrels, mode)
        res[mode]["seconds"] = round(time.time() - t1, 1)
    store.close()
    out = {
        "dataset": a.dataset,
        "zip_sha256": SHA256[a.dataset],
        "model": DEFAULT_MODEL,
        "docs": len(corpus),
        "chunks": stats["chunks"],
        "chunk_size": 800,
        "rrf_k": 60,
        "index_seconds": round(t_index, 1),
        "results": res,
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{a.dataset}.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
