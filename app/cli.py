"""Command line entry point: seed, reset-demo and reconcile."""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict

from app.application.reconciliation_service import ReconciliationService
from app.config import Settings
from app.domain.errors import AmbiguousInvoiceReferenceError, InvoiceNotFoundError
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


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="Importa las fixtures (idempotente).")
    reset = commands.add_parser("reset-demo", help="Borra y recrea la base de demo.")
    reset.add_argument("--yes", action="store_true", help="Confirma el borrado.")
    reconcile = commands.add_parser("reconcile", help="Concilia una factura.")
    reconcile.add_argument("reference", help="Número de factura, p. ej. FC-00482.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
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
    return asyncio.run(_reconcile(settings, args.reference))


if __name__ == "__main__":
    raise SystemExit(main())
