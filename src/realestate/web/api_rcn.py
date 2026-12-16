"""REST `/api/v1` — próba transakcji RCN (RCN-04, RCN-05, API-01).

Osobny router (praca równoległa E2/E3.1); strony w `pages_rcn.py` wołają te same akcje.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import Analysis, Property
from realestate.services import rcn_admin
from realestate.services import rcn_map as rmap
from realestate.services.rental_map import NoLocation

from .actions import get_property
from .deps import get_cfg, get_session

router = APIRouter(prefix="/api/v1", tags=["rcn"])

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]


class RcnIds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rcn_ids: list[str] = Field(min_length=1, description="ID transakcji RCN")


class ExcludedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    excluded: bool


# --- akcje wspólne dla stron i API ----------------------------------------------------


def section(session: Session, cfg: AppConfig, prop: Property) -> dict[str, Any]:
    a = session.scalar(
        select(Analysis).where(Analysis.property_id == prop.id).order_by(Analysis.id.desc())
    )
    return rcn_admin.section(session, cfg, prop, a)


def add(session: Session, cfg: AppConfig, prop: Property, ids: list[str]) -> None:
    try:
        rcn_admin.add(session, cfg, prop, ids)
    except rcn_admin.RcnAdminError as e:
        session.rollback()
        raise HTTPException(422, str(e)) from e


def set_excluded(session: Session, cfg: AppConfig, prop: Property, rcn_id: str, value: bool):
    try:
        rcn_admin.set_excluded(session, cfg, prop, rcn_id, value)
    except rcn_admin.RcnAdminError as e:
        raise HTTPException(404, str(e)) from e


def remove(session: Session, cfg: AppConfig, prop: Property, rcn_id: str) -> None:
    try:
        rcn_admin.remove(session, cfg, prop, rcn_id)
    except rcn_admin.RcnAdminError as e:
        raise HTTPException(404, str(e)) from e


def rcn_map(session: Session, cfg: AppConfig, prop: Property) -> dict[str, Any]:
    try:
        return rmap.rcn_map(session, cfg, prop)
    except NoLocation as e:
        raise HTTPException(409, str(e)) from e


# --- endpointy ------------------------------------------------------------------------


@router.get("/properties/{property_id}/rcn", summary="Próba transakcji RCN (RCN-04)")
def get_rcn(property_id: int, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    return section(session, cfg, get_property(session, property_id))


@router.post("/properties/{property_id}/rcn",
             summary="Dodaj transakcje RCN do próby ręcznie (RCN-04, RCN-05)")  # fmt: skip
def post_rcn(property_id: int, body: RcnIds, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    prop = get_property(session, property_id)
    add(session, cfg, prop, body.rcn_ids)
    return section(session, cfg, prop)


@router.patch("/properties/{property_id}/rcn/{rcn_id}",
              summary="Wyklucz / przywróć transakcję RCN (RCN-04)")  # fmt: skip
def patch_rcn(
    property_id: int, rcn_id: str, body: ExcludedBody, session: SessionDep, cfg: CfgDep
) -> dict[str, Any]:
    prop = get_property(session, property_id)
    set_excluded(session, cfg, prop, rcn_id, body.excluded)
    return section(session, cfg, prop)


@router.delete("/properties/{property_id}/rcn/{rcn_id}",
               summary="Usuń z próby: ręczną — całkiem, automatyczną — wyklucz")  # fmt: skip
def delete_rcn(property_id: int, rcn_id: str, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    prop = get_property(session, property_id)
    remove(session, cfg, prop, rcn_id)
    return section(session, cfg, prop)


@router.get("/properties/{property_id}/rcn-map",
            summary="Transakcje RCN na mapie wokół nieruchomości (RCN-05)")  # fmt: skip
def get_rcn_map(property_id: int, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    return rcn_map(session, cfg, get_property(session, property_id))
