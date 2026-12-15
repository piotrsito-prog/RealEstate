"""Strony WWW (WEB-01..03): lista, filtry, statusy, zapisane kryteria (htmx + zwykłe formularze)."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import Property, PropertyStatus
from realestate.services import criteria as crit
from realestate.services import listing_query as lq
from realestate.services.properties import set_notes, set_status

from .deps import get_cfg, get_session
from .format import criteria_query

router = APIRouter(include_in_schema=False)

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]

COLUMNS = [  # (klucz sortowania, nagłówek)
    ("address", "Adres"), ("area_m2", "m²"), ("price", "Cena"), ("price_m2", "zł/m²"),
    ("renovation_cost", "Remont"), ("broker_cost", "Pośrednik"), ("pcc_cost", "PCC"),
    ("final_price_m2", "Końcowa zł/m²"), ("total_investment", "Inwestycja"),
    ("annual_rent_net", "Najem netto/rok"), ("roi_pct", "ROI"), ("cash_on_cash_pct", "CoC"),
    ("discount_pct", "Rabat"), ("first_seen_at", "Od"), ("status", "Status"),
]  # fmt: skip


def _render(request: Request, name: str, ctx: dict, status: int = 200) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, name, ctx, status_code=status)


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def _back(request: Request, default: str = "/properties") -> RedirectResponse:
    return RedirectResponse(request.headers.get("referer") or default, status_code=303)


@router.get("/properties", response_class=HTMLResponse)
def list_page(
    request: Request,
    session: SessionDep,
    cfg: CfgDep,
    criteria: Annotated[lq.Criteria, Query()],
) -> Response:
    if not request.query_params:
        last = crit.load_last(cfg)
        if last is not None:
            q = criteria_query(last)
            if q:
                return RedirectResponse(f"/properties?{q}", status_code=307)
    else:
        crit.save_last(cfg, criteria)
    error = None
    try:
        page = lq.query(session, cfg, criteria)
    except lq.UnknownProfileName as e:
        error, page = str(e), lq.Page(rows=[], total=0, page=1, page_size=cfg.ui.page_size)
    return _render(request, "list.html", {
        "c": criteria, "page": page, "columns": COLUMNS, "error": error,
        "profiles": [p.name for p in cfg.search_profiles],
        "districts": lq.districts(session), "statuses": [s.value for s in PropertyStatus],
        "flags": lq.FLAGS, "saved": crit.list_names(cfg),
    })  # fmt: skip


@router.post("/properties/{property_id}/status", response_class=HTMLResponse)
def change_status(
    request: Request,
    property_id: int,
    session: SessionDep,
    status: Annotated[PropertyStatus, Form()],
) -> Response:
    prop = session.get(Property, property_id)
    if prop is None:
        raise HTTPException(404)
    set_status(session, prop, status)
    session.commit()
    if _is_htmx(request):
        r = {"id": prop.id, "status": prop.status.value}
        return _render(request, "_status.html", {"r": r, "saved": True})
    return _back(request)


@router.post("/properties/{property_id}/notes", response_class=HTMLResponse)
def change_notes(
    request: Request,
    property_id: int,
    session: SessionDep,
    notes: Annotated[str, Form()] = "",
) -> Response:
    prop = session.get(Property, property_id)
    if prop is None:
        raise HTTPException(404)
    set_notes(session, prop, notes)
    session.commit()
    if _is_htmx(request):
        return HTMLResponse('<span class="ok">zapisano</span>')
    return _back(request)


@router.post("/criteria")
def save_criteria(
    cfg: CfgDep, name: Annotated[str, Form()], query: Annotated[str, Form()] = ""
) -> Response:
    params = {k: v if len(v) > 1 or k in ("districts", "statuses", "flags") else v[0]
              for k, v in parse_qs(query, keep_blank_values=True).items()}  # fmt: skip
    try:
        c = lq.Criteria.model_validate(params)
        crit.save(cfg, name, c)
    except (ValidationError, crit.CriteriaError) as e:
        raise HTTPException(422, f"Nie zapisano kryteriów: {e}") from e
    return RedirectResponse(f"/properties?{query}", status_code=303)


@router.get("/criteria/{name}")
def load_criteria(cfg: CfgDep, name: str) -> Response:
    try:
        c = crit.load(cfg, name)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    except crit.CriteriaError as e:
        raise HTTPException(422, str(e)) from e
    return RedirectResponse(f"/properties?{criteria_query(c)}", status_code=303)


@router.post("/criteria/{name}/delete")
def delete_criteria(request: Request, cfg: CfgDep, name: str) -> Response:
    try:
        crit.delete(cfg, name)
    except crit.CriteriaError as e:
        raise HTTPException(422, str(e)) from e
    return _back(request)
