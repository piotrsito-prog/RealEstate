"""REST `/api/v1/stats/scans` — statystyki skanów per portal i wnioski (WEB-20, WEB-21).

Osobny router (E1.16); strony w `pages_scan_stats.py` korzystają z tej samej usługi.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.services import scan_stats

from .deps import get_cfg, get_session

router = APIRouter(prefix="/api/v1", tags=["stats"])

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]
Transaction = Literal["sale", "rent"]


@router.get("/stats/scans", summary="Statystyki skanów per portal i wnioski (WEB-20)")
def get_scan_stats(
    session: SessionDep,
    cfg: CfgDep,
    portal: str | None = None,
    transaction: Transaction | None = None,
    days: Annotated[int, Query(ge=0, description="Ostatnie N dni; 0 — wszystkie")] = 30,
) -> dict[str, Any]:
    return scan_stats.overview(
        session, cfg, portal=portal or None, transaction=transaction, days=days or None
    )


@router.get(
    "/stats/scans/{stat_id}/price-changes", summary="Zmiany cen z jednego skanu portalu (WEB-21)"
)
def get_price_changes(stat_id: int, session: SessionDep) -> dict[str, Any]:
    try:
        return scan_stats.price_changes(session, stat_id)
    except scan_stats.NotFoundStat as e:
        raise HTTPException(404, str(e)) from e
