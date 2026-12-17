import json
import subprocess
import sys

import pytest

from app.cli import main
from tests.support.agent import ANSWER_482, reconcile_482, submit_482
from tests.support.scripted_model import ScriptedChatModel


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("BUSINESS_DB_PATH", str(tmp_path / "demo.db"))
    monkeypatch.setenv("DATA_DIR", "data")
    return tmp_path


def test_seed_twice(env, capsys):
    assert main(["seed"]) == 0
    assert main(["seed"]) == 0
    assert "suppliers=5" in capsys.readouterr().out


def test_reset_requires_confirmation(env, capsys):
    assert main(["reset-demo"]) == 2
    assert not (env / "demo.db").exists()
    assert main(["reset-demo", "--yes"]) == 0


def test_reconcile_prints_json(env, capsys):
    main(["seed"])
    capsys.readouterr()
    assert main(["reconcile", "FC-00482"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "discrepant"
    kinds = {d["kind"]: d for d in payload["discrepancies"]}
    assert kinds["price_mismatch"]["difference"] == "600000.00"
    assert kinds["price_mismatch"]["difference_pct"] == "5.00"
    assert kinds["quantity_not_received"]["difference"] == "2"


def test_reconcile_unknown_invoice(env, capsys):
    main(["seed"])
    assert main(["reconcile", "FC-99999"]) == 1
    assert "FC-99999" in capsys.readouterr().err


def test_reconcile_ambiguous_invoice(env, capsys):
    main(["seed"])
    assert main(["reconcile", "FC700"]) == 1
    assert "FC-00700" in capsys.readouterr().err


def test_ask_requires_model_configuration(env, capsys):
    main(["seed"])
    capsys.readouterr()
    assert main(["ask", "Investigá FC-00482"]) == 1
    assert "OPENAI" in capsys.readouterr().err


def test_ask_requires_seeded_database(env, capsys):
    assert main(["ask", "Investigá FC-00482"]) == 1
    assert "seed" in capsys.readouterr().err


def test_ask_prints_answer_and_summary(env, capsys, monkeypatch):
    main(["seed"])
    capsys.readouterr()
    model = ScriptedChatModel(script=[reconcile_482(), submit_482()])
    monkeypatch.setattr("app.composition.create_chat_model", lambda settings: model)
    assert main(["ask", "Investigá FC-00482", "--thread", "demo-1"]) == 0
    out = capsys.readouterr().out
    answer, _, block = out.partition("\n\n{")
    assert answer == ANSWER_482
    summary = json.loads("{" + block)
    assert summary["status"] == "completed" and summary["outcome_type"] == "answer"
    assert summary["invoice_number"] == "FC-00482"
    assert summary["reconciliation"] == {"status": "discrepant"}
    assert summary["thread_id"] == "demo-1" and summary["run_id"]
    assert summary["trace_id"] == "sin traza: Langfuse no configurado"
    assert "invoice:FC-00482" in summary["evidence_refs"] and summary["error"] is None


def test_ask_failure_returns_one(env, capsys, monkeypatch):
    main(["seed"])
    capsys.readouterr()
    monkeypatch.setattr(
        "app.composition.create_chat_model", lambda settings: ScriptedChatModel(script=[])
    )
    assert main(["ask", "Hola"]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["error"]["code"] == "internal_error"
    assert captured.err.strip() != ""


def test_cli_output_is_utf8_when_piped(env):
    """Piped stdout (as in Git Bash) must not fall back to cp1252."""
    subprocess.run([sys.executable, "-m", "app.cli", "seed"], check=True, capture_output=True)
    out = subprocess.run(
        [sys.executable, "-m", "app.cli", "reconcile", "FC-00820"], capture_output=True, check=True
    ).stdout
    text = out.decode("utf-8")  # raises if cp1252 bytes were written
    assert json.loads(text)["discrepancies"]
    assert any(ord(char) > 127 for char in text)  # the output does contain accented text
