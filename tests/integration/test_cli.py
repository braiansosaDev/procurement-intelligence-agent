import json

import pytest

from app.cli import main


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
