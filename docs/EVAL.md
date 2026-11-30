# Evaluation

Three retrieval modes, same index, same chunker (800-char chunks), same embedder
(`BAAI/bge-small-en-v1.5` via FastEmbed):

- **bm25**: SQLite FTS5 only
- **dense**: sqlite-vec cosine only
- **hybrid**: reciprocal rank fusion of the two (k=60)

Raw numbers: `eval/results/*.json`. Harnesses: `eval/beir_eval.py`, `eval/wiki_eval.py`.
BEIR zips are SHA-pinned (hashes in the json). Chunk hits are collapsed to documents (best chunk
wins) before scoring. No tuning was done on any of these sets.

## BEIR (document-level, nDCG@10 / recall@100)

| dataset | docs | queries | bm25 | dense | hybrid |
|---|---|---|---|---|---|
| SciFact | 5183 | 300 | .633 / .873 | **.715** / .943 | .710 / **.958** |
| NFCorpus | 3633 | 323 | .295 / .237 | .341 / .304 | **.350** / **.316** |

recall@10: SciFact .752 / .841 / .836; NFCorpus .148 / .167 / .170 (bm25 / dense / hybrid).

Reading it honestly: dense beats BM25 on both sets. Hybrid does **not** beat dense on SciFact
nDCG@10 (.710 vs .715, within noise for 300 queries) but wins recall@100, and it wins both
metrics on NFCorpus. The case for hybrid here is robustness, not a large gain.
The BM25 numbers are our FTS5 over 800-char chunks, not the BEIR reference BM25, so they are not
directly comparable to published BM25 rows.

## Mixed-format Wikipedia (SQuAD v1.1 dev articles)

48 dev articles plus 200 distractor articles from SQuAD train, written to disk as md, txt,
html, docx and pdf in rotation, then indexed through the real extractors: 248 files, 14282
chunks, 0 extraction errors. 500 seeded dev questions. Article recall = the source file is in the
top-k; paragraph recall = a top-k chunk contains the answer string.

| | bm25 | dense | hybrid |
|---|---|---|---|
| article recall@1 | .884 | .842 | **.906** |
| article recall@5 | .962 | .954 | **.978** |
| article recall@10 | .976 | .964 | **.984** |
| paragraph recall@1 | .722 | .592 | **.722** |
| paragraph recall@5 | .884 | .856 | **.916** |
| paragraph recall@10 | .912 | .908 | **.946** |
| latency p50 / p95 (ms) | 28 / 48 | 33 / 70 | 67 / 133 |

Article recall@5 by format (hybrid): md .972, txt .984, html .988, docx .968, pdf .979. No format
is broken; per-mode numbers are in the json. Latency is from a loaded 4-core box.

## Caveats

- **Distractors:** SPEC D10 called for about 2000 distractor articles; this run uses 200. Embedding
  time dominated (index 1319 s). Absolute recall would be somewhat lower at 2000.
- SQuAD questions are written with the passage in view, so they share vocabulary with it. This
  favours BM25 and makes the dense-vs-BM25 gap smaller than it would be for natural queries.
- Single seed (7) and a single embedder; no confidence intervals.
- Index build is the cost: SciFact 2616 s, NFCorpus 1547 s on a loaded 4-core CPU.

## Reproduce

```
python eval/beir_eval.py scifact      # cached index under ~/.cache/er-eval
python eval/beir_eval.py nfcorpus
python eval/wiki_eval.py
```

## Ask: citation validity (P4)

`python eval/ask_eval.py --llm-url <openai-compatible /v1> --llm-model <name> --questions 60`
(reuses the Wikipedia corpus and index above). 60 SQuAD dev questions (seed 11, same dev set as the
retrieval eval, so a quality probe, not held-out), hybrid top-6 chunks as context, LLM
`spark-agent-16k` served by a local llama.cpp router, temperature 0.1.

| metric | value |
|---|---|
| context contains the gold answer | 0.900 |
| citation valid (cites >=1 [n], every n exists in context) | 0.850 |
| citation valid among non-refused answers | 1.000 |
| refused ("not found in these files") | 0.150 |
| answer contains gold string (strict) | 0.467 |
| seconds per question, p50 | 5.2 |

Caveats: the 0.85 headline is capped by refusals (a refusal carries no citation, so it counts as not
valid); every answer that was not a refusal cited only real excerpt numbers. "Strict" is a substring match
and undercounts paraphrases, so it is a floor, not an accuracy figure. n=60; two runs of the same
command gave 0.867/0.483 and 0.850/0.467, so the model is not bit-reproducible at this setting.
Citation validity checks that the numbers exist, not that the cited excerpt supports the claim.
