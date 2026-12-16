"""REST `/api/v1` — kandydaci do scalenia, scalanie, rozdzielanie, telefony (E3.1).

WEB-06, DATA-07, SCAN-06, API-01. Osobny router (praca równoległa z E2) — dołączany w `app.py`.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.services import merge as merge_svc

from . import actions
from .deps import get_cfg, get_session

router = APIRouter(prefix="/api/v1", tags=["merge"])

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]


class MergeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: int  # nieruchomość docelowa (zostaje); druga z pary jest do niej scalana


class PhoneBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: str | None = None  # pusty — usunięcie


def call(fn, *args, **kw):
    """Błędy usługi → kody HTTP: 404 brak, 409 stan nie pozwala."""
    try:
        return fn(*args, **kw)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except merge_svc.MergeError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/properties/{property_id}/merge-candidates",
            summary="Kandydaci do scalenia nieruchomości (DATA-07, WEB-06)")  # fmt: skip
def property_candidates(property_id: int, session: SessionDep) -> dict[str, Any]:
    return merge_svc.property_info(session, actions.get_property(session, property_id))


@router.get("/merge-candidates", summary="Otwarci kandydaci do scalenia (DATA-07)")
def list_candidates(session: SessionDep) -> list[dict[str, Any]]:
    return merge_svc.open_candidates(session)


@router.post("/merge-candidates/find", summary="Wyszukaj kandydatów do scalenia (DATA-07)")
def find(session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    r = merge_svc.find_candidates(session, cfg)
    return {"open": r.open, "added": r.added, "removed": r.removed, "groups": r.groups}


@router.post("/merge-candidates/{candidate_id}/merge", summary="Scal parę (WEB-06)")
def merge(candidate_id: int, body: MergeBody, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    target, source = call(merge_svc.merge, session, cfg, candidate_id, body.target_id)
    return {"target_id": target.id, "merged_id": source.id}


@router.post("/merge-candidates/{candidate_id}/dismiss", summary="To nie duplikat (WEB-06)")
def dismiss(candidate_id: int, session: SessionDep) -> dict[str, Any]:
    c = call(merge_svc.dismiss, session, candidate_id)
    return {"id": c.id, "state": c.state.value}


@router.post("/merge-candidates/{candidate_id}/reopen", summary="Cofnij „to nie duplikat”")
def reopen(candidate_id: int, session: SessionDep) -> dict[str, Any]:
    c = call(merge_svc.reopen, session, candidate_id)
    return {"id": c.id, "state": c.state.value}


@router.post("/properties/{property_id}/split", summary="Rozdziel scaloną nieruchomość (WEB-06)")
def split(property_id: int, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    prop, target = call(merge_svc.split, session, cfg, property_id)
    return {"property_id": prop.id, "was_merged_into": target.id}


@router.put("/listings/{listing_id}/phone", summary="Telefon ogłoszenia wpisany ręcznie (SCAN-06)")
def set_phone(listing_id: int, body: PhoneBody, session: SessionDep) -> dict[str, Any]:
    lst = call(merge_svc.set_phone, session, listing_id, body.phone)
    return {"id": lst.id, "phone": lst.phone, "phone_source": lst.phone_source}
