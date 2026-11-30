"""Split page text into overlapping, paragraph-aware chunks."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    text: str
    page: int | None
    start: int  # character offset inside the page text
    end: int


def chunk_text(text: str, page: int | None = None, size: int = 800, overlap: int = 120):
    """Greedy windows of at most ``size`` characters, preferring paragraph/sentence/word breaks."""
    if size <= overlap:
        raise ValueError("size must exceed overlap")
    text = text.replace("\r\n", "\n")
    out: list[Chunk] = []
    n = len(text)
    pos = 0
    while pos < n:
        end = min(pos + size, n)
        if end < n:
            window = text[pos:end]
            floor = int(size * 0.5)
            for sep in ("\n\n", "\n", ". ", " "):
                cut = window.rfind(sep)
                if cut >= floor:
                    end = pos + cut + len(sep)
                    break
        piece = text[pos:end].strip()
        if piece:
            out.append(Chunk(piece, page, pos, end))
        if end >= n:
            break
        pos = max(end - overlap, pos + 1)
    return out
