"""Administracja bazą: migracje (DATA-08)."""

from __future__ import annotations

from alembic import command
from alembic.config import Config


def alembic_config(db_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", "realestate:migrations")
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def upgrade(db_url: str, revision: str = "head") -> None:
    """Zastosuj migracje do wskazanej rewizji (domyślnie najnowszej)."""
    command.upgrade(alembic_config(db_url), revision)


def check(db_url: str) -> None:
    """Rzuca wyjątek, jeśli modele różnią się od schematu po migracjach."""
    command.check(alembic_config(db_url))
