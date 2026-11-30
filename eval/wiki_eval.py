"""Mixed-format Wikipedia eval: SQuAD v1.1 dev articles + distractor articles, rendered to md/txt/html/docx/pdf.

Usage: python eval/wiki_eval.py [--distractors 200] [--questions 500] [--seed 7]

Corpus: the 48 SQuAD v1.1 dev articles plus N distractor articles sampled (seeded) from the SQuAD v1.1
train articles (SQuAD text is Wikipedia, CC BY-SA 4.0). Each article is written in rotation as
.md/.txt/.html/.docx/.pdf under a scratch dir, then indexed through the real folder indexer, so extraction
quality is part of what is measured. Data is downloaded, never committed; SHA256s are pinned below.
Questions: a seeded sample of dev questions. Article-level recall@k: the source article's file is in the
top-k distinct files. Paragraph-level recall@k: one of the top-k chunks contains the gold answer string
(whitespace/punctuation/case-normalised, so PDF line breaks do not count against extraction).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import random
import re
import time
import urllib.request
from pathlib import Path

from explorer_rag.embed import DEFAULT_MODEL, FastEmbedder
from explorer_rag.index import index_folder
from explorer_rag.search import search
from explorer_rag.store import Store

BASE = "https://rajpurkar.github.io/SQuAD-explorer/dataset/{}-v1.1.json"
SHA256 = {
    "dev": "95aa6a52d5d6a735563366753ca50492a658031da74f301ac5238b03966972c9",
    "train": "3527663986b8295af4f7fcdff1ba1ff3f72d07d61a20f487cb238a6ef92fd955",
}
CACHE = Path.home() / ".cache" / "er-eval"
RESULTS = Path(__file__).parent / "results"
FORMATS = ("md", "txt", "html", "docx", "pdf")
MODES = ("bm25", "dense", "hybrid")
KS = (1, 5, 10)


def fetch(split: str) -> list:
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{split}-v1.1.json"
    if not p.exists():
        urllib.request.urlretrieve(BASE.format(split), p)
    digest = hashlib.sha256(p.read_bytes()).hexdigest()
    if digest != SHA256[split]:
        raise SystemExit(f"{split}: sha256 mismatch ({digest})")
    return json.loads(p.read_text(encoding="utf-8"))["data"]


def slug(title: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")[:60]


def render(path: Path, fmt: str, title: str, paras: list[str]) -> None:
    if fmt == "md":
        path.write_text(f"# {title}\n\n" + "\n\n".join(paras) + "\n", encoding="utf-8")
    elif fmt == "txt":
        path.write_text(f"{title}\n\n" + "\n\n".join(paras) + "\n", encoding="utf-8")
    elif fmt == "html":
        body = "".join(f"<p>{html.escape(p)}</p>\n" for p in paras)
        path.write_text(
            f"<!doctype html><html><head><title>{html.escape(title)}</title>"
            f"<style>p{{margin:1em}}</style></head><body><h1>{html.escape(title)}</h1>\n{body}</body></html>",
            encoding="utf-8",
        )
    elif fmt == "docx":
        import docx

        d = docx.Document()
        d.add_heading(title, 1)
        for p in paras:
            d.add_paragraph(p)
        d.save(str(path))
    elif fmt == "pdf":
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

        st = getSampleStyleSheet()
        flow = [Paragraph(html.escape(title), st["Heading1"])]
        for p in paras:
            flow += [Paragraph(html.escape(p), st["BodyText"]), Spacer(1, 6)]
        SimpleDocTemplate(str(path), pagesize=letter).build(flow)
    else:
        raise ValueError(fmt)


def norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def build_corpus(root: Path, n_distract: int, seed: int):
    dev = fetch("dev")
    train = fetch("train")
    dev_titles = {a["title"] for a in dev}
    pool = [a for a in train if a["title"] not in dev_titles]
    rng = random.Random(seed)
    distract = rng.sample(pool, n_distract)
    root.mkdir(parents=True, exist_ok=True)
    file_of: dict[str, str] = {}  # dev title -> file path
    fmt_of: dict[str, str] = {}
    for i, art in enumerate(dev + distract):
        fmt = FORMATS[i % len(FORMATS)]
        p = root / f"{i:04d}_{slug(art['title'])}.{fmt}"
        if not p.exists():
            render(p, fmt, art["title"].replace("_", " "), [x["context"] for x in art["paragraphs"]])
        if i < len(dev):
            file_of[art["title"]] = str(p.resolve())
            fmt_of[art["title"]] = fmt
    return dev, file_of, fmt_of


def pick_questions(dev, n: int, seed: int):
    qs = []
    for art in dev:
        for para in art["paragraphs"]:
            for qa in para["qas"]:
                qs.append((art["title"], qa["question"], [a["text"] for a in qa["answers"]]))
    random.Random(seed).shuffle(qs)
    return qs[:n]


def evaluate(store, embedder, questions, file_of, fmt_of, mode):
    art = {k: 0 for k in KS}
    par = {k: 0 for k in KS}
    by_fmt: dict[str, list[int]] = {f: [0, 0] for f in FORMATS}  # [hits@5, total]
    lat = []
    for title, q, answers in questions:
        t0 = time.perf_counter()
        hits = search(store, embedder, q, top=50, mode=mode, pool=100)
        lat.append(time.perf_counter() - t0)
        files, seen = [], set()
        for h in hits:
            if h["path"] not in seen:
                seen.add(h["path"])
                files.append(h["path"])
        gold = file_of[title]
        golds = [norm(a) for a in answers]
        for k in KS:
            art[k] += gold in files[:k]
            par[k] += any(g and g in norm(h["text"]) for h in hits[:k] for g in golds)
        f = fmt_of[title]
        by_fmt[f][1] += 1
        by_fmt[f][0] += gold in files[:5]
    n = len(questions)
    lat.sort()
    return {
        **{f"article_recall@{k}": round(art[k] / n, 4) for k in KS},
        **{f"paragraph_recall@{k}": round(par[k] / n, 4) for k in KS},
        "article_recall@5_by_format": {f: round(h / t, 4) for f, (h, t) in by_fmt.items() if t},
        "latency_p50_ms": round(lat[n // 2] * 1000, 1),
        "latency_p95_ms": round(lat[int(n * 0.95)] * 1000, 1),
        "queries": n,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--distractors", type=int, default=200)
    ap.add_argument("--questions", type=int, default=500)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    root = CACHE / f"wiki-corpus-{a.distractors}-s{a.seed}"
    dev, file_of, fmt_of = build_corpus(root, a.distractors, a.seed)
    questions = pick_questions(dev, a.questions, a.seed)
    embedder = FastEmbedder(DEFAULT_MODEL)
    db = CACHE / f"wiki-{a.distractors}-s{a.seed}-{embedder.name.replace('/', '_')}.db"
    t0 = time.time()
    store = Store(db, embedder.name, embedder.dim)
    rep = index_folder(store, embedder, root)
    t_index = time.time() - t0
    stats = store.stats()
    res = {m: evaluate(store, embedder, questions, file_of, fmt_of, m) for m in MODES}
    store.close()
    out = {
        "dataset": "squad-v1.1-wikipedia-mixed",
        "dev_sha256": SHA256["dev"],
        "train_sha256": SHA256["train"],
        "model": DEFAULT_MODEL,
        "seed": a.seed,
        "dev_articles": len(dev),
        "distractor_articles": a.distractors,
        "formats": list(FORMATS),
        "files": stats["files"],
        "extract_errors": len(rep.errors),
        "chunks": stats["chunks"],
        "index_seconds": round(t_index, 1),
        "results": res,
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "wikipedia.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
