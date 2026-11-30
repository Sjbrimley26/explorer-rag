"""'Ask this folder': retrieve top chunks, ask an OpenAI-compatible server, check the citations.

The LLM is optional. With it down, ``ask`` still returns the retrieved chunks (SPEC section 6).
"""

from __future__ import annotations

import os
import re

from .search import search

SYSTEM = (
    "You answer questions using ONLY the numbered excerpts provided. Cite every claim with the "
    "excerpt number in square brackets, like [2]. If the excerpts do not contain the answer, say "
    "exactly: not found in these files. Never cite a number that is not in the list."
)


def build_prompt(question: str, hits: list[dict]) -> list[dict]:
    ctx = "\n\n".join(f"[{i}] ({h['path']})\n{' '.join(h['text'].split())}" for i, h in enumerate(hits, 1))
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"Excerpts:\n\n{ctx}\n\nQuestion: {question}"},
    ]


def cited_numbers(answer: str) -> list[int]:
    """Numbers cited as [3] or [1, 2] or [1][2]."""
    nums: list[int] = []
    for grp in re.findall(r"\[(\d+(?:\s*,\s*\d+)*)\]", answer):
        nums.extend(int(n) for n in re.findall(r"\d+", grp))
    return nums


def citation_validity(answer: str, n_context: int) -> dict:
    """valid = every cited number exists in the supplied context (SPEC section 6)."""
    cited = cited_numbers(answer)
    bad = [c for c in cited if not 1 <= c <= n_context]
    return {
        "cited": sorted(set(cited)),
        "invalid": sorted(set(bad)),
        "valid": bool(cited) and not bad,
        "refused": "not found in these files" in answer.lower(),
    }


def http_chat(base_url: str, model: str, timeout: float = 120.0, api_key: str | None = None):
    """Return a ``chat(messages) -> str`` callable for an OpenAI-compatible /chat/completions."""
    import httpx

    def chat(messages):
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        r = httpx.post(
            base_url.rstrip("/") + "/chat/completions",
            json={"model": model, "messages": messages, "temperature": 0.1, "max_tokens": 400},
            headers=headers,
            timeout=timeout,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    return chat


def ask(store, embedder, question: str, chat=None, top: int = 6, folder: str | None = None) -> dict:
    hits = search(store, embedder, question, top=top * 4 if folder else top)
    if folder:
        prefix = folder.rstrip("/\\") + os.sep
        hits = [h for h in hits if h["path"].startswith(prefix)][:top]
    out = {"question": question, "sources": hits, "answer": None, "llm_up": False}
    return synthesize(out, chat)


def synthesize(out: dict, chat) -> dict:
    """Fill answer + citation check on a retrieval result; LLM failure leaves the sources intact."""
    if chat is None or not out["sources"]:
        return out
    try:
        answer = chat(build_prompt(out["question"], out["sources"]))
    except Exception as exc:  # noqa: BLE001 - LLM down must never break retrieval
        out["llm_error"] = type(exc).__name__
        return out
    out.update(answer=answer, llm_up=True, citations=citation_validity(answer, len(out["sources"])))
    return out
