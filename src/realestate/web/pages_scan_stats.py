"""Strony statystyk skanów (WEB-20, WEB-21) — odpowiedniki w `api_scan_stats.py`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.services import scan_stats

from .deps import get_cfg, get_session

router = APIRouter(include_in_schema=False)

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]

TX_LABELS = {"sale": "sprzedaż", "rent": "najem"}


@router.get("/stats/scans", response_class=HTMLResponse)
def scan_stats_page(
    request: Request, session: SessionDep, cfg: CfgDep,
    portal: str = "", transaction: str = "", days: int = 30,
) -> Response:  # fmt: skip
    tx = transaction if transaction in TX_LABELS else None
    data = scan_stats.overview(
        session, cfg, portal=portal or None, transaction=tx, days=max(days, 0) or None
    )
    return request.app.state.templates.TemplateResponse(
        request, "scan_stats.html", {"d": data, "TX_LABELS": TX_LABELS}
    )


@router.get("/stats/scans/{stat_id}/price-changes", response_class=HTMLResponse)
def scan_price_changes_page(request: Request, stat_id: int, session: SessionDep) -> Response:
    try:
        data = scan_stats.price_changes(session, stat_id)
    except scan_stats.NotFoundStat as e:
        raise HTTPException(404, str(e)) from e
    return request.app.state.templates.TemplateResponse(
        request, "scan_price_changes.html", {"d": data, "TX_LABELS": TX_LABELS}
    )
