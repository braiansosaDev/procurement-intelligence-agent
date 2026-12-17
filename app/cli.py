"""Command line entry point: seed, reset-demo, reconcile and ask."""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any
from uuid import uuid4

from app.agent.runner import AgentRunResult, run_turn
from app.application.reconciliation_service import ReconciliationService
from app.composition import create_agent_app
from app.config import ConfigurationError, Settings
from app.domain.errors import AmbiguousInvoiceReferenceError, InvoiceNotFoundError
from app.infrastructure.checkpoints import delete_checkpoints, open_checkpointer
from app.infrastructure.db.erp_repository import SqlErpRepository
from app.infrastructure.db.session import create_engine, create_schema, create_session_factory
from app.infrastructure.seed import SeedReport, reset_demo, seed_database


def _format_report(report: SeedReport) -> str:
    return "Seed completado: " + ", ".join(f"{name}={n}" for name, n in report.counts.items())


async def _seed(settings: Settings) -> int:
    engine = create_engine(settings.business_db_path)
    try:
        await create_schema(engine)
        report = await seed_database(create_session_factory(engine), settings.data_dir / "fixtures")
        print(_format_report(report))
    finally:
        await engine.dispose()
    return 0


async def _reset_demo(settings: Settings) -> int:
    engine = create_engine(settings.business_db_path)
    try:
        report = await reset_demo(
            engine, create_session_factory(engine), settings.data_dir / "fixtures"
        )
        delete_checkpoints(settings.checkpoints_db_path)  # their threads are gone with the reset
        print(_format_report(report))
    finally:
        await engine.dispose()
    return 0


async def _reconcile(settings: Settings, reference: str) -> int:
    engine = create_engine(settings.business_db_path)
    try:
        service = ReconciliationService(SqlErpRepository(create_session_factory(engine)))
        result = await service.reconcile_invoice(reference)
    except (InvoiceNotFoundError, AmbiguousInvoiceReferenceError) as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        await engine.dispose()
    print(json.dumps(asdict(result), default=str, ensure_ascii=False, indent=2))
    return 0


NO_TRACE_MESSAGE = "sin traza: Langfuse no configurado"


def _run_summary(result: AgentRunResult) -> dict[str, Any]:
    outcome = result.outcome or {}
    summary: dict[str, Any] = {
        "status": result.status,
        "outcome_type": outcome.get("outcome_type"),
        "invoice_number": outcome.get("invoice_number"),
        "evidence_refs": outcome.get("evidence_refs", []),
    }
    if result.reconciliation is not None:
        summary["reconciliation"] = {"status": result.reconciliation["status"]}
    if result.interrupt is not None:
        summary["interrupt"] = result.interrupt
    summary |= {
        "error": result.error,
        "run_id": result.run_id,
        "thread_id": result.thread_id,
        "trace_id": result.trace_id or NO_TRACE_MESSAGE,
    }
    return summary


async def _ask(settings: Settings, message: str, thread_id: str) -> int:
    # Durable checkpoints: running ``ask --thread T`` again continues the same thread.
    async with open_checkpointer(settings.checkpoints_db_path) as checkpointer:
        try:
            app = await create_agent_app(settings, checkpointer=checkpointer)
        except (ConfigurationError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 1
        try:
            result = await run_turn(
                app.graph,
                thread_id=thread_id,
                message=message,
                actor="analyst",
                observability=app.observability,
                recursion_limit=settings.recursion_limit,
            )
        finally:
            await app.aclose()
    if result.outcome is not None:
        print(result.outcome["answer"], end="\n\n")
    elif result.interrupt is not None:
        prompt = result.interrupt.get("question") or result.interrupt.get("message", "")
        print(prompt, end="\n\n")
    if result.error is not None:
        print(result.error["message"], file=sys.stderr)
    print(json.dumps(_run_summary(result), ensure_ascii=False, indent=2))
    return 0 if result.status in ("completed", "interrupted") else 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="Importa las fixtures (idempotente).")
    reset = commands.add_parser("reset-demo", help="Borra y recrea la base de demo.")
    reset.add_argument("--yes", action="store_true", help="Confirma el borrado.")
    reconcile = commands.add_parser("reconcile", help="Concilia una factura.")
    reconcile.add_argument("reference", help="Número de factura, p. ej. FC-00482.")
    ask = commands.add_parser("ask", help="Consulta al agente investigador.")
    ask.add_argument("message", help="Pregunta en español, p. ej. 'Investigá la factura FC-00482'.")
    ask.add_argument("--thread", default=None, help="ID de thread para continuar una conversación.")
    return parser


def _force_utf8_output() -> None:
    """Piped streams default to the locale encoding (cp1252 on Windows); force UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    _force_utf8_output()
    args = _build_parser().parse_args(argv)
    settings = Settings()
    if args.command == "seed":
        return asyncio.run(_seed(settings))
    if args.command == "reset-demo":
        if not args.yes:
            print("Esto borra la base de demo. Repetí con --yes para confirmar.", file=sys.stderr)
            return 2
        return asyncio.run(_reset_demo(settings))
    if not settings.business_db_path.exists():
        print("La base de demo no existe. Ejecutá primero: python -m app.cli seed", file=sys.stderr)
        return 1
    if args.command == "ask":
        return asyncio.run(_ask(settings, args.message, args.thread or uuid4().hex))
    return asyncio.run(_reconcile(settings, args.reference))


if __name__ == "__main__":
    raise SystemExit(main())
