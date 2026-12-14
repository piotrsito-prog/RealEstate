from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from sqlalchemy.orm import Session

from realestate.config import AppConfig, load_config
from realestate.db.session import engine_for, session_factory
from realestate.services import db_admin

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_CONFIG = ROOT / "config.example.yaml"


def write_config(dir_: Path, overrides: dict | None = None) -> Path:
    """Konfiguracja z przykładu, z danymi roboczymi w katalogu testu."""
    data = yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    for key, value in (overrides or {}).items():
        node = data
        *parents, last = key.split(".")
        for p in parents:
            node = node[p]
        node[last] = value
    path = dir_ / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    return write_config(tmp_path)


@pytest.fixture
def cfg(config_file: Path) -> AppConfig:
    return load_config(config_file)


@pytest.fixture
def session(cfg: AppConfig):
    engine = engine_for(cfg)  # tworzy katalog bazy
    db_admin.upgrade(cfg.db_url)
    with session_factory(engine)() as s:
        yield s
    engine.dispose()


@pytest.fixture
def db_session(session: Session) -> Session:
    return session
