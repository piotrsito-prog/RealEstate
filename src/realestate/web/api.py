"""REST `/api/v1` (API-01). Każda akcja strony ma tu odpowiednik wołający tę samą usługę."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import Property, PropertyStatus
from realestate.services import criteria as crit
from realestate.services import listing_query as lq
from realestate.services.properties import set_notes, set_status

from .deps import get_cfg, get_session

router = APIRouter(prefix="/api/v1", tags=["api"])

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]


class PropertyPage(BaseModel):
    total: int
    page: int
    page_size: int
    pages: int
    items: list[dict[str, Any]]


class PropertyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: PropertyStatus | None = None
    notes: str | None = None


class CriteriaBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    filters: dict[str, Any] = {}
    sort: str | None = None
    order: str | None = None


def row_of(session: Session, cfg: AppConfig, property_id: int) -> lq.PropertyRow:
    rows = lq.load_rows(session, cfg, ids=[property_id])
    if not rows:
        raise HTTPException(404, f"Brak nieruchomości {property_id}")
    return rows[0]


@router.get("/properties", response_model=PropertyPage, summary="Lista z filtrami (WEB-01/02)")
def list_properties(
    criteria: Annotated[lq.Criteria, Query()], session: SessionDep, cfg: CfgDep
) -> PropertyPage:
    try:
        page = lq.query(session, cfg, criteria)
    except lq.UnknownProfileName as e:
        raise HTTPException(422, str(e)) from e
    return PropertyPage(
        total=page.total,
        page=page.page,
        page_size=page.page_size,
        pages=page.pages,
        items=[r.as_dict() for r in page.rows],
    )


@router.patch("/properties/{property_id}", summary="Status i notatki (WEB-03, DATA-05)")
def patch_property(
    property_id: int, body: PropertyPatch, session: SessionDep, cfg: CfgDep
) -> dict[str, Any]:
    prop = session.get(Property, property_id)
    if prop is None:
        raise HTTPException(404, f"Brak nieruchomości {property_id}")
    fields = body.model_fields_set
    if "status" in fields and body.status is not None:
        set_status(session, prop, body.status)
    if "notes" in fields:
        set_notes(session, prop, body.notes)
    session.commit()
    return row_of(session, cfg, property_id).as_dict()


@router.get("/criteria", summary="Zapisane kryteria (WEB-02)")
def list_criteria(cfg: CfgDep) -> list[str]:
    return crit.list_names(cfg)


@router.get("/criteria/{name}")
def get_criteria(name: str, cfg: CfgDep) -> dict[str, Any]:
    try:
        c = crit.load(cfg, name)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    except crit.CriteriaError as e:
        raise HTTPException(422, str(e)) from e
    return crit.to_file_data(name, c)


@router.put("/criteria/{name}")
def put_criteria(name: str, body: CriteriaBody, cfg: CfgDep) -> dict[str, Any]:
    try:
        c = crit.from_file_data(body.model_dump())
        slug = crit.save(cfg, name, c)
    except crit.CriteriaError as e:
        raise HTTPException(422, str(e)) from e
    return crit.to_file_data(slug, c)


@router.delete("/criteria/{name}", status_code=204)
def delete_criteria(name: str, cfg: CfgDep) -> Response:
    try:
        found = crit.delete(cfg, name)
    except crit.CriteriaError as e:
        raise HTTPException(422, str(e)) from e
    if not found:
        raise HTTPException(404, f"Brak kryteriów: {name}")
    return Response(status_code=204)


@router.get("/meta", summary="Wartości do formularzy")
def meta(session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    return {
        "profiles": [p.name for p in cfg.search_profiles],
        "districts": lq.districts(session),
        "statuses": [s.value for s in PropertyStatus],
        "flags": list(lq.FLAGS),
        "sort_keys": list(lq.SORT_KEYS),
    }
