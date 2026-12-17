from app.agent.prompts import SYSTEM_PROMPT


def test_prompt_requires_the_engine_for_every_reconciliation_conclusion():
    # Real eval E04 (2026-12-17): the model applied POL-003 by itself instead of the engine.
    prompt = SYSTEM_PROMPT.lower()
    for conclusion in ("duplicad", "proveedor bloqueado", "precio", "cantidad"):
        assert conclusion in prompt
    assert "no apliques las reglas de las políticas por tu cuenta" in prompt
