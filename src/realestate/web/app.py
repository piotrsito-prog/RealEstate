"""Fabryka aplikacji FastAPI: strony (Jinja2 + htmx) i REST `/api/v1` (WEB, API-01)."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import sessionmaker

from realestate import __version__
from realestate.config import AppConfig

from . import format as fmt

HERE = Path(__file__).parent


def make_templates() -> Jinja2Templates:
    t = Jinja2Templates(directory=HERE / "templates")
    t.env.filters.update(fmt.FILTERS)
    t.env.globals.update(
        FLAG_LABELS=fmt.FLAG_LABELS,
        STATUS_LABELS=fmt.STATUS_LABELS,
        SOURCE_LABELS=fmt.SOURCE_LABELS,
        criteria_query=fmt.criteria_query,
        version=__version__,
    )
    return t


def create_app(cfg: AppConfig, session_factory: sessionmaker | None = None) -> FastAPI:
    """Aplikacja dla konfiguracji `cfg`; bez `session_factory` — baza z konfiguracji."""
    if session_factory is None:
        from realestate.db.session import engine_for
        from realestate.db.session import session_factory as make_factory
        from realestate.services import db_admin

        engine = engine_for(cfg)
        db_admin.upgrade(cfg.db_url)
        session_factory = make_factory(engine)

    app = FastAPI(
        title="RealEstate",
        version=__version__,
        description="Oferty mieszkań, analiza opłacalności — API lokalne (bez logowania, LAN).",
    )
    app.state.cfg = cfg
    app.state.session_factory = session_factory
    app.state.templates = make_templates()
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    from .api import router as api_router
    from .pages import router as pages_router

    app.include_router(api_router)
    app.include_router(pages_router)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/properties", status_code=307)

    return app
