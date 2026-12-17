from pathlib import Path

import pytest

from app.infrastructure.policy_store import PolicyStore


@pytest.fixture
def store():
    return PolicyStore.from_directory(Path("data/policies"))


def test_loads_four_policies_with_sections(store):
    ids = {f.policy_id for f in store.fragments}
    assert ids == {"POL-001", "POL-002", "POL-003", "POL-004"}
    assert all(sum(f.policy_id == pid for f in store.fragments) >= 2 for pid in ids)


def test_search_ranks_matching_policy_first(store):
    assert store.search("cantidad recibida")[0].fragment.policy_id == "POL-002"
    assert store.search("factura duplicada")[0].fragment.policy_id == "POL-003"


def test_search_ignores_accents(store):
    assert store.search("recepción")[0].fragment.ref == store.search("recepcion")[0].fragment.ref


def test_search_without_matches(store):
    assert store.search("") == []
    assert store.search("de la y") == []
    assert store.search("xyzzy") == []


def test_search_limit_bounds(store):
    assert len(store.search("factura", limit=2)) <= 2
    with pytest.raises(ValueError):
        store.search("factura", limit=0)
    with pytest.raises(ValueError):
        store.search("factura", limit=11)


def test_get_by_ref(store):
    assert store.get("POL-004#1").policy_id == "POL-004"
    assert store.get("POL-999#1") is None


def test_file_name_must_match_policy_id(tmp_path):
    (tmp_path / "POL-009.md").write_text("# POL-001 — X\n\n## 1. A\n\ntexto\n", encoding="utf-8")
    with pytest.raises(ValueError):
        PolicyStore.from_directory(tmp_path)
