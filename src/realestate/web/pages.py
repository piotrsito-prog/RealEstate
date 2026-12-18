"""Strony WWW (WEB-01..03): lista, filtry, statusy, zapisane kryteria (htmx + zwykłe formularze)."""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import parse_qs, quote, unquote, urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import JobRun, JobState, Property, PropertyStatus
from realestate.labels import HEATING_LABELS, MARKET_LABELS, RENOVATION_LABELS, SPLIT_LABELS
from realestate.services import criteria as crit
from realestate.services import details, llm_queue, loan_settings
from realestate.services import listing_query as lq
from realestate.services import stats as stats_svc
from realestate.services.properties import effective_value, set_notes, set_status

from . import actions
from .deps import get_cfg, get_session, killer, launcher
from .format import criteria_query

Variant = Literal["whole", "split"]  # RENT-06: próba najmu całego mieszkania / po podziale
_ANCHOR = {"whole": "rentals", "split": "split-rentals"}

router = APIRouter(include_in_schema=False)

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]

COLUMNS = [  # (klucz sortowania, nagłówek)
    ("address", "Adres"), ("area_m2", "m²"), ("price", "Cena"), ("price_m2", "zł/m²"),
    ("renovation_cost", "Remont"), ("broker_cost", "Pośrednik"), ("pcc_cost", "PCC"),
    ("final_price_m2", "Końcowa zł/m²"), ("total_investment", "Inwestycja"),
    ("annual_rent_net", "Najem netto/rok"), ("roi_pct", "ROI"), ("roi_split", "ROI podział"),
    ("cash_on_cash_pct", "CoC"),
    ("discount_pct", "Rabat (oferty)"), ("discount_rcn_pct", "Rabat RCN"),
    ("first_seen_at", "Od"), ("status", "Status"),
]  # fmt: skip
# wybór poziomów sortowania w formularzu (WEB-02): kolumny listy + klucze bez kolumny
SORT_OPTIONS = [*COLUMNS, ("district", "Dzielnica"), ("rooms", "Pokoje"), ("id", "ID")]


ASSUMPTION_LABELS = {
    "renovation_unknown_partial": "stan remontu nieznany — przyjęto częściowy",
    "renovation_unknown_developer": "stan nieznany, rynek pierwotny — przyjęto deweloperski",
    "furnished_unknown_unfurnished": "umeblowanie nieznane — przyjęto brak mebli",
    "market_unknown_secondary": "rynek nieznany — przyjęto wtórny (PCC)",
    "broker_unknown_default_fee": "pośrednik nieznany — przyjęto prowizję domyślną",
    "no_location": "brak lokalizacji — brak dopasowań najmu",
    "no_rent_data": "brak danych o najmie — brak ROI",
    "share_partial": "zakup udziału — remont, umeblowanie i najem proporcjonalnie do udziału",
    "admin_fee_estimated": "brak czynszu w ofercie — czynsz szacowany z metrażu (można wpisać)",
}


MARKET_FILTER_LABELS = {"primary": "pierwotny", "secondary": "wtórny (lub nieznany)"}
FLASH = "flash"  # jednorazowy komunikat dla listy (parametry listy to wyłącznie kryteria)


