# explorer-rag — SPEC (DRAFT v0.1, 2026-11-30)

Semantic search and "ask this folder" for Windows File Explorer, fully local, hybrid retrieval first,
a small llama.cpp model only for answer synthesis. Public GitHub portfolio project (applied-AI/RAG
engineering). Source notes: `~/windows-explorer-rag-summary.txt` (a Gemini chat; treat as ideas, not facts).

This is a draft. Later phases get revisited after phase 1 has been lived with; it is not a contract.

## 1. Goal and scope

Goal: a project a hiring manager can clone, install on a normal Windows 11 laptop in a few minutes,
and see working — with a published, reproducible retrieval evaluation that shows hybrid beats either
half alone. The eval numbers and the clean architecture are the deliverable as much as the app.

v1 (in scope)
- Background daemon (Python 3.12, FastAPI) that indexes chosen folders: PDF, docx, txt, md, html, csv.
  No xlsx, no OCR/images in v1.
- Hybrid retrieval: SQLite FTS5 (BM25) + sqlite-vec (bge-small-en-v1.5 via FastEmbed/ONNX, CPU),
  fused with reciprocal rank fusion. No LLM anywhere in the retrieval path.
- Incremental indexing (watchdog + content hash), folder scoping, per-file citations with page/offset.
- Explorer integration via registry context-menu verbs ("Search by meaning here", "Ask this folder")
  on Directory and Directory\Background, plus a global hotkey, each launching a small popup UI.
- "Ask this folder": top-k chunks -> llama-server (model configurable) -> answer with numbered
  citations that link to files. Optional; search works with no LLM installed.
- Per-user installer that bundles the Python runtime (no Python install needed), installs to
  %LOCALAPPDATA%, registers the verbs, starts the daemon at logon, and has a clean uninstall.
- Evaluation harness (section 7) and a README with the numbers.

Phase 2 (explicitly not v1)
- Native Windows 11 top-level context menu (IExplorerCommand + sparse MSIX), own card.
- Preview-pane summaries, related-files panel, query rewriting by the LLM, OCR, xlsx, non-English.

## 2. Decisions already made — do not re-litigate

| # | Decision | Why |
|---|---|---|
| D1 | Purpose: showcase applied-AI/RAG engineering (eval numbers, clean architecture) for the job search | Interview answer 2026-11-30; drives the weight on the eval harness |
| D2 | v1 Explorer integration = registry context-menu verbs + hotkey popup; native Win11 menu is a later optional card | Interview answer; zero C#/C++ for v1 |
| D3 | Daemon = Python 3.12 + FastAPI, shipped with an installer that bundles the runtime | Interview answer; layman must be able to install it |
| D4 | LLM is optional and only for "Ask this folder" synthesis with citations; model is a config value | Interview answer; keeps search sub-second and testable without a model |
| D5 | Public repo `Sjbrimley26/explorer-rag` (name changeable in P1), MIT license, no personal data or real documents ever committed | Interview answer |
| D6 | Never load Python or llama.cpp inside explorer.exe; the shell side only launches a process or sends one HTTP/pipe call | Gemini notes; the standard Explorer stability rule |
| D7 | Retrieval is hybrid BM25 + dense with RRF; the LLM never gates retrieval | Gemini notes + keeps the eval honest |
| D8 | Test machine is test-laptop (Win 11, 16 GB RAM, i5-1145G7, integrated GPU, no CUDA). Spencer runs every Windows command himself | Interview answer. So the product must work on CPU, and install steps must be copy-pasteable by a layman |
| D9 | Build and test everything platform-neutral (indexer, store, search, eval, API) on Fedora with pytest; only the shell, popup, tray, installer and hotkey need Windows | Lets a backlog worker do most of the work unattended |
| D10 | Test corpora: BEIR (SciFact, NFCorpus) for nDCG@10, plus a mixed-format Wikipedia corpus built from SQuAD v1.1 dev articles + ~2,000 distractor articles | Standard published benchmarks are checkable against known numbers; Wikipedia gives broad topics and a layman-friendly demo. Both are CC BY-SA/CC BY-SA-ish: the repo ships download scripts, never the data |
| D11 | Models are not hard-coded. Default embedding bge-small-en-v1.5. Default LLM chosen in P0 from what actually exists and runs on the i5 iGPU/CPU | The "LFM3-1.7B" in the Gemini notes is unverified (the last Liquid family I can confirm is LFM2) |

