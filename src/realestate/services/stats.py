"""Statystyki bazy (WEB-09): stan (w spoczynku / aktualizowana), baza sprzedaży i najmu,
przyrosty, dzielnice, ostatnie przebiegi, pliki. Jedna struktura dla strony i API."""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import (
    Analysis,
    AnalysisState,
    GeocodeCache,
    JobKind,
    JobLock,
    JobRun,
    JobState,
    Listing,
    LlmResult,
    PriceHistory,
    Property,
    PropertyStatus,
    Rental,
)
from realestate.portals.base import fold

from . import jobs
from .scan import rentals_for_average


def _count(session: Session, model, *where) -> int:
    q = select(func.count()).select_from(model)
    for w in where:
        q = q.where(w)
    return session.scalar(q) or 0


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def _file_size(path: Path) -> int:
    return path.stat().st_size if path.is_file() else 0


def _dir_size(path: Path) -> tuple[int, int]:
    if not path.is_dir():
        return 0, 0
    files = [p for p in path.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


def db_state(session: Session, cfg: AppConfig) -> dict[str, Any]:
    """Stan bazy: „busy” — trwa przebieg (żywy proces), inaczej „idle”."""
    jobs.release_orphans(session, cfg)
    running = []
    for lock in session.scalars(select(JobLock)):
        run = session.get(JobRun, lock.holder_run_id)
        if run is not None and run.state is JobState.RUNNING:
            running.append({
                "id": run.id, "kind": run.kind.value, "trigger": run.trigger.value,
                "progress": run.progress, "started_at": _iso(run.started_at),
                "args": run.args or [], "cancel_requested": run.cancel_requested_at is not None,
            })  # fmt: skip
    files = [cfg.db_path, Path(f"{cfg.db_path}-wal")]
    mtimes = [p.stat().st_mtime for p in files if p.is_file()]
    last_write = (
        datetime.fromtimestamp(max(mtimes)).isoformat(timespec="seconds") if mtimes else None
    )
    return {"state": "busy" if running else "idle", "running": running, "last_write": last_write}


def sale_stats(session: Session, cfg: AppConfig, now: datetime) -> dict[str, Any]:
    p_active = Property.active.is_(True)
    states = dict(
        session.execute(
            select(Property.analysis_state, func.count())
            .where(p_active)
            .group_by(Property.analysis_state)
        ).all()
    )
    by_status = dict(
        session.execute(select(Property.status, func.count()).group_by(Property.status)).all()
    )
    latest = select(Analysis.property_id, func.max(Analysis.computed_at).label("m")).group_by(
        Analysis.property_id
    ).subquery()  # fmt: skip
    on = and_(Analysis.property_id == latest.c.property_id, Analysis.computed_at == latest.c.m)
    current = select(Analysis).join(latest, on)
    analyses = list(session.scalars(current))
    return {
        "properties": _count(session, Property),
        "properties_active": _count(session, Property, p_active),
        "listings": _count(session, Listing),
        "listings_active": _count(session, Listing, Listing.active.is_(True)),
        "details_pending": _count(
            session, Listing, Listing.details_fetched_at.is_(None), Listing.active.is_(True)
        ),
        "analysis": {s.value: states.get(s, 0) for s in AnalysisState},
        "status": {s.value: by_status.get(s, 0) for s in PropertyStatus},
        "analyzed_with_roi": sum(1 for a in analyses if a.roi_pct is not None),
        "opportunities": sum(1 for a in analyses if a.is_opportunity),
        "no_location": _count(session, Property, p_active, Property.lat.is_(None)),
        "new_24h": _count(session, Property, Property.first_seen_at >= now - timedelta(days=1)),
        "new_7d": _count(session, Property, Property.first_seen_at >= now - timedelta(days=7)),
        "price_changes_7d": session.scalar(
            select(func.count())
            .select_from(PriceHistory)
            .join(Listing, Listing.id == PriceHistory.listing_id)
            .where(
                PriceHistory.observed_at >= now - timedelta(days=7),
                PriceHistory.observed_at > Listing.first_seen_at,  # bez pierwszej ceny
            )
        )
        or 0,
        "median_roi_pct": _median([a.roi_pct for a in analyses if a.roi_pct is not None]),
        "newest_listing": _iso(session.scalar(select(func.max(Listing.first_seen_at)))),
        "last_seen": _iso(session.scalar(select(func.max(Listing.last_seen_at)))),
    }


def rent_stats(session: Session, cfg: AppConfig, now: datetime) -> dict[str, Any]:
    by_prec = dict(
        session.execute(
            select(Rental.geo_precision, func.count()).where(Rental.active.is_(True))
            .group_by(Rental.geo_precision)
        ).all()
    )  # fmt: skip
    rents = [r for r in session.scalars(select(Rental.rent).where(rentals_for_average(cfg, now)))
             if r is not None]  # fmt: skip
    return {
        "rentals": _count(session, Rental),
        "rentals_active": _count(session, Rental, Rental.active.is_(True)),
        "for_average": _count(session, Rental, rentals_for_average(cfg, now)),
        "ignored": _count(session, Rental, Rental.ignored.is_(True)),
        "precision": {(k.value if k is not None else "none"): v for k, v in by_prec.items()},
        "locate_pending": _count(
            session, Rental, Rental.geocoded_at.is_(None), Rental.active.is_(True)
        ),
        "new_24h": _count(session, Rental, Rental.first_seen_at >= now - timedelta(days=1)),
        "new_7d": _count(session, Rental, Rental.first_seen_at >= now - timedelta(days=7)),
        "median_rent": _median(rents),
        "newest": _iso(session.scalar(select(func.max(Rental.first_seen_at)))),
    }


def district_stats(session: Session, cfg: AppConfig, now: datetime) -> list[dict[str, Any]]:
    """Przekrój wg dzielnic: oferty sprzedaży, mediana ceny/m², oferty najmu, mediana najmu."""
    rows: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"name": None, "sale": 0, "price_m2": [], "roi": [], "rent": 0, "rents": []}
    )
    q = (
        select(Property.district, Listing.price, Property.area_m2)
        .join(Listing, Listing.property_id == Property.id)
        .where(Listing.active.is_(True), Property.district.is_not(None))
    )
    for district, price, area in session.execute(q):
        d = rows[fold(district)]
        d["name"] = d["name"] or district
        d["sale"] += 1
        if price and area:
            d["price_m2"].append(price / area)
    q = select(Property.district, Analysis.roi_pct).join(Analysis).where(
        Analysis.roi_pct.is_not(None), Property.district.is_not(None)
    )  # fmt: skip
    for district, roi in session.execute(q):
        rows[fold(district)]["roi"].append(roi)
        rows[fold(district)]["name"] = rows[fold(district)]["name"] or district
    q = select(Rental.district, Rental.rent).where(
        rentals_for_average(cfg, now), Rental.district.is_not(None)
    )  # fmt: skip
    for district, rent in session.execute(q):
        d = rows[fold(district)]
        d["name"] = d["name"] or district
        d["rent"] += 1
        if rent:
            d["rents"].append(rent)
    out = [
        {
            "district": d["name"],
            "sale": d["sale"],
            "median_price_m2": _median(d["price_m2"]),
            "median_roi_pct": _median(d["roi"]),
            "rentals": d["rent"],
            "median_rent": _median(d["rents"]),
        }
        for d in rows.values()
    ]
    return sorted(out, key=lambda x: (-(x["sale"] + x["rentals"]), fold(x["district"] or "")))


