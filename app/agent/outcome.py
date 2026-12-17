"""Final result contract: the model delivers it through the ``submit_outcome`` tool."""

from typing import Any, Literal, Self

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent.prompts import FALLBACK_UNABLE_ANSWER

SUBMIT_OUTCOME_TOOL_NAME = "submit_outcome"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Clarification(_Strict):
    question: str = Field(description="Pregunta concreta para el usuario, en español.")
    options: list[str] = Field(default_factory=list, max_length=5)


class ProposedAction(_Strict):
    type: Literal["create_incident"]
    invoice_number: str
    category: Literal["reconciliation_discrepancy", "duplicate_invoice", "supplier_blocked"]
    reason: str


class SubmitOutcome(_Strict):
    answer: str = Field(min_length=1, max_length=4000, description="Respuesta en español.")
    outcome_type: Literal["answer", "needs_input", "proposed_action", "unable_to_complete"]
    invoice_number: str | None = None
    evidence_refs: list[str] = Field(default_factory=list, max_length=30)
    clarification: Clarification | None = None
    proposed_action: ProposedAction | None = None

    @model_validator(mode="after")
    def _check_cross_fields(self) -> Self:
        if (self.outcome_type == "needs_input") != (self.clarification is not None):
            raise ValueError("clarification es obligatorio si y sólo si outcome_type=needs_input.")
        if (self.outcome_type == "proposed_action") != (self.proposed_action is not None):
            raise ValueError(
                "proposed_action es obligatorio si y sólo si outcome_type=proposed_action."
            )
        return self


async def _never_executed(**_: Any) -> None:
    raise RuntimeError("submit_outcome no se ejecuta: el nodo validate lo interpreta.")


def build_submit_outcome_tool() -> BaseTool:
    """Control tool: its call carries the final result; the function itself never runs."""
    return StructuredTool.from_function(
        coroutine=_never_executed,
        name=SUBMIT_OUTCOME_TOOL_NAME,
        description=(
            "Entrega el resultado final de la investigación. Llamala siempre al terminar: "
            "con la respuesta en español, el tipo de resultado y las evidencias citadas "
            "(sólo IDs devueltos por las herramientas)."
        ),
        args_schema=SubmitOutcome,
    )


def fallback_unable_outcome(invoice_number: str | None) -> dict[str, Any]:
    outcome = SubmitOutcome(
        answer=FALLBACK_UNABLE_ANSWER,
        outcome_type="unable_to_complete",
        invoice_number=invoice_number,
    )
    return outcome.model_dump(mode="json")
