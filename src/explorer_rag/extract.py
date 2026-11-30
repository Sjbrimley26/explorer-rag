"""Text extraction for PDF, docx, txt, md, html and csv.

Every extractor returns a list of ``(page, text)`` pairs. ``page`` is 1-based for PDFs and
``None`` for formats without pages. A failing file raises ``ExtractError`` so the indexer can
record it and move on.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

SUPPORTED = {".pdf", ".docx", ".txt", ".md", ".html", ".htm", ".csv"}


class ExtractError(Exception):
    """The file could not be turned into text."""


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _pdf(path: Path):
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return [(i, (p.extract_text() or "")) for i, p in enumerate(reader.pages, start=1)]


def _docx(path: Path):
    import docx

    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return [(None, "\n".join(parts))]


def _html(path: Path):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(_read_text(path), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return [(None, soup.get_text("\n"))]


def _csv(path: Path):
    rows = csv.reader(io.StringIO(_read_text(path)))
    return [(None, "\n".join(" | ".join(r) for r in rows))]


def _plain(path: Path):
    return [(None, _read_text(path))]


_DISPATCH = {
    ".pdf": _pdf,
    ".docx": _docx,
    ".txt": _plain,
    ".md": _plain,
    ".html": _html,
    ".htm": _html,
    ".csv": _csv,
}


def extract(path: Path):
    ext = path.suffix.lower()
    fn = _DISPATCH.get(ext)
    if fn is None:
        raise ExtractError(f"unsupported extension {ext!r}")
    try:
        pages = fn(path)
    except ExtractError:
        raise
    except Exception as exc:  # one bad file must never stop a run
        raise ExtractError(f"{type(exc).__name__}: {exc}") from exc
    return [(pg, t) for pg, t in pages if t and t.strip()]
