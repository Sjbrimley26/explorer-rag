# Architecture (as built, P0-P4)

Pipeline: `extract.py` (pdf via pypdf, docx, txt, md, html, csv) -> `chunk.py` -> `embed.py` (FastEmbed bge-small; HashEmbedder in tests) -> `store.py` (one SQLite file: FTS5 for BM25, sqlite-vec for cosine) -> `search.py` (reciprocal-rank fusion of both lists).
`index.py` does incremental indexing: content hash, rename re-point, error rows instead of crashes.
`watch.py`: watchdog events, debounced, polling fallback when inotify instances run out.
`api.py`: loopback daemon. Bearer token on every endpoint except /health, Host allow-list, folder-scope check, folder add/remove.
`llm.py`: Ask = retrieved chunks + prompt to an OpenAI-compatible server; `citation_validity` checks cited numbers exist. LLM down -> chunks still returned.
CLI: index, search, serve, ask.

Measured (docs/EVAL.md): hybrid beats dense on NFCorpus and Wikipedia, not on SciFact nDCG@10 (wins recall@100). Ask eval n=60: answer-in-context .90, citation valid .85 (1.00 among non-refused).
Known gaps: citation check does not test that the excerpt supports the claim; daemon /ask tested with a stub LLM only; Windows facts unmeasured (explorer-rag-windows card).
