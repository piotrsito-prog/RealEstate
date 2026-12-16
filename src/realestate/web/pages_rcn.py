"""Strony próby transakcji RCN (RCN-04, RCN-05) — odpowiedniki w `api_rcn.py`."""

from __future__ import annotations

import re
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.labels import MARKET_LABELS

from . import api_rcn as act
from .actions import get_property
from .deps import get_cfg, get_session

router = APIRouter(include_in_schema=False)

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]

RCN_STATE_LABELS = {"sample": "w próbie", "excluded": "wykluczona",
                    "fits": "pasuje (poza próbą)", "other": "nie pasuje"}  # fmt: skip


def _back(property_id: int, msg: str, to_map: bool) -> RedirectResponse:
    q = urlencode({"msg": msg})
    if to_map:
        return RedirectResponse(f"/properties/{property_id}/rcn/map?{q}", status_code=303)
    return RedirectResponse(f"/properties/{property_id}?{q}#rcn", status_code=303)


@router.get("/properties/{property_id}/rcn/map", response_class=HTMLResponse)
def rcn_map_page(
    request: Request, property_id: int, session: SessionDep, cfg: CfgDep, msg: str = ""
) -> Response:
    prop = get_property(session, property_id)
    try:
        data = act.rcn_map(session, cfg, prop)
    except HTTPException as e:
        return _back(property_id, str(e.detail), False)
    return request.app.state.templates.TemplateResponse(request, "rcn_map.html", {
        "m": data, "msg": msg, "RCN_STATE_LABELS": RCN_STATE_LABELS,
        "MARKET_LABELS": MARKET_LABELS,
    })  # fmt: skip


@router.post("/properties/{property_id}/rcn")
def add_rcn_page(
    property_id: int, session: SessionDep, cfg: CfgDep,
    rcn_ids: Annotated[list[str], Form()], back: Annotated[str, Form()] = "",
) -> Response:  # fmt: skip
    """Pole tekstowe (kilka ID rozdzielonych spacją/przecinkiem) albo zaznaczone z mapy."""
    ids = [x for raw in rcn_ids for x in re.split(r"[\s,;]+", raw) if x]
    prop = get_property(session, property_id)
    try:
        act.add(session, cfg, prop, ids)
    except HTTPException as e:
        return _back(property_id, f"Nie dodano: {e.detail}", back == "map")
    return _back(property_id, f"Dodano do próby RCN: {len(set(ids))}. Przeliczono.", back == "map")


@router.post("/properties/{property_id}/rcn/{rcn_id}/exclude")
def exclude_rcn_page(
    property_id: int, rcn_id: str, session: SessionDep, cfg: CfgDep,
    excluded: Annotated[bool, Form()], back: Annotated[str, Form()] = "",
) -> Response:  # fmt: skip
    act.set_excluded(session, cfg, get_property(session, property_id), rcn_id, excluded)
    what = "Wykluczono" if excluded else "Przywrócono"
    return _back(property_id, f"{what} transakcję {rcn_id}. Przeliczono.", back == "map")


@router.post("/properties/{property_id}/rcn/{rcn_id}/remove")
def remove_rcn_page(
    property_id: int, rcn_id: str, session: SessionDep, cfg: CfgDep,
    back: Annotated[str, Form()] = "",
) -> Response:  # fmt: skip
    act.remove(session, cfg, get_property(session, property_id), rcn_id)
    return _back(property_id, f"Usunięto transakcję {rcn_id} z próby. Przeliczono.", back == "map")
