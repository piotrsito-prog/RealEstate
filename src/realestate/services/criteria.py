"""Zapisane kryteria widoku w plikach YAML (WEB-02; te same pliki — sekcje raportu, REP-02).

Plik `<criteria_dir>/<nazwa>.yaml`: `name`, `filters` (kryteria bez sortowania i stron),
`sort`, `order` i opcjonalnie `sort2`/`order2`, `sort3`/`order3` (dalsze poziomy).
Ostatnio użyte kryteria — `<criteria_dir>/.last.yaml`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from realestate.config import AppConfig
from realestate.portals.base import slugify

from .listing_query import Criteria

LAST_FILE = ".last.yaml"
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")


class CriteriaError(ValueError):
    pass


def safe_name(name: str) -> str:
    """Nazwa pliku z nazwy kryteriów — tylko [a-z0-9-], bez ścieżek."""
    slug = slugify(name or "")
    if not _NAME_RE.match(slug):
        raise CriteriaError(f"Niepoprawna nazwa kryteriów: {name!r}")
    return slug


# sortowanie poza `filters` w pliku; poziomy 2 i 3 tylko gdy ustawione (WEB-02)
SORT_FIELDS = ("sort", "order", "sort2", "order2", "sort3", "order3")


def _path(cfg: AppConfig, name: str) -> Path:
    return cfg.criteria_dir / f"{safe_name(name)}.yaml"


def to_file_data(name: str, c: Criteria) -> dict[str, Any]:
    d = c.view_dict()
    sorting = {k: d.pop(k) for k in SORT_FIELDS}
    defaults = Criteria().view_dict()
    filters = {k: v for k, v in d.items() if v != defaults.get(k)}
    out: dict[str, Any] = {"name": name, "filters": filters}
    out.update({k: v for k, v in sorting.items() if k in ("sort", "order") or v is not None})
    for level in ("2", "3"):  # kierunek dalszego poziomu tylko z jego kluczem
        if out.get("sort" + level) is None:
            out.pop("order" + level, None)
    return out


def from_file_data(data: dict[str, Any]) -> Criteria:
    if not isinstance(data, dict):
        raise CriteriaError("plik kryteriów: oczekiwano mapy")
    filters = dict(data.get("filters") or {})
    for key in SORT_FIELDS:
        if data.get(key) is not None:
            filters[key] = data[key]
    try:
        return Criteria.model_validate(filters)
    except ValidationError as e:
        raise CriteriaError(
            f"plik kryteriów: {e.errors()[0]['loc']}: {e.errors()[0]['msg']}"
        ) from e


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    path.write_text(text, encoding="utf-8")


def _read(path: Path) -> dict[str, Any]:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise CriteriaError(f"{path.name}: błąd YAML: {e}") from e


def list_names(cfg: AppConfig) -> list[str]:
    d = cfg.criteria_dir
    if not d.is_dir():
        return []
    return sorted(p.stem for p in d.glob("*.yaml") if not p.name.startswith("."))


def save(cfg: AppConfig, name: str, c: Criteria) -> str:
    slug = safe_name(name)
    _write(_path(cfg, slug), to_file_data(name, c))
    return slug


def load(cfg: AppConfig, name: str) -> Criteria:
    path = _path(cfg, name)
    if not path.is_file():
        raise FileNotFoundError(f"Brak kryteriów: {name}")
    return from_file_data(_read(path))


def load_file(path: Path) -> Criteria:
    """Plik kryteriów spoza katalogu (np. `report --criteria PLIK`, E4)."""
    return from_file_data(_read(path))


def delete(cfg: AppConfig, name: str) -> bool:
    path = _path(cfg, name)
    if path.is_file():
        path.unlink()
        return True
    return False


def save_last(cfg: AppConfig, c: Criteria) -> None:
    _write(cfg.criteria_dir / LAST_FILE, to_file_data("last", c))


def load_last(cfg: AppConfig) -> Criteria | None:
    path = cfg.criteria_dir / LAST_FILE
    if not path.is_file():
        return None
    try:
        return from_file_data(_read(path))
    except CriteriaError:
        return None  # uszkodzony plik ostatnich kryteriów — domyślne
