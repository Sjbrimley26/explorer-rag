"""Ask eval: citation validity and answer-in-context on the mixed-format Wikipedia corpus.

Usage: python eval/ask_eval.py --llm-url http://127.0.0.1:8090/v1 --llm-model <seat> [--questions 60]

Reuses the corpus and index cached by wiki_eval.py (run that first). Questions come from a seed
different from the retrieval eval's (seed 11 by default) but are drawn from the same SQuAD dev set, so
this is a quality probe, not a held-out benchmark. Prompt and top-k were not tuned on it.

Metrics (per question, hybrid retrieval, top-6 chunks):
- context_has_answer: gold answer string appears (normalised) in the supplied chunks.
- citation_valid: answer cites at least one [n] and every cited n exists in the context (SPEC section 6).
- refused: the model said "not found in these files".
- answer_correct_strict: gold answer string appears (normalised) in the model's answer
  (strict string match, an undercount for paraphrases).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from wiki_eval import CACHE, RESULTS, build_corpus, norm, pick_questions

from explorer_rag.embed import DEFAULT_MODEL, FastEmbedder
from explorer_rag.llm import ask, http_chat
from explorer_rag.store import Store


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-url", required=True)
    ap.add_argument("--llm-model", required=True)
    ap.add_argument("--questions", type=int, default=60)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--distractors", type=int, default=200)
    ap.add_argument("--corpus-seed", type=int, default=7)
    ap.add_argument("--top", type=int, default=6)
    a = ap.parse_args()

    root = CACHE / f"wiki-corpus-{a.distractors}-s{a.corpus_seed}"
    dev, _, _ = build_corpus(root, a.distractors, a.corpus_seed)
    qs = pick_questions(dev, a.questions, a.seed)
    emb = FastEmbedder(DEFAULT_MODEL)
    db = CACHE / f"wiki-{a.distractors}-s{a.corpus_seed}-{emb.name.replace('/', '_')}.db"
    store = Store(db, emb.name, emb.dim)
    chat = http_chat(a.llm_url, a.llm_model, timeout=300)

    n = ctx = valid = refused = correct = llm_fail = nonref = valid_nonref = 0
    secs = []
    for _title, q, answers in qs:
        t0 = time.time()
        out = ask(store, emb, q, chat=chat, top=a.top)
        secs.append(time.time() - t0)
        n += 1
        golds = [norm(x) for x in answers if norm(x)]
        ctx += any(g in norm(s["text"]) for s in out["sources"] for g in golds)
        if not out["llm_up"]:
            llm_fail += 1
            continue
        c = out["citations"]
        valid += c["valid"]
        refused += c["refused"]
        if not c["refused"]:
            nonref += 1
            valid_nonref += c["valid"]
        correct += any(g in norm(out["answer"]) for g in golds)
    secs.sort()
    answered = max(n - llm_fail, 1)
    res = {
        "dataset": "squad-v1.1-wikipedia-mixed (cached eval corpus)",
        "model": a.llm_model,
        "embedder": DEFAULT_MODEL,
        "questions": n,
        "question_seed": a.seed,
        "top_k_context": a.top,
        "llm_failures": llm_fail,
        "context_has_answer": round(ctx / n, 4),
        "citation_valid_rate": round(valid / answered, 4),
        "citation_valid_among_non_refused": round(valid_nonref / max(nonref, 1), 4),
        "refused_rate": round(refused / answered, 4),
        "answer_correct_strict": round(correct / answered, 4),
        "seconds_per_question_p50": round(secs[n // 2], 1),
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "ask.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
