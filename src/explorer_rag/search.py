"""Hybrid retrieval: BM25 + dense, fused with reciprocal rank fusion (RRF)."""

from __future__ import annotations

RRF_K = 60  # standard constant (Cormack et al. 2009); tuned on a dev split in P3, not here


def rrf(rankings: list[list[int]], k: int = RRF_K) -> list[tuple[int, float]]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def search(store, embedder, query: str, top: int = 10, mode: str = "hybrid", pool: int = 50):
    """Return ``top`` hits as dicts. ``mode`` is bm25, dense or hybrid."""
    rankings = []
    if mode in ("bm25", "hybrid"):
        rankings.append(store.bm25(query, pool))
    if mode in ("dense", "hybrid"):
        rankings.append(store.dense(embedder.embed_query(query), pool))
    if mode not in ("bm25", "dense", "hybrid"):
        raise ValueError(f"unknown mode {mode!r}")
    fused = rrf(rankings)[:top]
    info = store.chunk_info([c for c, _ in fused])
    hits = []
    for cid, score in fused:
        if cid in info:
            hits.append({**info[cid], "score": score})
    return hits
