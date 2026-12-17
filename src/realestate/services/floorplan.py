"""Potencjał podziału z rzutu mieszkania (LLM-08, CALC-11).

Dla mieszkań `split.area_min_m2`–`split.area_max_m2` z rzutem w ogłoszeniu: URL rzutu
z migawki ogłoszenia (Otodom `floorPlans`, inaczej `images[isFloorPlan]`), pobranie obrazka
(pamięć podręczna `data/floorplans/{portal}/{portal_id}.{ext}`, odstęp jak w skanie — decyzja
0005), ocena modelu z widzeniem, zapis w `property.split_*`. Ręczna korekta — nadpisanie
`split_potential` (DATA-02).
"""

from __future__ import annotations

import json
import logging
import random
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import Listing, Property
from realestate.llm.base import ProviderAuthError, ProviderUnavailable
from realestate.llm.floorplan import FloorplanAssessor, assess

from .jobs import checkpoint
from .properties import effective_value

log = logging.getLogger(__name__)

NO_PLAN = "brak rzutu w ogłoszeniu"
EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


@dataclass
class FloorplanResult:
    checked: int = 0  # oceniono przez model
    no_plan: int = 0  # brak rzutu w ogłoszeniu
    skipped_area: int = 0  # metraż poza zakresem
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    checked_ids: list[int] = field(default_factory=list)


# --- rzut z migawki -----------------------------------------------------------------------


def floorplan_url(snapshot: dict[str, Any]) -> str | None:
    """Pierwszy rzut: `floorPlans` (lista URL lub obiektów z `url`), inaczej obraz `isFloorPlan`."""
    for x in snapshot.get("floorPlans") or []:
        url = x if isinstance(x, str) else (x or {}).get("url") if isinstance(x, dict) else None
        if url:
            return url
    for img in snapshot.get("images") or []:
        if isinstance(img, dict) and img.get("isFloorPlan"):
            url = img.get("url") or img.get("large") or img.get("medium")
            if url:
                return url
    return None


def _snapshot(cfg: AppConfig, lst: Listing) -> dict[str, Any] | None:
    if not lst.raw_snapshot_ref:
        return None
    path = cfg.snapshot_dir / lst.raw_snapshot_ref
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    return data if isinstance(data, dict) else None


def find_plan(cfg: AppConfig, prop: Property) -> tuple[Listing, str] | None:
    """(ogłoszenie, URL rzutu) — aktywne ogłoszenia najpierw."""
    for lst in sorted(prop.listings, key=lambda x: (not x.active, x.id)):
        snap = _snapshot(cfg, lst)
        url = floorplan_url(snap) if snap else None
        if url:
            return lst, url
    return None


def eligible(cfg: AppConfig, prop: Property) -> bool:
    area = effective_value(prop, "area_m2")
    s = cfg.split
    return area is not None and s.area_min_m2 <= float(area) <= s.area_max_m2


# --- pobieranie obrazka -------------------------------------------------------------------


class ImageFetcher:
    """Pobieranie obrazków rzutów z odstępem jak w skanie (decyzja 0005)."""

    def __init__(self, cfg: AppConfig, sleep: Callable[[float], None] = time.sleep,
                 transport: httpx.BaseTransport | None = None):  # fmt: skip
        self.cfg = cfg
        self._sleep = sleep
        self._n = 0
        self.client = httpx.Client(
            transport=transport, timeout=cfg.scan.timeout_s, follow_redirects=True,
            headers={"User-Agent": cfg.scan.user_agent, "Accept": "image/*"},
        )  # fmt: skip

    def get(self, url: str) -> tuple[bytes, str]:
        if self._n:
            lo, hi = self.cfg.scan.delay_s
            self._sleep(random.uniform(lo, hi))
        self._n += 1
        r = self.client.get(url)
        if r.status_code != 200:
            raise OSError(f"HTTP {r.status_code}")
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        if not ctype.startswith("image/"):
            raise OSError(f"to nie obrazek ({ctype or 'brak typu'})")
        return r.content, EXT.get(ctype, ".jpg")

    def close(self) -> None:
        self.client.close()


def plan_dir(cfg: AppConfig) -> Path:
    return cfg.snapshot_dir.parent / "floorplans"


