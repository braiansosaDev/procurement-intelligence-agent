"""Web interface: static HTML pages and assets served by the API itself (D58)."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

WEB_DIR = Path(__file__).resolve().parents[2] / "web"
STATIC_DIR = WEB_DIR / "static"

router = APIRouter(include_in_schema=False)
static_files = StaticFiles(directory=STATIC_DIR)


@router.get("/")
async def root() -> RedirectResponse:
    return RedirectResponse("/ui")


@router.get("/ui")
async def home() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@router.get("/ui/analista")
async def analyst_page() -> FileResponse:
    return FileResponse(WEB_DIR / "analyst.html")


@router.get("/ui/supervisor")
async def supervisor_page() -> FileResponse:
    return FileResponse(WEB_DIR / "supervisor.html")
