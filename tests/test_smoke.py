import explorer_rag
from explorer_rag.cli import main


def test_version():
    assert explorer_rag.__version__ == "0.0.1"


def test_cli_runs(capsys):
    assert main([]) == 0
    assert "explorer-rag" in capsys.readouterr().out
