"""REST `/api/v1` (API-01). Każda akcja strony ma tu odpowiednik wołający tę samą usługę."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.models import Analysis, JobRun, Property, PropertyStatus
from realestate.services import comparables as comp
from realestate.services import criteria as crit
from realestate.services import details, llm_queue
from realestate.services import listing_query as lq
from realestate.services import stats as stats_svc
from realestate.services.properties import set_notes, set_status

from . import actions
from .deps import get_cfg, get_session, killer, launcher

router = APIRouter(prefix="/api/v1", tags=["api"])
# RENT-06: próba najmu „whole” (całe mieszkanie) albo „split” (po podziale na dwa)
VariantQ = Annotated[Literal["whole", "split"], Query(description="wariant próby najmu")]

SessionDep = Annotated[Session, Depends(get_session)]
CfgDep = Annotated[AppConfig, Depends(get_cfg)]
LaunchDep = Annotated[Any, Depends(launcher)]
KillDep = Annotated[Any, Depends(killer)]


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
    sort2: str | None = None
    order2: str | None = None
    sort3: str | None = None
    order3: str | None = None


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


# --- E1.7: szczegóły, edycja, najem, przeliczanie, zadania ---------------------------------


class OverrideValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Any


class ExcludedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    excluded: bool


class IgnoredBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ignored: bool


class RentalUrl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rollback: bool = False
    force: bool = False


class JobBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    property_id: int | None = None
    # analiza (LLM-06): „od” — czas lokalny RRRR-MM-DDTGG:MM
    since: str | None = None
    queue_only: bool = False
    include_analyzed: bool = False
    floorplan: bool | None = None  # LLM-08: ocena rzutu (None — domyślnie z konfiguracji)


class QueueAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[int] = []
    criteria: dict[str, Any] | None = None  # „wszystkie wyniki wyszukiwania” wg kryteriów listy
    include_analyzed: bool = False


class QueueRemove(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[int] | None = None  # None = cała kolejka


def _detail(session: Session, cfg: AppConfig, property_id: int) -> dict[str, Any]:
    d = details.property_detail(session, cfg, property_id)
    if d is None:
        raise HTTPException(404, f"Brak nieruchomości {property_id}")
    return d.as_dict()


@router.get("/properties/{property_id}", summary="Szczegóły (WEB-04)")
def get_property(property_id: int, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    return _detail(session, cfg, property_id)


@router.patch("/properties/{property_id}/overrides", summary="Edycja wielu pól (WEB-05)")
def patch_overrides(
    property_id: int, body: dict[str, Any], request: Request, session: SessionDep, cfg: CfgDep
) -> dict[str, Any]:
    """Wartość `null` lub pusta usuwa nadpisanie (wraca wartość ze skanu/LLM). Przelicza."""
    prop = actions.get_property(session, property_id)
    actions.apply_edits(request, session, cfg, prop, body)
    return _detail(session, cfg, property_id)


@router.put("/properties/{property_id}/overrides/{field}", summary="Nadpisanie pola (DATA-02)")
def put_override(
    property_id: int, field: str, body: OverrideValue, request: Request,
    session: SessionDep, cfg: CfgDep,
) -> dict[str, Any]:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.apply_edits(request, session, cfg, prop, {field: body.value})
    return _detail(session, cfg, property_id)


@router.delete("/properties/{property_id}/overrides/{field}", summary="Usuń nadpisanie")
def delete_override(
    property_id: int, field: str, request: Request, session: SessionDep, cfg: CfgDep
) -> dict[str, Any]:
    prop = actions.get_property(session, property_id)
    actions.apply_edits(request, session, cfg, prop, {field: None})
    return _detail(session, cfg, property_id)


@router.post("/properties/{property_id}/recalc", summary="Przelicz (CALC-08)")
def recalc_property(property_id: int, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    actions.recalc_one(session, cfg, actions.get_property(session, property_id))
    return _detail(session, cfg, property_id)


@router.post("/properties/{property_id}/analyze", status_code=202,
             summary="Wymuś analizę LLM — zadanie w tle (LLM-03)")  # fmt: skip
def analyze_property(
    property_id: int, session: SessionDep, cfg: CfgDep, launch_fn: LaunchDep
) -> dict[str, Any]:
    actions.get_property(session, property_id)
    run = actions.launch(launch_fn, session, cfg, "analyze", property_id)
    return actions.job_dict(run)


@router.post("/properties/{property_id}/rentals", summary="Dodaj ofertę najmu po linku (RENT-05)")
def add_rental(
    property_id: int, body: RentalUrl, request: Request, session: SessionDep, cfg: CfgDep,
    variant: VariantQ = "whole",
) -> dict[str, Any]:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.add_rental(request, session, cfg, prop, body.url, variant)
    return _detail(session, cfg, property_id)


@router.patch("/properties/{property_id}/rentals/{rental_id}",
              summary="Wyklucz/przywróć ofertę dla nieruchomości (RENT-05)")  # fmt: skip
def patch_property_rental(
    property_id: int, rental_id: int, body: ExcludedBody, session: SessionDep, cfg: CfgDep,
    variant: VariantQ = "whole",
) -> dict[str, Any]:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.set_excluded(session, cfg, prop, rental_id, body.excluded, variant)
    return _detail(session, cfg, property_id)


@router.patch("/rentals/{rental_id}", summary="Ignoruj ofertę globalnie (RENT-05)")
def patch_rental(
    rental_id: int, body: IgnoredBody, session: SessionDep, cfg: CfgDep
) -> dict[str, Any]:
    res = actions.set_ignored(session, cfg, rental_id, body.ignored)
    return {"rental_id": rental_id, "ignored": body.ignored, "recalculated": res.computed}


class RentalIds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rental_ids: list[int] = Field(min_length=1)


@router.get("/properties/{property_id}/rental-map",
            summary="Oferty najmu na mapie wokół nieruchomości (WEB-12)")  # fmt: skip
def get_rental_map(
    property_id: int, session: SessionDep, cfg: CfgDep, variant: VariantQ = "whole"
) -> dict[str, Any]:
    prop = actions.get_property(session, property_id)
    return actions.rental_map(session, cfg, prop, variant)


@router.get("/properties/{property_id}/area-map", summary="Mapa okolicy (WEB-14)")
def get_area_map(property_id: int, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    return actions.area_map(cfg, actions.get_property(session, property_id))


class LocationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


@router.put("/properties/{property_id}/location",
            summary="Lokalizacja ręczna z mapy + przeliczenie (GEO-03, WEB-16)")  # fmt: skip
def put_location(
    property_id: int, body: LocationBody, session: SessionDep, cfg: CfgDep
) -> dict[str, Any]:
    """Odpowiedź = nowe dane mapy okolicy."""
    prop = actions.get_property(session, property_id)
    actions.set_location(session, cfg, prop, body.lat, body.lon)
    return actions.area_map(cfg, prop)


@router.delete("/properties/{property_id}/location",
               summary="Przywróć lokalizację z geokodowania + przeliczenie (GEO-03)")  # fmt: skip
def delete_location(property_id: int, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    prop = actions.get_property(session, property_id)
    actions.restore_location(session, cfg, prop)
    return actions.area_map(cfg, prop)


@router.get("/properties/{property_id}/sale-map",
            summary="Oferty sprzedaży na mapie — próba rabatu (WEB-15)")  # fmt: skip
def get_sale_map(property_id: int, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    return actions.sale_map(session, cfg, actions.get_property(session, property_id))


@router.post("/properties/{property_id}/rentals/link",
             summary="Dodaj oferty najmu z bazy do porównania (WEB-12, RENT-05)")  # fmt: skip
def link_rentals(
    property_id: int, body: RentalIds, session: SessionDep, cfg: CfgDep,
    variant: VariantQ = "whole",
) -> dict[str, Any]:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.link_rentals(session, cfg, prop, body.rental_ids, variant)
    return actions.rental_map(session, cfg, prop, variant)


@router.delete("/properties/{property_id}/rentals/{rental_id}",
               summary="Usuń ofertę najmu z porównania (WEB-12, RENT-05)")  # fmt: skip
def unlink_rental(
    property_id: int, rental_id: int, session: SessionDep, cfg: CfgDep,
    variant: VariantQ = "whole",
) -> dict[str, Any]:  # fmt: skip
    prop = actions.get_property(session, property_id)
    actions.unlink_rental(session, cfg, prop, rental_id, variant)
    return actions.rental_map(session, cfg, prop, variant)


class ComparableRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str = Field(description="ID nieruchomości albo link do oferty sprzedaży")


def _comparables(session: Session, property_id: int) -> list[dict[str, Any]]:
    prop = actions.get_property(session, property_id)
    a = session.scalar(
        select(Analysis).where(Analysis.property_id == property_id).order_by(Analysis.id.desc())
    )
    return [r.as_dict() for r in comp.sample_rows(session, prop, a)]


@router.get("/properties/{property_id}/comparables", summary="Próba rabatu (CALC-09)")
def list_comparables(property_id: int, session: SessionDep) -> list[dict[str, Any]]:
    return _comparables(session, property_id)


@router.post("/properties/{property_id}/comparables",
             summary="Dodaj ofertę sprzedaży do próby rabatu (CALC-09)")  # fmt: skip
def add_comparable(
    property_id: int, body: ComparableRef, request: Request, session: SessionDep, cfg: CfgDep
) -> list[dict[str, Any]]:
    prop = actions.get_property(session, property_id)
    actions.add_comparable(request, session, cfg, prop, body.ref)
    return _comparables(session, property_id)


@router.patch("/properties/{property_id}/comparables/{other_id}",
              summary="Usuń z próby / przywróć (CALC-09)")  # fmt: skip
def patch_comparable(
    property_id: int, other_id: int, body: ExcludedBody, session: SessionDep, cfg: CfgDep
) -> list[dict[str, Any]]:
    prop = actions.get_property(session, property_id)
    actions.set_comparable_excluded(session, cfg, prop, other_id, body.excluded)
    return _comparables(session, property_id)


@router.delete("/properties/{property_id}/comparables/{other_id}",
               summary="Cofnij zmianę ręczną próby (CALC-09)")  # fmt: skip
def delete_comparable(
    property_id: int, other_id: int, session: SessionDep, cfg: CfgDep
) -> list[dict[str, Any]]:
    prop = actions.get_property(session, property_id)
    actions.remove_comparable(session, cfg, prop, other_id)
    return _comparables(session, property_id)


@router.post("/jobs", status_code=202, summary="Uruchom zadanie w tle (WEB-07, JOB-01)")
def start_job(
    body: JobBody, session: SessionDep, cfg: CfgDep, launch_fn: LaunchDep
) -> dict[str, Any]:
    extra = None
    if body.kind == "analyze" and body.property_id is None:
        extra = actions.analyze_args(body.since, body.include_analyzed, body.queue_only,
                                     body.floorplan)  # fmt: skip
    elif body.kind == "analyze" and body.floorplan:
        extra = ["--floorplan"]
    run = actions.launch(launch_fn, session, cfg, body.kind, body.property_id, extra)
    return actions.job_dict(run)


class LoanBody(BaseModel):
    """Domyślne parametry kredytu (WEB-22); pominięte pole — bez zmian."""

    model_config = ConfigDict(extra="forbid")
    down_payment_pct: float | None = None
    interest_pct: float | None = None
    years: int | None = None
    commission_pct: float | None = None


@router.get("/settings/loan", summary="Domyślne parametry kredytu (WEB-22)")
def get_loan_defaults(cfg: CfgDep) -> dict[str, Any]:
    return cfg.loan.model_dump()


@router.put("/settings/loan", summary="Zmień domyślne parametry kredytu i przelicz (WEB-22)")
def put_loan_defaults(
    body: LoanBody, session: SessionDep, cfg: CfgDep, launch_fn: LaunchDep
) -> dict[str, Any]:
    values = body.model_dump(exclude_none=True)
    loan, run, why = actions.save_loan_defaults(launch_fn, session, cfg, values)
    return {"loan": loan.model_dump(), "job": actions.job_dict(run) if run else None,
            "recalc_not_started": why}  # fmt: skip


@router.get("/jobs", summary="Historia przebiegów (JOB-01)")
def list_jobs(session: SessionDep, limit: int = 50) -> list[dict[str, Any]]:
    q = select(JobRun).order_by(JobRun.id.desc()).limit(max(1, min(limit, 500)))
    return [actions.job_dict(r) for r in session.scalars(q)]


@router.get("/jobs/{job_id}", summary="Przebieg z logiem")
def get_job(job_id: int, session: SessionDep) -> dict[str, Any]:
    run = session.get(JobRun, job_id)
    if run is None:
        raise HTTPException(404, f"Brak przebiegu {job_id}")
    return actions.job_dict(run, with_log=True)


@router.post("/jobs/{job_id}/cancel", summary="Zatrzymaj (i wycofaj) przebieg (JOB-03)")
def cancel_job(
    job_id: int, body: CancelBody, session: SessionDep, cfg: CfgDep, kill: KillDep
) -> dict[str, Any]:
    """Żywy proces kończy się sam w bezpiecznym punkcie (stan `running` z `cancel_requested_at`);
    martwy lub `force` — od razu `cancelled`. `rollback` usuwa rekordy utworzone przez przebieg."""
    run = actions.cancel(session, cfg, job_id, body.rollback, body.force, kill)
    return actions.job_dict(run)


@router.get("/stats", summary="Statystyki i stan bazy (WEB-09)")
def get_stats(session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    return stats_svc.stats(session, cfg)


@router.get("/llm-queue", summary="Kolejka analizy LLM (LLM-06)")
def get_queue(session: SessionDep) -> dict[str, Any]:
    ids = llm_queue.queued_ids(session)
    return {"count": len(ids), "ids": ids}


@router.post("/llm-queue", summary="Dodaj do kolejki analizy LLM (WEB-11)")
def add_to_queue(body: QueueAdd, session: SessionDep, cfg: CfgDep) -> dict[str, Any]:
    ids = list(body.ids)
    if body.criteria is not None:
        try:
            c = lq.Criteria.model_validate(body.criteria)
        except ValidationError as e:
            raise HTTPException(422, f"Kryteria: {e.errors()[0]['msg']}") from e
        ids += lq.query_ids(session, cfg, c)
    res = llm_queue.add(session, ids, include_analyzed=body.include_analyzed)
    return asdict(res)


@router.delete("/llm-queue", summary="Usuń z kolejki analizy LLM")
def remove_from_queue(body: QueueRemove, session: SessionDep) -> dict[str, Any]:
    return asdict(llm_queue.remove(session, body.ids))