def _cached(cfg: AppConfig, lst: Listing) -> Path | None:
    d = plan_dir(cfg) / lst.portal
    for p in d.glob(f"{lst.portal_id}.*") if d.is_dir() else []:
        return p
    return None


def load_image(cfg: AppConfig, fetcher, lst: Listing, url: str) -> tuple[bytes, str]:
    path = _cached(cfg, lst)
    if path is not None:
        return path.read_bytes(), path.suffix
    data, ext = fetcher.get(url)
    path = plan_dir(cfg) / lst.portal / f"{lst.portal_id}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data, ext


# --- przebieg -----------------------------------------------------------------------------


def pending_query():
    """Nieocenione aktywne, niescalone nieruchomości."""
    return select(Property).where(
        Property.active.is_(True),
        Property.merged_into_id.is_(None),
        Property.split_checked_at.is_(None),
    )


def _context(prop: Property) -> str:
    parts = []
    for name, label in (("area_m2", "metraż [m²]"), ("rooms", "pokoje")):
        v = effective_value(prop, name)
        if v is not None:
            parts.append(f"{label}: {v}")
    return ("Znane dane: " + ", ".join(parts)) if parts else ""


def analyze_floorplans(
    session: Session,
    cfg: AppConfig,
    assessor: FloorplanAssessor,
    fetcher,
    property_ids: Iterable[int] | None = None,
    *,
    force: bool = False,
    now: datetime | None = None,
) -> FloorplanResult:
    """Oceń rzuty wskazanych nieruchomości (None = nieocenione aktywne, od najnowszych).

    Bez `force` pomija ocenione; metraż poza zakresem pomija zawsze. Limit `llm.max_per_run`
    dotyczy wywołań modelu."""
    now = now or utcnow()
    res = FloorplanResult()
    if property_ids is None:
        q = pending_query().order_by(Property.first_seen_at.desc(), Property.id.desc())
        props = list(session.scalars(q))
    else:
        ids = list(property_ids)
        props = list(session.scalars(select(Property).where(Property.id.in_(ids)))) if ids else []
    for prop in props:
        if res.checked + res.failed >= cfg.llm.max_per_run:
            break
        if not eligible(cfg, prop):
            res.skipped_area += 1
            continue
        if prop.split_checked_at is not None and not force:
            continue
        found = find_plan(cfg, prop)
        if found is None:
            prop.split_potential, prop.split_reason = None, NO_PLAN
            prop.split_floorplan_url, prop.split_raw = None, None
            prop.split_checked_at = now
            res.no_plan += 1
            session.commit()
            continue
        lst, url = found
        try:
            image, ext = load_image(cfg, fetcher, lst, url)
        except (OSError, httpx.HTTPError) as e:
            res.failed += 1
            res.errors.append(f"nieruchomość {prop.id}: rzut {url}: {e}")
            continue
        try:
            out, raw, attempts, errs = assess(assessor, image, ext, _context(prop))
        except (ProviderAuthError, ProviderUnavailable) as e:
            res.errors.append(f"rzut: dostawca LLM niedostępny — {e}")
            log.error("ocena rzutu przerwana: %s", e)
            break
        prop.split_floorplan_url = url
        prop.split_checked_at = now
        prop.split_raw = {"result": raw, "model": assessor.model, "attempts": attempts,
                          "errors": errs or None}  # fmt: skip
        if out is None:
            prop.split_potential, prop.split_reason = None, "odpowiedź modelu niepoprawna"
            res.failed += 1
            res.errors.append(f"nieruchomość {prop.id}: ocena rzutu niezgodna ze schematem")
        else:
            prop.split_potential = out.split_potential if out.is_floorplan else "uncertain"
            prop.split_reason = out.reason if out.is_floorplan else f"to nie rzut: {out.reason}"
            res.checked += 1
            res.checked_ids.append(prop.id)
        session.commit()
        checkpoint()  # JOB-03
    log.info("ocena rzutów: %s", res)
    return res


def make_assessor(cfg: AppConfig, secrets=None) -> FloorplanAssessor:
    return FloorplanAssessor(cfg.llm, cfg.llm.floorplan_model, secrets)
