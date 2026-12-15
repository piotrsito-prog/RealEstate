"""Zależności FastAPI: konfiguracja i sesja bazy z `app.state`."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from realestate.config import AppConfig


def get_cfg(request: Request) -> AppConfig:
    return request.app.state.cfg


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def launcher(request: Request):
    """Funkcja uruchamiająca zadanie w tle (JOB-01); w testach podmieniana."""
    fn = request.app.state.launch
    if fn is None:
        from realestate.services.jobs import launch_background

        return launch_background
    return fn
