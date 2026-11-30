import docx
import pytest
from reportlab.pdfgen import canvas

from explorer_rag.chunk import chunk_text
from explorer_rag.cli import main
from explorer_rag.embed import HashEmbedder
from explorer_rag.extract import ExtractError, extract
from explorer_rag.index import index_folder
from explorer_rag.search import rrf, search
from explorer_rag.store import Store


@pytest.fixture()
def corpus(tmp_path):
    d = tmp_path / "docs"
    d.mkdir()
    (d / "bread.txt").write_text("Sourdough bread needs a starter, flour, water and salt.\n\nBake hot.")
    (d / "space.md").write_text("# Mars\nThe rover drilled rock samples on the red planet.")
    (d / "page.html").write_text(
        "<html><script>x=1</script><body><p>Tide tables for harbour pilots.</p></body></html>"
    )
    (d / "sheet.csv").write_text("name,city\nAda,London\nGrace,Arlington\n")
    document = docx.Document()
    document.add_paragraph("Quarterly invoice reconciliation for the carpentry shop.")
    document.save(d / "memo.docx")
    c = canvas.Canvas(str(d / "paper.pdf"))
    c.drawString(72, 720, "Neural retrieval fuses lexical and dense rankings.")
    c.showPage()
    c.drawString(72, 720, "Second page about reciprocal rank fusion.")
    c.save()
    (d / "broken.pdf").write_bytes(b"not a pdf at all")
    (d / ".hidden.txt").write_text("secret")
    return d


@pytest.fixture()
def store(tmp_path):
    e = HashEmbedder()
    s = Store(tmp_path / "i.sqlite", e.name, e.dim)
    yield s, e
    s.close()


def test_extract_each_format(corpus):
    assert "starter" in extract(corpus / "bread.txt")[0][1]
    assert "script" not in extract(corpus / "page.html")[0][1] and "Tide" in extract(corpus / "page.html")[0][1]
    assert "Grace | Arlington" in extract(corpus / "sheet.csv")[0][1]
    assert "carpentry" in extract(corpus / "memo.docx")[0][1]
    pages = extract(corpus / "paper.pdf")
    assert [p for p, _ in pages] == [1, 2]
    with pytest.raises(ExtractError):
        extract(corpus / "broken.pdf")


def test_chunker_bounds_and_overlap():
    text = ("word " * 600).strip()
    ch = chunk_text(text, size=200, overlap=40)
    assert len(ch) > 5 and all(len(c.text) <= 200 for c in ch)
    assert ch[1].start < ch[0].end  # overlap


def test_rrf_prefers_agreement():
    fused = dict(rrf([[1, 2, 3], [3, 2, 9]]))
    assert fused[2] > fused[1] and fused[3] > fused[9]


def test_index_search_incremental(corpus, store):
    s, e = store
    rep = index_folder(s, e, corpus)
    assert rep.added == 6 and len(rep.errors) == 1  # broken.pdf recorded, hidden skipped
    assert s.stats()["errors"] == 1
    top = search(s, e, "sourdough starter", top=3)
    assert top[0]["path"].endswith("bread.txt")
    pdf = search(s, e, "reciprocal rank fusion", top=3)
    assert pdf[0]["path"].endswith("paper.pdf") and pdf[0]["page"] == 2

    again = index_folder(s, e, corpus)
    assert (again.added, again.updated, again.unchanged) == (0, 0, 7)

    (corpus / "bread.txt").rename(corpus / "loaf.txt")
    (corpus / "space.md").unlink()
    (corpus / "page.html").write_text("<p>Harbour pilots changed the tide tables entirely.</p>")
    rep = index_folder(s, e, corpus)
    assert (rep.renamed, rep.removed, rep.updated) == (1, 1, 1)
    assert search(s, e, "sourdough", top=1)[0]["path"].endswith("loaf.txt")
    assert not [h for h in search(s, e, "rover drilled rock", top=5) if h["path"].endswith("space.md")]


def test_model_change_resets(corpus, tmp_path):
    e = HashEmbedder(32)
    s = Store(tmp_path / "m.sqlite", e.name, e.dim)
    index_folder(s, e, corpus)
    assert s.stats()["chunks"] > 0
    s.close()
    e2 = HashEmbedder(48)
    s2 = Store(tmp_path / "m.sqlite", e2.name, e2.dim)
    assert s2.stats()["chunks"] == 0
    s2.close()


def test_cli_demo(corpus, tmp_path, capsys):
    db = str(tmp_path / "cli.sqlite")
    assert main(["--db", db, "--model", "hash", "index", str(corpus)]) == 0
    assert main(["--db", db, "--model", "hash", "search", "tide tables harbour", "-n", "2"]) == 0
    out = capsys.readouterr().out
    assert "page.html" in out and "errors=1" in out