def _with_flash(url: str, msg: str) -> RedirectResponse:
    resp = RedirectResponse(url, status_code=303)
    resp.set_cookie(FLASH, quote(msg), max_age=60, samesite="lax")
    return resp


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
    flash = unquote(request.cookies.get(FLASH, ""))
    resp = _render(request, "list.html", {
        "c": criteria, "page": page, "columns": COLUMNS, "sort_options": SORT_OPTIONS,
        "error": error,
        "profiles": [p.name for p in cfg.search_profiles],
        "districts": lq.districts(session), "statuses": [s.value for s in PropertyStatus],
        "flags": lq.FLAGS, "heating_labels": HEATING_LABELS,
        "market_labels": MARKET_FILTER_LABELS, "saved": crit.list_names(cfg),
        "flash": flash,
        "queued": llm_queue.queued_count(session),
    })  # fmt: skip
    if flash:
        resp.delete_cookie(FLASH)
    return resp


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
    params = {k: v if len(v) > 1 or k in lq.LIST_FIELDS else v[0]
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


# --- E1.7: szczegóły, edycja, najem, przeliczanie, zadania ----------------------------------

ENUM_OPTIONS = {
    "renovation": list(RENOVATION_LABELS.items()),
    "market": list(MARKET_LABELS.items()),
    "heating": list(HEATING_LABELS.items()),
    "split_potential": list(SPLIT_LABELS.items()),
    "bool": [("true", "tak"), ("false", "nie")],
}  # fmt: skip
JOB_BUTTONS = [
    ("scan", "Skan portali"),
    ("recalc", "Przelicz wszystko"),
    ("run", "Całość (run)"),
]  # fmt: skip  — analiza LLM ma osobny formularz


def _detail_ctx(session: Session, cfg: AppConfig, property_id: int, **extra) -> dict:
    d = details.property_detail(session, cfg, property_id)
    if d is None:
        raise HTTPException(404, f"Brak nieruchomości {property_id}")
    a = d.analysis
    own = None
    if a is not None:  # analiza sprzed CALC-04 (prowizja) nie ma kolumny `own_funds`
        own = a.own_funds
        if own is None and a.total_investment is not None and a.loan_amount is not None:
            own = a.total_investment - a.loan_amount
    return {"d": d, "a": a, "own_funds": own, "enum_options": ENUM_OPTIONS,
            "loan_defaults": cfg.loan,
            "fee_field": next((f for f in d.fields if f.name == "monthly_admin_fee"), None),
            "assumption_labels": ASSUMPTION_LABELS, "market_labels": MARKET_LABELS,
            "min_offer_samples": cfg.opportunity.min_offer_samples,
            "split_labels": SPLIT_LABELS,
            "split_info": {"area_tolerance_pct": cfg.rental_match.area_tolerance_pct,
                           "min_samples": cfg.rental_match.min_samples},
            "split_range": f"{cfg.split.area_min_m2:g}–{cfg.split.area_max_m2:g}",
            "loc": _location(d.prop), **extra}  # fmt: skip


def _location(prop: Property) -> dict[str, str] | None:
    """Współrzędne do linków mapy (WEB-12) — efektywne, z 6 miejscami po przecinku."""
    lat, lon = effective_value(prop, "lat"), effective_value(prop, "lon")
    if lat is None or lon is None:
        return None
    return {"lat": f"{float(lat):.6f}", "lon": f"{float(lon):.6f}"}


@router.get("/properties/{property_id}", response_class=HTMLResponse)
def detail_page(
    request: Request, property_id: int, session: SessionDep, cfg: CfgDep, msg: str = ""
) -> Response:
    return _render(request, "detail.html", _detail_ctx(session, cfg, property_id, msg=msg))


def _to_detail(property_id: int, msg: str, anchor: str = "") -> RedirectResponse:
    url = f"/properties/{property_id}?{urlencode({'msg': msg})}"
    return RedirectResponse(url + (f"#{anchor}" if anchor else ""), status_code=303)


@router.post("/properties/{property_id}/edit", response_class=HTMLResponse)
async def edit_property(
    request: Request, property_id: int, session: SessionDep, cfg: CfgDep
) -> Response:
    form = await request.form()
    names = [*details.FIELD_ORDER, *details.COST_FIELDS, *details.LOAN_FIELDS]
    values = {name: form.get(name, "") for name in names if name in form}
    prop = actions.get_property(session, property_id)
    try:
        res = actions.apply_edits(request, session, cfg, prop, values)
    except HTTPException as e:
        ctx = _detail_ctx(session, cfg, property_id, error=e.detail, form=dict(form))
        return _render(request, "detail.html", ctx, status=e.status_code)
    msg = f"Zapisano: {', '.join(res.changed)}" if res.changed else "Bez zmian"
    if res.warnings:
        msg += " — " + "; ".join(res.warnings)
    return _to_detail(property_id, msg + ". Przeliczono.")


@router.post("/settings/loan")
async def save_loan_defaults_page(
    request: Request, session: SessionDep, cfg: CfgDep,
    launch_fn: Annotated[object, Depends(launcher)],
) -> Response:  # fmt: skip
    """WEB-22: domyślne parametry kredytu dla wszystkich ofert + „Przelicz wszystko”."""
    form = await request.form()
    back = str(form.get("back") or "/jobs")
    if not back.startswith("/") or back.startswith("//"):
        back = "/jobs"
    values = {k: form.get(k) for k in loan_settings.KEYS if str(form.get(k) or "").strip()}
    values = {k: str(v).strip().replace(",", ".") for k, v in values.items()}
    try:
        _, run, why = actions.save_loan_defaults(launch_fn, session, cfg, values)
    except HTTPException as e:
        return RedirectResponse(_with_msg(back, f"Błąd: {e.detail}"), status_code=303)
    if run is not None:
        return RedirectResponse(f"/jobs/{run.id}", status_code=303)
    msg = f"Zapisano domyślne parametry kredytu; przeliczenie nie wystartowało: {why}"
    return RedirectResponse(_with_msg(back, msg), status_code=303)


def _with_msg(url: str, msg: str) -> str:
    path, _, anchor = url.partition("#")
    sep = "&" if "?" in path else "?"
    return f"{path}{sep}{urlencode({'msg': msg})}" + (f"#{anchor}" if anchor else "")


@router.post("/properties/{property_id}/recalc")
def recalc_page(property_id: int, session: SessionDep, cfg: CfgDep) -> Response:
    actions.recalc_one(session, cfg, actions.get_property(session, property_id))
    return _to_detail(property_id, "Przeliczono.")


@router.post("/properties/{property_id}/analyze")
def analyze_page(
    request: Request, property_id: int, session: SessionDep, cfg: CfgDep,
    launch_fn: Annotated[object, Depends(launcher)],
    floorplan: Annotated[bool, Form()] = False,
) -> Response:  # fmt: skip
    actions.get_property(session, property_id)
    try:  # „także rzut” — domyślnie niezaznaczony (LLM-08)
        extra = ["--floorplan"] if floorplan else None
        run = actions.launch(launch_fn, session, cfg, "analyze", property_id, extra)
    except HTTPException as e:
        return _to_detail(property_id, str(e.detail))
    return RedirectResponse(f"/jobs/{run.id}", status_code=303)


@router.post("/properties/{property_id}/rentals", response_class=HTMLResponse)
def add_rental_page(
    request: Request, property_id: int, session: SessionDep, cfg: CfgDep,
    url: Annotated[str, Form()], variant: Variant = "whole",
) -> Response:  # fmt: skip
    prop = actions.get_property(session, property_id)
    try:
        r, _ = actions.add_rental(request, session, cfg, prop, url, variant)
    except HTTPException as e:
        return _to_detail(property_id, f"Nie dodano oferty: {e.detail}", _ANCHOR[variant])
    msg = f"Dodano ofertę najmu {r.portal_id}. Przeliczono."
    return _to_detail(property_id, msg, _ANCHOR[variant])


@router.post("/properties/{property_id}/rentals/{rental_id}/exclude")
def exclude_page(
    property_id: int, rental_id: int, session: SessionDep, cfg: CfgDep,
    excluded: Annotated[bool, Form()], variant: Variant = "whole",
) -> Response:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.set_excluded(session, cfg, prop, rental_id, excluded, variant)
    what = "Wykluczono" if excluded else "Przywrócono"
    return _to_detail(property_id, f"{what} ofertę. Przeliczono.", _ANCHOR[variant])


@router.post("/rentals/{rental_id}/ignore")
def ignore_page(
    request: Request, rental_id: int, session: SessionDep, cfg: CfgDep,
    ignored: Annotated[bool, Form()], property_id: Annotated[int | None, Form()] = None,
) -> Response:  # fmt: skip
    res = actions.set_ignored(session, cfg, rental_id, ignored)
    what = "Oferta ignorowana globalnie" if ignored else "Oferta znów brana pod uwagę"
    if property_id is not None:
        return _to_detail(property_id, f"{what}. Przeliczono nieruchomości: {res.computed}.")
    return _back(request)


# --- E1.8: mapa ofert najmu (WEB-12) ------------------------------------------------------


@router.get("/properties/{property_id}/rentals/map", response_class=HTMLResponse)
def rental_map_page(
    request: Request, property_id: int, session: SessionDep, cfg: CfgDep, msg: str = "",
    variant: Variant = "whole",
) -> Response:  # fmt: skip
    prop = actions.get_property(session, property_id)
    try:
        data = actions.rental_map(session, cfg, prop, variant)
    except HTTPException as e:
        return _to_detail(property_id, str(e.detail))
    return _render(request, "rental_map.html", {"m": data, "msg": msg})


@router.get("/properties/{property_id}/map", response_class=HTMLResponse)
def area_map_page(
    request: Request, property_id: int, session: SessionDep, cfg: CfgDep, msg: str = ""
) -> Response:
    """Mapa okolicy: komunikacja, sklepy, usługi (WEB-14); zmiana lokalizacji (WEB-16)."""
    prop = actions.get_property(session, property_id)
    data = actions.area_map(cfg, prop)
    return _render(request, "area_map.html", {"m": data, "loc": _location(prop), "msg": msg})


def _to_area_map(property_id: int, msg: str) -> RedirectResponse:
    return RedirectResponse(
        f"/properties/{property_id}/map?{urlencode({'msg': msg})}", status_code=303
    )


@router.post("/properties/{property_id}/location")
def set_location_page(
    property_id: int, session: SessionDep, cfg: CfgDep,
    lat: Annotated[float, Form()], lon: Annotated[float, Form()],
) -> Response:  # fmt: skip
    """Zapis lokalizacji z mapy (GEO-03, WEB-16) — zapas bez JS dla PUT /api/v1/…/location."""
    prop = actions.get_property(session, property_id)
    try:
        actions.set_location(session, cfg, prop, lat, lon)
    except HTTPException as e:
        return _to_area_map(property_id, str(e.detail))
    return _to_area_map(property_id, "Zapisano lokalizację ręczną. Przeliczono.")


@router.post("/properties/{property_id}/location/restore")
def restore_location_page(property_id: int, session: SessionDep, cfg: CfgDep) -> Response:
    prop = actions.get_property(session, property_id)
    actions.restore_location(session, cfg, prop)
    return _to_area_map(property_id, "Przywrócono lokalizację z geokodowania. Przeliczono.")


@router.get("/properties/{property_id}/comparables/map", response_class=HTMLResponse)
def sale_map_page(request: Request, property_id: int, session: SessionDep, cfg: CfgDep) -> Response:
    """Próba rabatu z mapy (WEB-15, CALC-09)."""
    prop = actions.get_property(session, property_id)
    try:
        data = actions.sale_map(session, cfg, prop)
    except HTTPException as e:
        return _to_detail(property_id, str(e.detail))
    return _render(request, "sale_map.html", {"m": data, "MARKET_LABELS": MARKET_LABELS})


@router.post("/properties/{property_id}/rentals/link")
def link_rentals_page(
    property_id: int, session: SessionDep, cfg: CfgDep,
    rental_ids: Annotated[list[int], Form()], variant: Variant = "whole",
) -> Response:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.link_rentals(session, cfg, prop, rental_ids, variant)
    msg = {"msg": f"Dodano do porównania: {len(set(rental_ids))}. Przeliczono."}
    return _to_rental_map(property_id, msg, variant)


@router.post("/properties/{property_id}/rentals/{rental_id}/unlink")
def unlink_rental_page(
    property_id: int, rental_id: int, session: SessionDep, cfg: CfgDep,
    variant: Variant = "whole",
) -> Response:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.unlink_rental(session, cfg, prop, rental_id, variant)
    msg = {"msg": f"Usunięto ofertę {rental_id} z porównania. Przeliczono."}
    return _to_rental_map(property_id, msg, variant)


def _to_rental_map(property_id: int, params: dict[str, str], variant: str) -> RedirectResponse:
    if variant == "split":
        params = {**params, "variant": "split"}
    url = f"/properties/{property_id}/rentals/map?{urlencode(params)}"
    return RedirectResponse(url, status_code=303)


# --- E1.8: próba rabatu (CALC-09) ---------------------------------------------------------


@router.post("/properties/{property_id}/comparables", response_class=HTMLResponse)
def add_comparable_page(
    request: Request, property_id: int, session: SessionDep, cfg: CfgDep,
    ref: Annotated[str, Form()],
) -> Response:  # fmt: skip
    prop = actions.get_property(session, property_id)
    try:
        other = actions.add_comparable(request, session, cfg, prop, ref)
    except HTTPException as e:
        return _to_detail(property_id, f"Nie dodano oferty: {e.detail}", "comparables")
    return _to_detail(property_id, f"Dodano ofertę #{other.id} do próby rabatu. Przeliczono.",
                      "comparables")  # fmt: skip


@router.post("/properties/{property_id}/comparables/{other_id}/exclude")
def exclude_comparable_page(
    property_id: int, other_id: int, session: SessionDep, cfg: CfgDep,
    excluded: Annotated[bool, Form()],
) -> Response:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.set_comparable_excluded(session, cfg, prop, other_id, excluded)
    what = "Usunięto z próby" if excluded else "Przywrócono do próby"
    return _to_detail(property_id, f"{what} ofertę #{other_id}. Przeliczono.", "comparables")


@router.post("/properties/{property_id}/comparables/{other_id}/remove")
def remove_comparable_page(
    property_id: int, other_id: int, session: SessionDep, cfg: CfgDep
) -> Response:
    prop = actions.get_property(session, property_id)
    actions.remove_comparable(session, cfg, prop, other_id)
    return _to_detail(property_id, f"Cofnięto zmianę ręczną dla #{other_id}.", "comparables")


@router.get("/jobs", response_class=HTMLResponse)
def jobs_page(
    request: Request, session: SessionDep, cfg: CfgDep, error: str = "", msg: str = ""
) -> Response:
    from datetime import datetime, timedelta

    runs = list(session.scalars(select(JobRun).order_by(JobRun.id.desc()).limit(50)))
    current = [r for r in runs if r.state is JobState.RUNNING]
    since = (datetime.now() - timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
    return _render(request, "jobs.html", {
        "runs": runs, "current": current, "buttons": JOB_BUTTONS, "error": error, "msg": msg,
        "since_default": since.strftime("%Y-%m-%dT%H:%M"),
        "queued": llm_queue.queued_count(session),
        "split_range": f"{cfg.split.area_min_m2:g}–{cfg.split.area_max_m2:g}",
    })  # fmt: skip


@router.post("/jobs")
def start_job_page(
    session: SessionDep, cfg: CfgDep, kind: Annotated[str, Form()],
    launch_fn: Annotated[object, Depends(launcher)],
    since: Annotated[str, Form()] = "", queue_only: Annotated[bool, Form()] = False,
    include_analyzed: Annotated[bool, Form()] = False,
    floorplan: Annotated[bool, Form()] = False,
) -> Response:  # fmt: skip
    try:
        extra = None
        if kind == "analyze":  # checkbox „analizuj rzut” (domyślnie zaznaczony) — LLM-08
            extra = actions.analyze_args(since or None, include_analyzed, queue_only, floorplan)
        run = actions.launch(launch_fn, session, cfg, kind, None, extra)
    except HTTPException as e:
        return RedirectResponse(f"/jobs?{urlencode({'error': e.detail})}", status_code=303)
    return RedirectResponse(f"/jobs/{run.id}", status_code=303)


def _job_or_404(session: Session, job_id: int) -> JobRun:
    run = session.get(JobRun, job_id)
    if run is None:
        raise HTTPException(404, f"Brak przebiegu {job_id}")
    return run


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_page(request: Request, job_id: int, session: SessionDep, msg: str = "") -> Response:
    return _render(request, "job.html", {"run": _job_or_404(session, job_id), "msg": msg})


@router.post("/jobs/{job_id}/cancel")
def cancel_job_page(
    job_id: int, session: SessionDep, cfg: CfgDep,
    kill: Annotated[object, Depends(killer)],
    rollback: Annotated[bool, Form()] = False, force: Annotated[bool, Form()] = False,
) -> Response:  # fmt: skip
    try:
        run = actions.cancel(session, cfg, job_id, rollback, force, kill)
    except HTTPException as e:
        msg = str(e.detail)
    else:
        if run.state is JobState.CANCELLED:
            msg = "Przebieg anulowany" + (" i wycofany." if rollback else ".")
        else:
            msg = "Zatrzymywanie — przebieg zakończy się w najbliższym bezpiecznym punkcie."
    return RedirectResponse(f"/jobs/{job_id}?{urlencode({'msg': msg})}", status_code=303)


@router.get("/jobs/{job_id}/status", response_class=HTMLResponse)
def job_status(request: Request, job_id: int, session: SessionDep) -> Response:
    """Fragment odświeżany przez htmx co 2 s, dopóki przebieg trwa."""
    return _render(request, "_job.html", {"run": _job_or_404(session, job_id)})


# --- E1.7.2: statystyki bazy (WEB-09) -----------------------------------------------------


@router.get("/stats", response_class=HTMLResponse)
def stats_page(request: Request, session: SessionDep, cfg: CfgDep) -> Response:
    return _render(request, "stats.html", {"s": stats_svc.stats(session, cfg)})


@router.get("/stats/status", response_class=HTMLResponse)
def stats_status(request: Request, session: SessionDep, cfg: CfgDep) -> Response:
    """Fragment stanu bazy odświeżany przez htmx co 5 s."""
    return _render(request, "_db_state.html", {"db": stats_svc.db_state(session, cfg)})


# --- E1.7.3: kolejka analizy LLM (WEB-11, LLM-06) -----------------------------------------


def _criteria_from_query(query: str) -> lq.Criteria:
    params = {k: v if k in lq.LIST_FIELDS else v[-1]
              for k, v in parse_qs(query, keep_blank_values=True).items()}  # fmt: skip
    return lq.Criteria.model_validate(params)


@router.post("/queue")
async def queue_action(request: Request, session: SessionDep, cfg: CfgDep) -> Response:
    """Zaznaczone / bieżąca strona / wszystkie wyniki → kolejka LLM; albo usuń zaznaczone."""
    form = await request.form()
    action = str(form.get("action", "selected"))
    query = str(form.get("query", ""))
    back = f"/properties?{query}" if query else "/properties"
    include = form.get("include_analyzed") in ("true", "on", "1")

    def ints(name: str) -> list[int]:
        return [int(x) for x in form.getlist(name) if str(x).isdigit()]

    if action == "remove":
        r = llm_queue.remove(session, ints("ids"))
        return _with_flash(
            back, f"Usunięto z kolejki LLM: {r.removed}. W kolejce: {r.queued_total}."
        )
    if action == "page":
        ids = ints("page_ids")
    elif action == "all":
        try:
            ids = lq.query_ids(session, cfg, _criteria_from_query(query))
        except (ValidationError, lq.UnknownProfileName) as e:
            raise HTTPException(422, f"Kryteria: {e}") from e
    else:
        ids = ints("ids")
    if not ids:
        return _with_flash(back, "Nie zaznaczono żadnej oferty.")
    r = llm_queue.add(session, ids, include_analyzed=include)
    msg = f"Dodano do kolejki LLM: {r.added}"
    if r.already:
        msg += f", już w kolejce: {r.already}"
    if r.skipped_analyzed:
        msg += f", pominięto już przeanalizowane: {r.skipped_analyzed}"
    return _with_flash(back, f"{msg}. W kolejce: {r.queued_total}.")
