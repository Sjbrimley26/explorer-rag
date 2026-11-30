# explorer-rag knowledge bundle

- findings/2026-11-30-p0-decisions-check.md: P0 decisions (default LLM, wheels, installer route)

## Log
- 2026-11-30: P0 findings; P1 scaffold (pyproject, MIT, CI, leak scan).
- 2026-11-30: P2 core library (extract, chunk, embed, store, RRF search, CLI index/search); 8 tests pass; semantic hit with zero keyword overlap shown. Dense uses sqlite-vec cosine; HashEmbedder for tests.
- 2026-11-30: P3 eval (BEIR + Wikipedia, docs/EVAL.md). P4 slice 1-2: daemon API (`api.py`: bearer token on all but /health, Host allow-list, folder scope), watcher (`watch.py`, watchdog with polling fallback), `llm.py` ask + citation check, CLI `serve`/`ask`, `eval/ask_eval.py` (citation valid 0.85 overall, 1.00 among non-refused, n=60). 14 tests, CI green. Left in P4: nothing build-side except a live `serve` smoke with a real model on the Windows box; kb concept page still to write.
