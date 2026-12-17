"""Szczegóły nieruchomości (WEB-04): wszystkie dane widoku w jednej strukturze dla WWW i API."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import Analysis, LlmResult, Property

from .calc import fee_rate, rental_fee_view
from .comparables import ComparableRow, sample_rows
from .edit import COST_FIELDS, FIELD_TYPES, LOAN_FIELDS, input_value, loan_default, source_value
from .explain import formulas
from .listing_query import PropertyRow, load_rows
from .matching import target
from .properties import effective_value, has_override
from .rcn_admin import section as rcn_section

FIELD_LABELS = {
    "title": "Tytuł", "street": "Ulica", "building_no": "Numer budynku", "district": "Dzielnica",
    "city": "Miasto", "lat": "Szerokość geogr.", "lon": "Długość geogr.", "area_m2": "Metraż [m²]",
    "rooms": "Pokoje", "floor": "Piętro", "floors_total": "Liczba pięter", "market": "Rynek",
    "renovation": "Stan (remont)", "furnished": "Umeblowane", "heating": "Ogrzewanie",
    "share_pct": "Udział [%]", "auction": "Licytacja",
    "broker": "Pośrednik",
    "broker_fee_pct": "Prowizja [%]", "monthly_admin_fee": "Czynsz admin. [zł/mies.]",
    "key_money": "Odstępne [zł]", "utilities_desc": "Media (opis)", "price": "Cena [zł]",
    "monthly_rent_estimate": "Szacowany najem z czynszem [zł/mies.]",
    "split_potential": "Potencjał podziału (rzut)",
}  # fmt: skip
FIELD_ORDER = list(FIELD_LABELS)  # tabela „Dane (edycja)”
COST_LABELS = {"renovation_cost": "Remont [zł]", "furnishing_cost": "Umeblowanie [zł]",
               "split_adaptation_cost": "Adaptacja do podziału [zł]"}  # fmt: skip
LOAN_LABELS = {"loan_down_payment_pct": "Wkład własny [%]",
               "loan_interest_pct": "Oprocentowanie [%]", "loan_years": "Okres [lata]",
               "loan_commission_pct": "Prowizja banku [%]"}  # fmt: skip
assert set(FIELD_ORDER) | set(COST_FIELDS) | set(LOAN_FIELDS) == set(FIELD_TYPES)


def _plain(v: Any) -> Any:
    return getattr(v, "value", v)


@dataclass
class FieldView:
    name: str
    label: str
    value: Any  # efektywna
    source_value: Any  # ze skanu/LLM (kolumna)
    overridden: bool
    kind: str  # str/float/int/bool/enum
    input_value: str = ""  # wartość startowa pola formularza (WEB-05)


@dataclass
class PropertyDetail:
    row: PropertyRow
    prop: Property
    fields: list[FieldView]
    analysis: Analysis | None
    llm: LlmResult | None
    listings: list[dict[str, Any]] = field(default_factory=list)
    rentals: list[dict[str, Any]] = field(default_factory=list)
    split_rentals: list[dict[str, Any]] = field(default_factory=list)  # RENT-06
    comparables: list[ComparableRow] = field(default_factory=list)
    formulas: dict[str, str] = field(default_factory=dict)  # WEB-13
    costs: dict[str, FieldView] = field(default_factory=dict)  # CALC-10, WEB-18
    loan: dict[str, FieldView] = field(default_factory=dict)  # WEB-22: parametry kredytu

    @property
    def split_overridden(self) -> bool:  # CALC-11: korekta ręczna oceny rzutu
        return has_override(self.prop, "split_potential")

    rcn: dict[str, Any] = field(default_factory=dict)  # RCN-04: sekcja transakcji RCN

    def as_dict(self) -> dict[str, Any]:
        a = self.analysis
        return {
            "property": self.row.as_dict(),
            "fields": [
                {
                    "name": f.name,
                    "value": f.value,
                    "source_value": f.source_value,
                    "overridden": f.overridden,
                }
                for f in [*self.fields, *self.costs.values(), *self.loan.values()]
            ],
            "analysis": None
            if a is None
            else {
                c.name: _plain(getattr(a, c.name))
                for c in Analysis.__table__.columns
                if c.name not in ("id",)
            }
            | {"computed_at": a.computed_at.isoformat(), "formulas": self.formulas},
            "listings": self.listings,
            "rentals": self.rentals,
            "split_rentals": self.split_rentals,
            "comparables": [c.as_dict() for c in self.comparables],
            "rcn": self.rcn,
            "split": {  # LLM-08, CALC-11
                "potential": _plain(effective_value(self.prop, "split_potential")),
                "model_potential": self.prop.split_potential,
                "overridden": self.split_overridden,
                "reason": self.prop.split_reason,
                "checked_at": self.prop.split_checked_at.isoformat()
                if self.prop.split_checked_at
                else None,
                "floorplan_url": self.prop.split_floorplan_url,
                "raw": self.prop.split_raw,
            },
            "llm": None
            if self.llm is None
            else {
                "provider": self.llm.provider,
                "model": self.llm.model,
                "created_at": self.llm.created_at.isoformat(),
                "valid": self.llm.valid,
                "attempts": self.llm.attempts,
                "error": self.llm.error,
                "raw": self.llm.raw_json,
            },
        }


def _kind(name: str) -> str:
    t = FIELD_TYPES[name]
    return t.__name__ if t in (str, float, int, bool) else "enum"


def property_detail(
    session: Session, cfg: AppConfig, property_id: int, now: datetime | None = None
) -> PropertyDetail | None:
    prop = session.get(Property, property_id)
    if prop is None:
        return None
    now = now or utcnow()
    [row] = load_rows(session, cfg, now, ids=[property_id])
    fields = []
    for name in FIELD_ORDER:
        fields.append(FieldView(
            name=name, label=FIELD_LABELS[name], value=_plain(effective_value(prop, name)),
            source_value=_plain(source_value(prop, name)), overridden=has_override(prop, name),
            kind=_kind(name), input_value=input_value(prop, name),
        ))  # fmt: skip
    costs = {
        name: FieldView(
            name=name, label=COST_LABELS[name], value=effective_value(prop, name),
            source_value=None, overridden=has_override(prop, name), kind="float",
            input_value=input_value(prop, name, session),
        )
        for name in COST_FIELDS
    }  # fmt: skip
    loan = {
        name: FieldView(
            name=name, label=LOAN_LABELS[name],
            value=_plain(effective_value(prop, name)) if has_override(prop, name)
            else loan_default(cfg, name),
            source_value=loan_default(cfg, name), overridden=has_override(prop, name),
            kind=_kind(name), input_value=input_value(prop, name, cfg=cfg),
        )
        for name in LOAN_FIELDS
    }  # fmt: skip
    a = session.scalar(
        select(Analysis)
        .where(Analysis.property_id == prop.id)
        .order_by(Analysis.computed_at.desc())
    )
    llm = session.scalar(
        select(LlmResult).where(LlmResult.property_id == prop.id).order_by(LlmResult.id.desc())
    )
    listings = []
    for lst in sorted(prop.listings, key=lambda x: (not x.active, x.id)):
        listings.append({
            "id": lst.id, "portal": lst.portal, "portal_id": lst.portal_id, "url": lst.url,
            "title": lst.title, "price": lst.price, "active": lst.active,
            "published_at": lst.published_at.isoformat() if lst.published_at else None,
            "published_at_estimated": lst.published_at_estimated,
            "first_seen_at": lst.first_seen_at.isoformat(), "agency_name": lst.agency_name,
            "agent_name": lst.agent_name, "phone": lst.phone, "is_business": lst.is_business,
            "phone_source": lst.phone_source,
            "price_history": [
                {"observed_at": h.observed_at.isoformat(), "price": h.price}
                for h in sorted(lst.price_history, key=lambda h: (h.observed_at, h.id))
            ],
        })  # fmt: skip
    rate = fee_rate(cfg, a.inputs if a is not None else None)
    whole_area, split_area = target(prop, "whole")[0], target(prop, "split")[0]
    rentals = _rental_rows(prop.rental_links, cfg, rate, whole_area)
    return PropertyDetail(row=row, prop=prop, fields=fields, analysis=a, llm=llm,
                          listings=listings, rentals=rentals,
                          split_rentals=_rental_rows(prop.split_rental_links, cfg, rate,
                                                     split_area),
                          comparables=sample_rows(session, prop, a),
                          formulas=formulas(a), costs=costs, loan=loan,
                          rcn=rcn_section(session, cfg, prop, a))  # fmt: skip


def _rental_rows(links_in, cfg: AppConfig, rate: float,
                 target_area: float | None) -> list[dict[str, Any]]:  # fmt: skip
    """Powiązane oferty najmu (wariant „całe” albo „po podziale”) od najbliższych."""
    rentals = []
    links = sorted(links_in, key=lambda x: (x.distance_m is None, x.distance_m or 0))
    for link in links:
        r = link.rental
        rentals.append({
            "rental_id": r.id, "portal_id": r.portal_id, "url": r.url, "title": r.title,
            "street": " ".join(x for x in (r.street, r.building_no) if x) or None,
            "district": r.district, "rent": r.rent, "admin_fee": r.admin_fee,
            "area_m2": r.area_m2, "rooms": r.rooms, "distance_m": link.distance_m,
            "precision": _plain(r.geo_precision), "active": r.active, "ignored": r.ignored,
            "excluded": link.excluded, "manual": link.manual, "auto": link.auto,
        } | rental_fee_view(r.rent, r.admin_fee, r.area_m2, target_area, rate, cfg))  # fmt: skip
    return rentals
