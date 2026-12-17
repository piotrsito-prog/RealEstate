"""Akcje wspólne dla stron i API (E1.7): cienkie opakowania usług z zależnościami aplikacji."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import JobKind, JobRun, Property
from realestate.services import comparables as comp
from realestate.services import edit as edit_svc
from realestate.services import jobs
from realestate.services import location as loc_svc
from realestate.services import rental_map as rmap
from realestate.services import rentals_admin as ra
from realestate.services import sale_map as smap
from realestate.services.recalc import recalc


def get_property(session: Session, property_id: int) -> Property:
    prop = session.get(Property, property_id)
    if prop is None:
        raise HTTPException(404, f"Brak nieruchomości {property_id}")
    return prop


def _close(obj: Any) -> None:
    close = getattr(obj, "close", None)
    if close is not None:
        close()


def apply_edits(request: Request, session: Session, cfg: AppConfig, prop: Property,
                values: dict[str, Any]) -> edit_svc.EditResult:  # fmt: skip
    geocoder = request.app.state.make_geocoder(cfg)
    try:
        return edit_svc.apply_edits(session, cfg, prop, values, geocoder=geocoder)
    except edit_svc.EditError as e:
        session.rollback()
        raise HTTPException(422, str(e)) from e
    finally:
        _close(geocoder)


def recalc_one(session: Session, cfg: AppConfig, prop: Property):
    return recalc(session, cfg, [prop.id], any_state=True)


def set_excluded(session: Session, cfg: AppConfig, prop: Property, rental_id: int, value: bool,
                 variant: str = "whole"):  # fmt: skip
    try:
        return ra.set_excluded(session, cfg, prop, rental_id, value, variant=variant)
    except ra.RentalAdminError as e:
        raise HTTPException(404, str(e)) from e


def set_ignored(session: Session, cfg: AppConfig, rental_id: int, value: bool):
    try:
        return ra.set_ignored(session, cfg, rental_id, value)
    except ra.RentalAdminError as e:
        raise HTTPException(404, str(e)) from e


def add_rental(request: Request, session: Session, cfg: AppConfig, prop: Property, url: str,
               variant: str = "whole"):  # fmt: skip
    fetcher = request.app.state.make_fetcher(cfg)
    geocoder = request.app.state.make_geocoder(cfg)
    try:
        return ra.add_by_url(session, cfg, prop, url.strip(), fetcher, geocoder, variant=variant)
    except ra.RentalAdminError as e:
        session.rollback()
        raise HTTPException(422, str(e)) from e
    finally:
        _close(fetcher)
        _close(geocoder)


def rental_map(session: Session, cfg: AppConfig, prop: Property,
               variant: str = "whole") -> dict[str, Any]:  # fmt: skip
    try:
        return rmap.rental_map(session, cfg, prop, variant=variant)
    except rmap.NoLocation as e:
        raise HTTPException(409, str(e)) from e


def area_map(cfg: AppConfig, prop: Property) -> dict[str, Any]:
    try:
        return rmap.area_map(cfg, prop)
    except rmap.NoLocation as e:
        raise HTTPException(409, str(e)) from e


def set_location(session: Session, cfg: AppConfig, prop: Property, lat: float, lon: float):
    """GEO-03: lokalizacja ręczna z mapy; poza obszarem → 422."""
    try:
        return loc_svc.set_location(session, cfg, prop, lat, lon)
    except loc_svc.LocationError as e:
        raise HTTPException(422, str(e)) from e


def restore_location(session: Session, cfg: AppConfig, prop: Property):
    return loc_svc.restore_location(session, cfg, prop)


def sale_map(session: Session, cfg: AppConfig, prop: Property) -> dict[str, Any]:
    try:
        return smap.sale_map(session, cfg, prop)
    except rmap.NoLocation as e:
        raise HTTPException(409, str(e)) from e


def link_rentals(session: Session, cfg: AppConfig, prop: Property, ids: list[int],
                 variant: str = "whole"):  # fmt: skip
    try:
        return ra.link_rentals(session, cfg, prop, ids, variant=variant)
    except ra.RentalAdminError as e:
        session.rollback()
        raise HTTPException(404, str(e)) from e


def unlink_rental(session: Session, cfg: AppConfig, prop: Property, rental_id: int,
                  variant: str = "whole"):  # fmt: skip
    try:
        return ra.unlink(session, cfg, prop, rental_id, variant=variant)
    except ra.RentalAdminError as e:
        raise HTTPException(404, str(e)) from e


def add_comparable(request: Request, session: Session, cfg: AppConfig, prop: Property,
                   ref: str) -> Property:  # fmt: skip
    """CALC-09: oferta do próby rabatu (ID lub link; spoza bazy — pobranie strony)."""
    fetcher = request.app.state.make_fetcher(cfg)
    try:
        other, _ = comp.add(session, cfg, prop, ref, fetcher)
        return other
    except comp.ComparableError as e:
        session.rollback()
        raise HTTPException(422, str(e)) from e
    finally:
        _close(fetcher)


def set_comparable_excluded(session: Session, cfg: AppConfig, prop: Property, other_id: int,
                            excluded: bool):  # fmt: skip
    try:
        return comp.set_excluded(session, cfg, prop, other_id, excluded)
    except comp.ComparableError as e:
        raise HTTPException(404, str(e)) from e


def remove_comparable(session: Session, cfg: AppConfig, prop: Property, other_id: int):
    try:
        return comp.remove(session, cfg, prop, other_id)
    except comp.ComparableError as e:
        raise HTTPException(404, str(e)) from e


def analyze_args(since: str | None, include_analyzed: bool, queue_only: bool,
                 floorplan: bool | None = None) -> list[str]:  # fmt: skip
    """Opcje CLI analizy z formularza/API (LLM-06, LLM-08); `since` — czas lokalny."""
    args: list[str] = []
    if floorplan is not None:
        args.append("--floorplan" if floorplan else "--no-floorplan")
    if queue_only:
        return [*args, "--queue-only"]
    if since:
        try:
            datetime.fromisoformat(since)
        except ValueError as e:
            raise HTTPException(422, f"Niepoprawna data „od”: {since!r}") from e
        args += ["--since", since]
    if include_analyzed:
        args.append("--include-analyzed")
    return args


def launch(launch_fn, session: Session, cfg: AppConfig, kind: str,
           property_id: int | None = None, extra: list[str] | None = None) -> JobRun:  # fmt: skip
    try:
        k = JobKind(kind)
    except ValueError as e:
        raise HTTPException(422, f"Nieznane zadanie: {kind}") from e
    try:
        if extra:
            return launch_fn(session, cfg, k, property_id=property_id, extra_args=extra)
        return launch_fn(session, cfg, k, property_id=property_id)
    except jobs.JobBusy as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except OSError as e:
        raise HTTPException(500, f"Nie udało się uruchomić zadania: {e}") from e


def save_loan_defaults(
    launch_fn, session: Session, cfg: AppConfig, values: dict[str, Any]
) -> tuple[Any, JobRun | None, str | None]:
    """WEB-22: domyślne `loan.*` do pliku konfiguracji + zadanie „Przelicz wszystko”.

    Zwraca (nowe parametry, przebieg recalc albo None, powód braku przeliczenia)."""
    from realestate.services import loan_settings

    try:
        loan = loan_settings.save_loan_defaults(cfg, values)
    except loan_settings.LoanSettingsError as e:
        raise HTTPException(422, str(e)) from e
    try:
        return loan, launch(launch_fn, session, cfg, JobKind.RECALC.value), None
    except HTTPException as e:  # zajęte zadanie itp. — parametry już zapisane
        return loan, None, str(e.detail)


def cancel(session: Session, cfg: AppConfig, job_id: int, rollback: bool, force: bool,
           kill=None) -> JobRun:  # fmt: skip
    """JOB-03: 404 — brak przebiegu, 409 — już zakończony, 422 — wycofanie niedostępne."""
    kw = {} if kill is None else {"kill": kill}
    try:
        return jobs.request_cancel(session, cfg, job_id, rollback=rollback, force=force, **kw)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except jobs.NotRunning as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def job_dict(run: JobRun, with_log: bool = False) -> dict[str, Any]:
    d = {
        "id": run.id, "kind": run.kind.value, "trigger": run.trigger.value,
        "state": run.state.value, "progress": run.progress, "args": run.args or [],
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "errors": run.errors or [], "summary": run.summary,
        "cancel_requested_at": (
            run.cancel_requested_at.isoformat() if run.cancel_requested_at else None
        ),
        "cancel_mode": run.cancel_mode,
    }  # fmt: skip
    if with_log:
        d["log"] = run.log or ""
    return d
