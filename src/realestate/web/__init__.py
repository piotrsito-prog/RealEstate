"""Strona WWW i REST API (WEB, API) — tylko interfejs; logika w `realestate.services`."""

from .app import create_app

__all__ = ["create_app"]
