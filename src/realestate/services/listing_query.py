"""Lista nieruchomości: wiersze, flagi, filtry, sortowanie (WEB-01, WEB-02, DATA-05, DATA-06).

Wiersze budowane są z bazy (nieruchomość + bieżąca analiza + ogłoszenia), a filtrowanie
i sortowanie odbywa się w Pythonie na wartościach efektywnych (nadpisania ręczne, DATA-02)
— przy jednym użytkowniku i kilku tysiącach nieruchomości wystarczająco szybko.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from realestate.config import AppConfig, SearchProfile
from realestate.db.base import utcnow
from realestate.db.models import (
    Analysis,
    AnalysisState,
    Heating,
    Listing,
    Market,
    Property,
    PropertyStatus,
)
from realestate.portals.base import fold

from .properties import effective_value, has_location
from .scan import in_range

Flag = Literal[
    "new",
    "opportunity",
    "price_drop",
    "low_data",
    "assumption",
    "no_location",
    "pending",
    "queued",
    "share",
    "auction",
    "merge",  # kandydat do scalenia (DATA-07, E3.1)
    "split",  # potencjał podziału z rzutu — „tak” (CALC-11)
]
FLAGS: tuple[str, ...] = Flag.__args__  # type: ignore[attr-defined]

SortKey = Literal[
    "id", "address", "district", "area_m2", "rooms", "price", "price_m2", "renovation_cost",
    "broker_cost", "pcc_cost", "final_price_m2", "total_investment", "annual_rent_net",
    "roi_pct", "cash_on_cash_pct", "discount_pct", "first_seen_at", "status",
    "discount_rcn_pct", "roi_split",
]  # fmt: skip
SORT_KEYS: tuple[str, ...] = SortKey.__args__  # type: ignore[attr-defined]

DEFAULT_STATUSES = [PropertyStatus.NEW, PropertyStatus.WATCHED, PropertyStatus.CONTACT]


# pola wielokrotnego wyboru
LIST_FIELDS = ("districts", "markets", "heating", "statuses", "flags", "opportunity_sources",
               "split")  # fmt: skip
SplitFilter = Literal["yes", "no", "uncertain", "unchecked"]
OpportunitySource = Literal["offers", "rcn"]  # CALC-07: źródło okazji


class Criteria(BaseModel):
    """Kryteria widoku listy — także zawartość plików kryteriów (WEB-02, REP-02)."""

    model_config = ConfigDict(extra="forbid")

    profile: str | None = None
    districts: list[str] = Field(default_factory=list)
    markets: list[Market] = Field(default_factory=list)  # nieznany rynek = wtórny (CALC-01)
    heating: list[Heating] = Field(default_factory=list)  # DATA-09
    share: Literal["whole", "partial"] | None = None  # DATA-10: całość / udział
    auction: bool | None = None  # DATA-11: licytacja tak / nie (nieznane = nie)
    split: list[SplitFilter] = Field(default_factory=list)  # CALC-11: ocena rzutu
    price_min: float | None = None
    price_max: float | None = None
    price_m2_min: float | None = None
    price_m2_max: float | None = None
    area_min: float | None = None
    area_max: float | None = None
    rooms_min: int | None = None
    rooms_max: int | None = None
    roi_min: float | None = None
    roi_max: float | None = None
    roi_split_min: float | None = None  # CALC-12: ROI wariantu po podziale
    roi_split_max: float | None = None
    discount_min: float | None = None
    discount_max: float | None = None
    discount_rcn_min: float | None = None  # rabat vs RCN (CALC-07, RCN-03)
    discount_rcn_max: float | None = None
    # okazja z wybranego źródła (którekolwiek z listy)
    opportunity_sources: list[OpportunitySource] = Field(default_factory=list)
    statuses: list[PropertyStatus] = Field(default_factory=lambda: list(DEFAULT_STATUSES))
    flags: list[Flag] = Field(default_factory=list)
    first_seen_from: date | None = None
    first_seen_to: date | None = None
    active: bool | None = True
    sort: SortKey = "roi_pct"
    order: Literal["asc", "desc"] = "desc"
    # drugi i trzeci poziom sortowania (WEB-02): przy równych wartościach poprzedniego poziomu
    sort2: SortKey | None = None
    order2: Literal["asc", "desc"] = "asc"
    sort3: SortKey | None = None
    order3: Literal["asc", "desc"] = "asc"
    page: int = Field(default=1, ge=1)
    page_size: int | None = Field(default=None, ge=1, le=500)

    @field_validator("*", mode="before")
    @classmethod
    def _empty_is_none(cls, v: Any, info) -> Any:
        """Puste pola formularza = brak kryterium; puste elementy list pomijane."""
        if isinstance(v, str) and v.strip() == "":
            return [] if info.field_name in LIST_FIELDS else None
        if isinstance(v, list):
            return [x for x in v if not (isinstance(x, str) and x.strip() == "")]
        return v

    @field_validator("statuses", mode="after")
    @classmethod
    def _statuses_default(cls, v: list[PropertyStatus]) -> list[PropertyStatus]:
        return v or list(DEFAULT_STATUSES)

    def then_sort(self) -> list[tuple[str, str]]:
        """Dalsze poziomy sortowania (bez pustych) — `[(klucz, kierunek), ...]`."""
        return [(k, o) for k, o in ((self.sort2, self.order2), (self.sort3, self.order3)) if k]

    def view_dict(self) -> dict[str, Any]:
        """Kryteria bez stronicowania (do zapisu w pliku / „ostatnie kryteria”)."""
        return self.model_dump(mode="json", exclude={"page", "page_size"})


@dataclass
class PropertyRow:
    """Wiersz listy (WEB-01) — wartości efektywne i bieżąca analiza."""

    id: int
    title: str | None
    address: str
    district: str | None
    url: str | None
    portal: str | None
    area_m2: float | None
    rooms: int | None
    floor: int | None
    price: float | None
    price_m2: float | None
    market: str | None = None
    renovation: str | None = None
    heating: str | None = None
    share_pct: float | None = None  # None = całość
    auction: bool = False
    split_potential: str | None = None  # CALC-11: yes/no/uncertain; None — brak oceny
    split_checked: bool = False
    renovation_cost: float | None = None
    broker_cost: float | None = None
    pcc_cost: float | None = None
    final_price_m2: float | None = None
    total_investment: float | None = None
    annual_rent_net: float | None = None
    monthly_rent: float | None = None
    roi_pct: float | None = None
    roi_split: float | None = None  # CALC-12
    cash_on_cash_pct: float | None = None
    discount_pct: float | None = None  # rabat vs oferty (CALC-06)
    discount_source: str | None = None
    discount_rcn_pct: float | None = None  # rabat vs RCN (RCN-03)
    rcn_sample_size: int | None = None
    opportunity_sources: list[str] = field(default_factory=list)  # offers / rcn (CALC-07)
    rent_sample_size: int | None = None
    status: str = "new"
    notes: str | None = None
    first_seen_at: datetime | None = None
    active: bool = True
    analysis_state: str = "pending"
    flags: list[str] = field(default_factory=list)
    merge_color: str | None = None  # kolor grupy kandydatów do scalenia (WEB-01, E3.1)

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["first_seen_at"] = self.first_seen_at.isoformat() if self.first_seen_at else None
        return d


@dataclass
class Page:
    rows: list[PropertyRow]
    total: int
    page: int
    page_size: int

    @property
    def pages(self) -> int:
        return max(1, -(-self.total // self.page_size))


# --- wiersze ---------------------------------------------------------------------------


def _ev(prop: Property, f: str) -> Any:
    return effective_value(prop, f)


def _enum_str(v: Any) -> str | None:
    return None if v is None else str(getattr(v, "value", v))


def price_dropped(prop: Property, now: datetime, days: int) -> bool:
    """Ostatnia zmiana ceny aktywnego ogłoszenia to spadek, nie starszy niż `days` dni."""
    cutoff = now - timedelta(days=days)
    for lst in prop.listings:
        if not lst.active or len(lst.price_history) < 2:
            continue
        hist = sorted(lst.price_history, key=lambda h: (h.observed_at, h.id or 0))
        last, prev = hist[-1], hist[-2]
        if last.price < prev.price and last.observed_at >= cutoff:
            return True
    return False


def _main_listing(prop: Property) -> Listing | None:
    active = [x for x in prop.listings if x.active]
    pool = active or list(prop.listings)
    if not pool:
        return None
    return min(pool, key=lambda x: (x.price is None, x.price or 0, x.id))


def build_row(prop: Property, a: Analysis | None, cfg: AppConfig, now: datetime) -> PropertyRow:
    street, number = _ev(prop, "street"), _ev(prop, "building_no")
    district = _ev(prop, "district")
    addr = " ".join(x for x in (street, number) if x) or (prop.title or f"#{prop.id}")
    lst = _main_listing(prop)
    price = _ev(prop, "price")
    area = _ev(prop, "area_m2")
    share_raw = _ev(prop, "share_pct")
    share = None if share_raw is None or float(share_raw) >= 100 else float(share_raw)
    frac = 1.0 if share is None else share / 100
    row = PropertyRow(
        id=prop.id,
        title=prop.title,
        address=addr,
        district=district,
        url=lst.url if lst else None,
        portal=lst.portal if lst else None,
        area_m2=area,
        rooms=_ev(prop, "rooms"),
        floor=_ev(prop, "floor"),
        price=price,
        market=_enum_str(_ev(prop, "market")),
        renovation=_enum_str(_ev(prop, "renovation")),
        heating=_enum_str(_ev(prop, "heating")),
        share_pct=share,
        auction=bool(_ev(prop, "auction")),
        split_potential=_enum_str(_ev(prop, "split_potential")),
        split_checked=prop.split_checked_at is not None or _ev(prop, "split_potential") is not None,
        price_m2=(price / (area * frac)) if price and area else None,  # całości (DATA-10)
        status=_enum_str(prop.status) or "new",
        notes=prop.notes,
        first_seen_at=prop.first_seen_at,
        active=bool(prop.active),
        analysis_state=_enum_str(prop.analysis_state) or "pending",
    )
    if a is not None:
        row.renovation_cost = a.renovation_cost
        row.broker_cost = a.broker_cost
        row.pcc_cost = a.pcc_cost
        row.total_investment = a.total_investment
        row.final_price_m2 = (
            a.total_investment / (area * frac) if a.total_investment and area else None
        )
        row.annual_rent_net = a.annual_rent_net
        row.monthly_rent = a.monthly_rent
        row.roi_pct = a.roi_pct
        row.roi_split = a.roi_split
        row.cash_on_cash_pct = a.cash_on_cash_pct
        row.rent_sample_size = a.rent_sample_size
        if a.discount_vs_offers_pct is not None:
            row.discount_pct, row.discount_source = a.discount_vs_offers_pct, "offers"
        row.discount_rcn_pct = a.discount_vs_rcn_pct
        row.rcn_sample_size = a.rcn_sample_size
        row.opportunity_sources = [
            src
            for src, on in (("offers", a.is_opportunity_offers), ("rcn", a.is_opportunity_rcn))
            if on
        ]
    flags = []
    if prop.first_seen_at and prop.first_seen_at >= now - timedelta(days=cfg.ui.new_badge_days):
        flags.append("new")  # DATA-06
    if a is not None and a.is_opportunity:
        flags.append("opportunity")
    if price_dropped(prop, now, cfg.ui.price_drop_days):
        flags.append("price_drop")
    if a is not None and a.low_data:
        flags.append("low_data")
    if a is not None and a.has_assumptions:
        flags.append("assumption")
    if not has_location(prop):
        flags.append("no_location")
    if prop.analysis_state is AnalysisState.PENDING:
        flags.append("pending")
    if prop.llm_queued_at is not None:
        flags.append("queued")  # w kolejce analizy LLM (LLM-06)
    if row.share_pct is not None:
        flags.append("share")  # DATA-10
    if row.auction:
        flags.append("auction")  # DATA-11
    if row.split_potential == "yes":
        flags.append("split")  # CALC-11
    row.flags = flags
    return row


def load_rows(
    session: Session,
    cfg: AppConfig,
    now: datetime | None = None,
    *,
    active: bool | None = None,
    statuses: list[PropertyStatus] | None = None,
    ids: list[int] | None = None,
) -> list[PropertyRow]:
    """Wiersze z bazy; proste warunki (aktywność, status) już w SQL."""
    now = now or utcnow()
    q = select(Property).options(
        selectinload(Property.listings).selectinload(Listing.price_history),
        selectinload(Property.overrides),
    )
    if active is not None:
        q = q.where(Property.active.is_(active))
    if statuses:
        q = q.where(Property.status.in_(statuses))
    if ids is not None:
        q = q.where(Property.id.in_(ids))
    else:
        q = q.where(Property.merged_into_id.is_(None))  # scalone — ukryte (WEB-06)
    props = list(session.scalars(q))
    analyses: dict[int, Analysis] = {}
    if props:
        aq = select(Analysis).where(Analysis.property_id.in_([p.id for p in props]))
        for a in session.scalars(aq.order_by(Analysis.computed_at)):
            analyses[a.property_id] = a  # najnowsza wygrywa
    rows = [build_row(p, analyses.get(p.id), cfg, now) for p in props]
    _mark_merge(session, rows)
    return rows


def _mark_merge(session: Session, rows: list[PropertyRow]) -> None:
    """Flaga „kandydat do scalenia” z kolorem grupy (WEB-01, DATA-07)."""
    from .merge import open_colors

    colors = open_colors(session)
    for r in rows:
        if r.id in colors:
            r.flags.append("merge")
            r.merge_color = colors[r.id]


# --- filtry i sortowanie ------------------------------------------------------------------


def profile_matches(profile: SearchProfile, r: PropertyRow) -> bool:
    """Czy wiersz spełnia bieżące kryteria profilu skanu (filtr „profil”, WEB-02)."""
    if not in_range(r.price, profile.price_min, profile.price_max):
        return False
    if not in_range(r.price_m2, profile.price_m2_min, profile.price_m2_max):
        return False
    if not in_range(r.area_m2, profile.area_min, profile.area_max):
        return False
    if not in_range(r.rooms, profile.rooms_min, profile.rooms_max):
        return False
    if profile.districts and r.district is not None:
        return fold(r.district) in {fold(d) for d in profile.districts}
    return True


def matches(c: Criteria, r: PropertyRow, profile: SearchProfile | None = None) -> bool:
    if profile is not None and not profile_matches(profile, r):
        return False
    if c.districts and (
        r.district is None or fold(r.district) not in {fold(d) for d in c.districts}
    ):
        return False
    if c.markets and (r.market or Market.SECONDARY.value) not in {m.value for m in c.markets}:
        return False
    if c.share == "whole" and r.share_pct is not None:
        return False
    if c.share == "partial" and r.share_pct is None:
        return False
    if c.auction is not None and r.auction != c.auction:
        return False
    if c.split:
        state = r.split_potential or ("unchecked" if not r.split_checked else None)
        if state not in c.split:
            return False  # ocenione bez wyniku (brak rzutu) pasują tylko bez filtra
    if c.heating and r.heating not in {h.value for h in c.heating}:
        return False
    checks = [
        (r.price, c.price_min, c.price_max),
        (r.price_m2, c.price_m2_min, c.price_m2_max),
        (r.area_m2, c.area_min, c.area_max),
        (r.rooms, c.rooms_min, c.rooms_max),
        (r.roi_pct, c.roi_min, c.roi_max),
        (r.roi_split, c.roi_split_min, c.roi_split_max),
        (r.discount_pct, c.discount_min, c.discount_max),
        (r.discount_rcn_pct, c.discount_rcn_min, c.discount_rcn_max),
    ]
    for v, lo, hi in checks:
        if lo is None and hi is None:
            continue
        if v is None or not in_range(v, lo, hi):
            return False  # jawny zakres → wartość nieznana nie przechodzi
    if c.statuses and r.status not in {s.value for s in c.statuses}:
        return False
    if any(f not in r.flags for f in c.flags):
        return False
    if c.opportunity_sources and not set(c.opportunity_sources) & set(r.opportunity_sources):
        return False
    seen = r.first_seen_at.date() if r.first_seen_at else None
    if c.first_seen_from and (seen is None or seen < c.first_seen_from):
        return False
    if c.first_seen_to and (seen is None or seen > c.first_seen_to):
        return False
    return c.active is None or r.active == c.active


def sort_rows(
    rows: list[PropertyRow], key: str, order: str, then: Iterable[tuple[str, str]] = ()
) -> list[PropertyRow]:
    """Sortowanie po kolumnie i dalszych poziomach `then` (WEB-02).

    Wartości puste na każdym poziomie na końcu (w obrębie równych wartości poziomu wyższego);
    powtórzony klucz pomijany; na końcu rozstrzyga ID rosnąco. Sortowania stabilne od poziomu
    najniższego do najwyższego.
    """
    levels = [(key, order)]
    for k, o in then:
        if k and all(k != lk for lk, _ in levels):
            levels.append((k, o))
    out = sorted(rows, key=lambda r: r.id)
    for k, o in reversed(levels):
        present = [r for r in out if getattr(r, k) is not None]
        missing = [r for r in out if getattr(r, k) is None]

        def val(r: PropertyRow, k: str = k) -> Any:
            v = getattr(r, k)
            return fold(v) if isinstance(v, str) else v

        present.sort(key=val, reverse=o == "desc")
        out = present + missing
    return out


class UnknownProfileName(ValueError):
    pass


def query(session: Session, cfg: AppConfig, c: Criteria, now: datetime | None = None) -> Page:
    """Strona listy wg kryteriów (WEB-01, WEB-02)."""
    profile = None
    if c.profile:
        profile = next((p for p in cfg.search_profiles if p.name == c.profile), None)
        if profile is None:
            raise UnknownProfileName(f"Nieznany profil: {c.profile}")
    rows = load_rows(session, cfg, now, active=c.active, statuses=c.statuses)
    rows = [r for r in rows if matches(c, r, profile)]
    rows = sort_rows(rows, c.sort, c.order, c.then_sort())
    size = c.page_size or cfg.ui.page_size
    start = (c.page - 1) * size
    return Page(rows=rows[start : start + size], total=len(rows), page=c.page, page_size=size)


def query_ids(
    session: Session, cfg: AppConfig, c: Criteria, now: datetime | None = None
) -> list[int]:
    """ID wszystkich nieruchomości spełniających kryteria (wszystkie strony) — WEB-11."""
    full = c.model_copy(update={"page": 1, "page_size": 10**9})
    return [r.id for r in query(session, cfg, full, now).rows]


def districts(session: Session) -> list[str]:
    """Dzielnice występujące w bazie (do formularza)."""
    q = select(Property.district).where(Property.district.is_not(None)).distinct()
    return sorted(set(session.scalars(q)), key=fold)