def last_runs(session: Session) -> list[dict[str, Any]]:
    """Ostatni przebieg każdego rodzaju i ostatni udany."""
    out = []
    for kind in JobKind:
        last = session.scalar(
            select(JobRun).where(JobRun.kind == kind).order_by(JobRun.id.desc()).limit(1)
        )
        if last is None:
            continue
        succeeded = and_(JobRun.kind == kind, JobRun.state == JobState.SUCCEEDED)
        q = select(JobRun.finished_at).where(succeeded).order_by(JobRun.id.desc()).limit(1)
        ok = session.scalar(q)
        out.append({
            "kind": kind.value, "id": last.id, "state": last.state.value,
            "started_at": _iso(last.started_at), "finished_at": _iso(last.finished_at),
            "errors": len(last.errors or []), "last_success": _iso(ok),
        })  # fmt: skip
    return out


def stats(session: Session, cfg: AppConfig, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    snaps, snap_bytes = _dir_size(cfg.snapshot_dir)
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "db": db_state(session, cfg),
        "sale": sale_stats(session, cfg, now),
        "rent": rent_stats(session, cfg, now),
        "districts": district_stats(session, cfg, now),
        "runs": last_runs(session),
        "other": {
            "llm_results": _count(session, LlmResult),
            "llm_invalid": _count(session, LlmResult, LlmResult.valid.is_(False)),
            "geocode_cache": _count(session, GeocodeCache),
            "geocode_cache_misses": _count(session, GeocodeCache, GeocodeCache.lat.is_(None)),
            "job_runs": _count(session, JobRun),
        },
        "files": {
            "db_bytes": _file_size(cfg.db_path) + _file_size(Path(f"{cfg.db_path}-wal")),
            "snapshots": snaps,
            "snapshot_bytes": snap_bytes,
        },
    }
