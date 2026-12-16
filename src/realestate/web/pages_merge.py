"""Strony: sekcja kandydatów do scalenia i akcje (WEB-06, SCAN-06, E3.1).

Osobny router (praca równoległa z E2); każda akcja ma odpowiednik w `api_merge.py`.
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.services import merge as merge_svc

from . import actions
from .api_merge import call
from .deps import get_cfg, get_session

router = APIRouter(include_in_schema=False)

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]


def _to_detail(property_id: int, msg: str) -> RedirectResponse:
    url = f"/properties/{property_id}?{urlencode({'msg': msg})}#merge"
    return RedirectResponse(url, status_code=303)


@router.get("/properties/{property_id}/merge", response_class=HTMLResponse)
def merge_section(request: Request, property_id: int, session: SessionDep) -> Response:
    """Fragment „Kandydaci do scalenia” (ładowany przez htmx na szczegółach)."""
    info = merge_svc.property_info(session, actions.get_property(session, property_id))
    return request.app.state.templates.TemplateResponse(
        request, "_merge_body.html", {"m": info, "pid": property_id}
    )


@router.post("/merge-candidates/{candidate_id}/merge")
def merge_page(
    candidate_id: int, session: SessionDep, cfg: CfgDep,
    target_id: Annotated[int, Form()], back: Annotated[int, Form()],
) -> Response:  # fmt: skip
    try:
        target, source = call(merge_svc.merge, session, cfg, candidate_id, target_id)
    except HTTPException as e:
        return _to_detail(back, f"Nie scalono: {e.detail}")
    return _to_detail(target.id, f"Scalono nieruchomość {source.id} z tą. Przeliczono.")


@router.post("/merge-candidates/{candidate_id}/dismiss")
def dismiss_page(candidate_id: int, session: SessionDep, back: Annotated[int, Form()]) -> Response:
    try:
        call(merge_svc.dismiss, session, candidate_id)
    except HTTPException as e:
        return _to_detail(back, str(e.detail))
    return _to_detail(back, "Oznaczono: to nie duplikat.")


@router.post("/merge-candidates/{candidate_id}/reopen")
def reopen_page(candidate_id: int, session: SessionDep, back: Annotated[int, Form()]) -> Response:
    try:
        call(merge_svc.reopen, session, candidate_id)
    except HTTPException as e:
        return _to_detail(back, str(e.detail))
    return _to_detail(back, "Para znów jest kandydatem do scalenia.")


@router.post("/properties/{property_id}/split")
def split_page(property_id: int, session: SessionDep, cfg: CfgDep) -> Response:
    try:
        prop, target = call(merge_svc.split, session, cfg, property_id)
    except HTTPException as e:
        return _to_detail(property_id, f"Nie rozdzielono: {e.detail}")
    return _to_detail(prop.id, f"Rozdzielono od nieruchomości {target.id}. Przeliczono.")


@router.post("/merge-candidates/find")
def find_page(session: SessionDep, cfg: CfgDep, back: Annotated[int, Form()]) -> Response:
    r = merge_svc.find_candidates(session, cfg)
    return _to_detail(back, f"Kandydaci do scalenia: {r.open} (nowi: {r.added}).")


@router.post("/listings/{listing_id}/phone")
def phone_page(
    listing_id: int, session: SessionDep,
    phone: Annotated[str, Form()] = "", back: Annotated[int, Form()] = 0,
) -> Response:  # fmt: skip
    try:
        lst = call(merge_svc.set_phone, session, listing_id, phone)
    except HTTPException as e:
        return _to_detail(back, str(e.detail))
    return _to_detail(back or lst.property_id, "Zapisano telefon.")