## 3. Architecture

    Explorer right-click / hotkey
        |  pythonw popup.exe "%V"           (registry verb; a separate process)
        v
    Popup UI (pywebview or PySide6)  --HTTP-->  Daemon (FastAPI on 127.0.0.1:<port>, tray icon)
                                                  |- watcher: watchdog -> queue -> extract -> chunk -> embed -> store
                                                  |- store: one SQLite file (FTS5 + sqlite-vec + file/chunk tables)
                                                  |- search: BM25 + vector -> RRF -> citations
                                                  `- llm client -> llama-server (optional, localhost, started on demand)

Layout (library first, UI thin):

    explorer-rag/
      src/explorer_rag/{extract,chunk,embed,store,search,watch,api,llm,config}.py
      src/explorer_rag/cli.py        # `explorer-rag index|search|ask|serve|eval`
      ui/                            # popup + tray
      shell/                         # registry verbs, installer scripts
      eval/                          # corpus builders, qrels, runner, results/
      tests/ docs/ kb/ SPEC.md README.md LICENSE

Network: the daemon binds 127.0.0.1 only. Nothing leaves the machine. The only downloads are models
and (for eval) public datasets, from the user's own explicit command.

## 4. Security and privacy requirements (every phase)

- Bind to loopback only; reject non-loopback Host headers; random per-install token on mutating endpoints.
- No telemetry, no network calls except model download and eval-data download, both opt-in.
- Index lives under %LOCALAPPDATA%\explorer-rag; the user can wipe it from the tray.
- Respect scope: only folders the user added; never follow junctions out of scope; skip hidden/system.
- Repo hygiene: a leak scan (no real documents, usernames, hostnames, tokens, home paths) runs before
  the first push and in CI.
- Secrets never in git, chat or logs. Pushing to GitHub needs the `gh` login already present for
  Sjbrimley26; creating the public repo and the first push happen only after the leak scan passes.

## 5. Data model

One SQLite file, schema created by an idempotent migration in `store.py` (versioned `PRAGMA user_version`).
Tables: `files(id, path, size, mtime, sha256, status)`, `chunks(id, file_id, ord, text, page, start, end)`,
`chunks_fts` (FTS5 external-content on chunks.text), `chunks_vec` (sqlite-vec, dim from the model),
`meta(key, value)` incl. embedding model name + dim; a model change triggers a full re-embed, never a mix.

## 6. Behaviour and failure paths

- Index is idempotent: unchanged hash = no work; deleted file = rows removed; renamed = re-pointed by hash.
- A file that fails extraction is recorded `status=error` with a reason and skipped; one bad PDF never stops a run.
- Indexing is throttled (low priority, N-1 cores) so the laptop stays usable.
- Search with the LLM down still returns results; "Ask" with the LLM down says so and shows the top chunks.
- Answers must cite chunk numbers; the prompt tells the model to say "not found in these files" instead of guessing.
  The eval checks citation validity (every cited number exists in the supplied context).

## 7. Evaluation (the portfolio centrepiece)

- Metrics: nDCG@10 and recall@10 for BM25-only, dense-only, hybrid-RRF on BEIR SciFact and NFCorpus;
  recall@k (article level and paragraph level) on the Wikipedia corpus using SQuAD questions;
  p50/p95 query latency; index throughput (files/min, chunks/min) and index size on test-laptop;
  for Ask: citation validity rate and an answer-in-context rate on a held-out question subset.
- Reproducible: one command per corpus, fixed seeds, dataset versions and SHA256s recorded in `eval/results/`.
- Report published reference numbers for the same embedding model next to ours and say plainly if we differ.
- Label anything tuned on a question set as a regression set, not held-out (fusion constant, chunk size
  are tuned on SciFact dev split only and reported on the others).
- Mixed-format Wikipedia corpus: render the same article to md, txt, html, docx and PDF in rotation so extraction
  quality is part of what is measured.

## 8. Phases

One session each. P1-P4 run on Fedora and are safe for an unattended worker. P5-P7 need Windows steps that
Spencer runs on test-laptop; the session writes the commands and he pastes the output back. Phases that
touch the same files are serialized.

| Phase | Scope | Done when (real output shown) | Depends on |
|---|---|---|---|
| P0 | Decisions check: confirm which small LLM exists and runs on the i5 (llama.cpp Vulkan/CPU build, tokens/s expectation), confirm FastEmbed + sqlite-vec wheels exist for Windows py3.12, confirm Defender-friendly bundling route (embedded-python zip + Inno Setup vs PyInstaller) | A short findings note in `kb/findings/` with the chosen default LLM (name, license, GGUF source, size), wheel availability table, installer choice; each claim has a URL read that day | none |
| P1 | Repo scaffold: git, `pyproject.toml`, MIT LICENSE, README stub, CI (lint + pytest), `kb/` OKF bundle, vault hub link, leak-scan script; create the public GitHub repo and push only after the scan passes | `gh repo view` output, green CI run URL, leak-scan output | P0 |
| P2 | Core library: extract (PDF/docx/txt/md/html/csv), chunker, embedder, store, hybrid search, CLI `index/search`; unit tests on synthetic fixtures | pytest output; `explorer-rag index` + `search` demo on a synthetic folder with RRF scores shown | P1 |
| P3 | Eval harness + corpus builders (BEIR, Wikipedia mixed-format); run BM25/dense/hybrid on Fedora | `eval/results/*.json` and a table in `docs/EVAL.md`; reference-number comparison; Wikipedia corpus built by script (not committed) | P2 |
| P4 | Daemon: watcher, incremental indexing, FastAPI endpoints, token auth, LLM client + "ask" with citations and the citation-validity check | API tests (pytest), ask demo against a local seat on the Fedora router, citation-validity number | P2 (P3 optional) |
| P5 | Windows UI + shell: popup, tray, registry verbs, hotkey, per-user install/uninstall scripts | Spencer runs the scripted steps on test-laptop; pasted output + a screenshot of the popup from the context menu | P4 |
| P6 | Installer: bundled runtime, Inno Setup (or chosen route), first-run model download with progress, clean uninstall; test on test-laptop from a fresh state | Installer .exe built by CI or a script; test-laptop install/uninstall transcript; time-to-first-search | P5 |
| P7 | Windows measurements and README: eval run on test-laptop (latency, throughput, RAM), screenshots/GIF, final README, release v0.1.0 | README with numbers; GitHub release URL; fresh-clone smoke test | P3, P6 |
| P8 (optional) | Native Win11 menu (IExplorerCommand + sparse MSIX) | Item visible in the top-level menu on test-laptop | P7 |

## 9. Handoff prompt (paste into each session)

> Read `~/src/explorer-rag/SPEC.md`, especially section 2 (decisions) and the phase table. Do phase <N> only.
> Back up anything you replace. Keep secrets, personal paths and real documents out of git, chat and logs.
> Do not push to GitHub before the leak scan passes in that session. Spencer runs all Windows commands:
> write copy-pasteable steps and wait for his output; do not claim a Windows result you did not see.
> Show real Done-when output. Update `kb/` (concept, log line, index), tick the phase box on backlog card
> `explorer-rag-build` and add a dated Notes bullet, using `board.py` only for column moves. Write a
> one-line retro, then STOP.

## 10. Open questions

1. (P0) Which small LLM is the default, and does a CPU/Vulkan llama.cpp build give usable speed on the i5-1145G7? Blocks P4's default, P7 numbers.
2. (P1) Final repo name; `explorer-rag` is a placeholder. Blocks the GitHub create step.
3. (P6) Code signing: unsigned installers trigger SmartScreen. Accept the warning and document it, or buy a cert later? Blocks nothing in v1 if documented.
4. (P3) Wikipedia source: HF `wikimedia/wikipedia` dump slice vs the Wikimedia dumps site directly. Pick whichever has a pinned, hash-checkable file; decide in P3.
