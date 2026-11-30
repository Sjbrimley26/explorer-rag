# P0 decisions check (read 2026-11-30)

Every claim has the URL read on 2026-11-30. Wheel names come from the PyPI JSON API
(`https://pypi.org/pypi/<pkg>/json`, `urls[].filename`).

## 1. Default small LLM

- The "LFM3-1.7B" in the Gemini notes is real. It exists as `LiquidAI/LFM3-1.7B` (update to SPEC D11: the unverified claim is now verified).
  - Model: https://huggingface.co/LiquidAI/LFM3-1.7B ; GGUF: https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF
  - Sizes (tree page): Q4_K_M 1.1 GB, Q5_K_M 1.26 GB, Q6_K 1.43 GB, Q8_0 1.85 GB, QAD-Q4_0 1.05 GB, F16 3.47 GB. NVFP4 (1.28 GB) targets Blackwell GPUs: not for the i5.
  - llama.cpp support: v0.8.0 / b11960 and newer (model card). Recommended sampling: temp 0.1, top_k 50, repeat penalty 1.1.
- **License: LFM Open License v1.0**, not MIT/Apache. https://huggingface.co/LiquidAI/LFM3-1.7B/raw/main/LICENSE
  Commercial use is licensed only while the user's annual revenue is under 10,000,000 USD ("Threshold", section 5). A
  portfolio project and personal use are fine. The model is downloaded by the user on first run, not redistributed in the repo or installer. README must state the licence.
