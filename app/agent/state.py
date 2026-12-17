"""Graph state. Only serializable data: no clients, connections or ORM instances."""

from typing import Annotated

from langgraph.graph import MessagesState


def merge_unique(left: list[str] | None, right: list[str] | None) -> list[str]:
    """Ledger reducer: order of first appearance, no duplicates."""
    return list(dict.fromkeys([*(left or []), *(right or [])]))


class AgentState(MessagesState):
    # Persistent in the thread
    evidence_refs: Annotated[list[str], merge_unique]
    invoice_number: str | None
    reconciliation: dict | None
    # Per run (init_run resets them)
    run_id: str
    tool_rounds: int
    replan_count: int
    outcome: dict | None
    proposal: dict | None
    approval: dict | None