- **Default chosen: `LFM3-1.7B-Q4_K_M.gguf` (1.1 GB).** The model stays a config value (D4/D11). The fallback needing no custom licence is untested here; pick one in P4 if the licence is a concern.
- llama.cpp Windows builds exist: release b12864 (2026-11-30) ships `llama-b12864-bin-win-cpu-x64.zip` and `...-win-vulkan-x64.zip` (https://github.com/ggml-org/llama.cpp/releases, API `releases?per_page=15`). Note `releases/latest` points at v1.1.0 which has no binaries; the installer must resolve the newest `b####` release with assets, or pin a tag.
- **Not verified:** tokens/s on the i5-1145G7 (CPU vs Vulkan on Iris Xe). That needs test-laptop and is a P7 measurement. Do not quote a speed until Spencer pastes it.

## 2. Windows py3.12 wheel availability (win_amd64)

| package | version | Windows py3.12 wheel | licence |
|---|---|---|---|
| fastembed | 0.9.1 | `py3-none-any` (pure) | Apache-2.0 |
| onnxruntime | 1.32.0 | `cp312-cp312-win_amd64` | MIT |
| tokenizers | 0.23.3 | `cp310-abi3-win_amd64` | n/a |
| numpy | 2.5.5 | `cp312-cp312-win_amd64` | BSD-3 |
| py-rust-stemmers | 0.1.8 | `cp312-cp312-win_amd64` | n/a |
| mmh3 | 5.3.1 | `cp312-cp312-win_amd64` | MIT |
| pillow | 13.0.0 | `cp312-cp312-win_amd64` | MIT-CMU |
| sqlite-vec | 0.1.9 | `py3-none-win_amd64` | MIT / Apache-2.0 |
| watchdog | 7.1.1 | `py3-none-win_amd64` | Apache-2.0 |
| fastapi | 0.165.0 | `py3-none-any` | MIT |
| pypdf | 7.2.0 | `py3-none-any` | BSD-3 |
| python-docx | 1.2.0 | `py3-none-any` | MIT |
| pywebview | 6.2.1 | `py3-none-any` | BSD-3 |
| pystray | 0.19.5 | `py2.py3-none-any` | LGPLv3 |
| pymupdf | 2.2 | `cp311-abi3-win_amd64` | AGPL-3.0 or commercial |

Findings:
- Every required dependency installs from a wheel on Windows py3.12: nothing needs a compiler. The ONNX-based embedder runs on CPU, no CUDA.
- **PDF extractor: use pypdf (BSD-3), not PyMuPDF.** PyMuPDF is AGPL-3.0 and would force AGPL on the project or a commercial licence. pypdf is slower and weaker on layout; the eval measures it.
- pystray is LGPLv3: fine when imported as a library, but note it in the README's third-party table. pywebview is BSD.
- fastembed pins onnxruntime to several ranges (`!=1.20.0, <1.24` or `>=1.24.2`); pip will resolve it. P2 should pin exact versions in a lockfile.
- Sources: https://pypi.org/project/fastembed/ , https://pypi.org/project/sqlite-vec/ , https://pypi.org/project/onnxruntime/ plus the JSON API for the others.
- **Not verified:** an actual `pip install` on Windows (Spencer runs those, P6). sqlite-vec also needs the Python `sqlite3` build to allow extension loading; the python.org embeddable zip should be tested for `enable_load_extension` in P6 (fallback: pass the extension DLL path via `sqlite_vec.load`, or the `apsw` build).

## 3. Installer route

- Python's own docs state the embeddable package is "a minimal package of Python suitable for embedding into a larger application" and that Python 3.12 supports Windows 8.1 and newer: https://docs.python.org/3.12/using/windows.html . `python-3.12.10-embed-amd64.zip` exists on python.org (HTTP 200 on a HEAD request today).
- Inno Setup `PrivilegesRequired=lowest` installs without UAC (default is `admin`): https://jrsoftware.org/ishelp/topic_setup_privilegesrequired.htm . That matches D3/Section 1 (per-user install to %LOCALAPPDATA%).
- PyInstaller exes are widely reported as antivirus false positives, including Defender quarantine, and the reports say you cannot fully avoid it without signing/reputation: https://stackoverflow.com/questions/69899867/python-script-distribution-on-windows-options-to-avoid-virus-false-positives , https://www.pythonguis.com/faq/problems-with-antivirus-software-and-pyinstaller/ , https://journal.code4lib.org/articles/18136 . These are anecdotes, not a measured rate.
- **Chosen route: python.org embeddable zip + site-packages from wheels + a small launcher, packaged with Inno Setup (`PrivilegesRequired=lowest`).** It ships no self-extracting bootloader, which is the pattern behind most PyInstaller flags. The installer .exe itself is still unsigned, so SmartScreen shows a warning (SPEC open question 3); document it.
- **Not verified:** that Defender passes this route on test-laptop. That is a P6 test.

## Open items for later phases
- P4: confirm LFM3-1.7B follows "cite chunk numbers" in the prompt (citation-validity number); keep the model swappable.
- P6/P7: tokens/s, sqlite extension loading in the embeddable Python, Defender behaviour.


## Addendum (second pass, same day, merged from a duplicate note)

### 2. llama.cpp on Windows without CUDA

Release b12864 (2026-11-30) ships Windows zips `llama-b12864-bin-win-cpu-x64.zip` and `llama-b12864-bin-win-vulkan-x64.zip`, plus sycl, openvino, and cuda builds. Source: https://api.github.com/repos/ggml-org/llama.cpp/releases (the `/latest` endpoint returns an unrelated v1.1.0 tag carrying only `nightly-tag.txt`, so pin an explicit `bNNNNN` tag).
- Default is the CPU x64 build, since it needs no driver. Vulkan is an opt-in setting to test on the Iris Xe iGPU in P7.
- Pin the tag and record its SHA256 in the installer script.

### 3. Windows py3.12 wheel table

Checked with `win_amd64` files on PyPI for CPython 3.12.

| Package | Version | Windows py3.12 wheel |
|---|---|---|
| sqlite-vec | 0.1.9 | `py3-none-win_amd64` |
| onnxruntime | 1.32.0 | `cp312-cp312-win_amd64` |
| fastembed | 0.9.1 | `py3-none-any`; its pins that need a binary wheel are numpy (cp312 win_amd64), tokenizers (cp310-abi3 win_amd64), mmh3 5.3.1 (cp312 win_amd64), py-rust-stemmers 0.1.8 (cp312 win_amd64), pillow 13.0.0 (cp312 win_amd64) |
| watchdog | 7.1.1 | `py3-none-win_amd64` |
| numpy | 2.5.5 | `cp312-cp312-win_amd64` |
| pymupdf | 2.2 | `cp311-abi3-win_amd64` (abi3, so it works on 3.12) |
| fastapi, uvicorn, huggingface-hub, loguru, pystray | 0.165.0, 0.55.0, 2.5.0, 0.8.0, 0.19.5 | pure-Python wheels |
| pywebview | 6.2.1 | `py3-none-any`; on Windows it requires `pythonnet`, whose wheel is not yet checked (P5) |
| pyside6 | 6.12.0 | `cp310-abi3-win_amd64` (heavier alternative for the popup) |

Result: the retrieval stack installs with no compiler on Windows 11 x64, py3.12. Caveat: install was not run on Windows. That is a P6 check on test-laptop. Embedding model `BAAI/bge-small-en-v1.5` is MIT (https://huggingface.co/api/models/BAAI/bge-small-en-v1.5).

Note: the SPEC's default of FastEmbed pulls `huggingface-hub`; the download-on-first-use behaviour must stay opt-in (Section 4 of the SPEC).

### 4. Installer route: embeddable Python zip + Inno Setup (not PyInstaller)

- CPython documents a zip for application-local distributions: https://docs.python.org/3.12/using/windows.html.
- Inno Setup `PrivilegesRequired=lowest` gives a per-user install with no admin rights into `%LOCALAPPDATA%`; two public projects use that exact pattern: https://github.com/anderescaray/autoclicker/pull/4 and https://github.com/Back-Road-Creative/framegrade/pull/85. Not verified: I could not fetch the Inno Setup docs page for this key (fetch failed), so the first-party citation is still to be read in P6.
- PyInstaller exes are routinely flagged by antivirus heuristics: https://stackoverflow.com/questions/69899867/python-script-distribution-on-windows-options-to-avoid-virus-false-positives. This is what the SPEC worried about; an embeddable-Python tree with plain `.py` files avoids a packed exe. The small launcher `.exe` shims (pythonw popup) are a residual risk to test on test-laptop.
- Unsigned installers still trigger SmartScreen (SPEC open question 3); document it.

### Open items carried forward
- P6: read the Inno Setup docs for `PrivilegesRequired` and `{autopf}` from a first-party page, and test a real install on Defender.
- P5: pick the popup toolkit after checking the `pythonnet` Windows wheel that pywebview needs.
- P7: measure LFM3-1.7B Q4_K_M tokens/s on CPU and on Vulkan.
