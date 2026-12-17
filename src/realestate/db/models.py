"""Model danych (docs/spec/data-model.md). Czas zawsze UTC (naiwny)."""

from __future__ import annotations

import enum
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, utcnow


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    """Enum przechowywany jako tekst z ograniczeniem CHECK (przenośne SQLite/PostgreSQL)."""
    return Enum(
        cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda e: [m.value for m in e],
        length=20,
    )


class Market(enum.StrEnum):
    PRIMARY = "primary"
    SECONDARY = "secondary"


class Renovation(enum.StrEnum):
    FULL = "full"
    PARTIAL = "partial"
    READY = "ready"
    DEVELOPER = "developer"


class Heating(enum.StrEnum):
    URBAN = "urban"  # miejskie
    GAS = "gas"
    ELECTRIC = "electric"
    BOILER_ROOM = "boiler_room"  # kotłownia
    TILED_STOVE = "tiled_stove"  # piece kaflowe
    HEAT_PUMP = "heat_pump"
    OTHER = "other"


class PropertyStatus(enum.StrEnum):
    NEW = "new"
    WATCHED = "watched"
    CONTACT = "contact"
    REJECTED = "rejected"


class AnalysisState(enum.StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class GeoPrecision(enum.StrEnum):
    BUILDING = "building"
    STREET = "street"
    DISTRICT = "district"


class SplitPotential(enum.StrEnum):
    """Potencjał podziału z rzutu (CALC-11); kolumna tekstowa bez CHECK."""

    YES = "yes"
    NO = "no"
    UNCERTAIN = "uncertain"


class MergeState(enum.StrEnum):
    OPEN = "open"
    MERGED = "merged"
    DISMISSED = "dismissed"


class JobKind(enum.StrEnum):
    SCAN = "scan"
    ANALYZE = "analyze"
    RECALC = "recalc"
    RCN_SYNC = "rcn-sync"
    REPORT = "report"
    RUN = "run"
    BACKUP = "backup"


class JobTrigger(enum.StrEnum):
    CLI = "cli"
    CRON = "cron"
    WEB = "web"


class JobState(enum.StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Property(Base):
    """Fizyczne mieszkanie; ma jedno lub wiele ogłoszeń (DATA-01)."""

    __tablename__ = "property"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str | None] = mapped_column(String(500))
    street: Mapped[str | None] = mapped_column(String(200))
    building_no: Mapped[str | None] = mapped_column(String(20))
    district: Mapped[str | None] = mapped_column(String(100), index=True)
    city: Mapped[str | None] = mapped_column(String(100))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    geo_precision: Mapped[GeoPrecision | None] = mapped_column(_enum(GeoPrecision, "geo_precision"))
    area_m2: Mapped[float | None] = mapped_column(Float)
    rooms: Mapped[int | None] = mapped_column(Integer)
    floor: Mapped[int | None] = mapped_column(Integer)
    floors_total: Mapped[int | None] = mapped_column(Integer)
    build_year: Mapped[int | None] = mapped_column(Integer)
    market: Mapped[Market | None] = mapped_column(_enum(Market, "market"))
    renovation: Mapped[Renovation | None] = mapped_column(_enum(Renovation, "renovation"))
    furnished: Mapped[bool | None] = mapped_column(Boolean)
    heating: Mapped[Heating | None] = mapped_column(_enum(Heating, "heating"))
    # udział we współwłasności w % (DATA-10); NULL = 100 (całość)
    share_pct: Mapped[float | None] = mapped_column(Float)
    # licytacja (komornicza, syndyk, przetarg) — DATA-11; NULL = zwykła sprzedaż
    auction: Mapped[bool | None] = mapped_column(Boolean)
    # LLM-07: oferent (biuro/osoba) i agent z treści ogłoszenia — gdy portal ich nie podaje
    advertiser_name: Mapped[str | None] = mapped_column(String(200))
    agent_name: Mapped[str | None] = mapped_column(String(200))
    # LLM-08, CALC-11: potencjał podziału z rzutu (yes/no/uncertain; NULL = brak oceny)
    split_potential: Mapped[str | None] = mapped_column(String(20))
    split_reason: Mapped[str | None] = mapped_column(Text)
    split_checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    split_floorplan_url: Mapped[str | None] = mapped_column(String(1000))
    split_raw: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    broker: Mapped[bool | None] = mapped_column(Boolean)
    broker_fee_pct: Mapped[float | None] = mapped_column(Float)
    monthly_admin_fee: Mapped[float | None] = mapped_column(Float)
    key_money: Mapped[float | None] = mapped_column(Float)
    utilities_desc: Mapped[str | None] = mapped_column(Text)
    status: Mapped[PropertyStatus] = mapped_column(
        _enum(PropertyStatus, "property_status"), default=PropertyStatus.NEW
    )
    notes: Mapped[str | None] = mapped_column(Text)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    analysis_state: Mapped[AnalysisState] = mapped_column(
        _enum(AnalysisState, "analysis_state"), default=AnalysisState.PENDING, index=True
    )
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime)
    # NULL = lokalizacja jeszcze nieustalona przez geokodowanie (GEO-01, kolejka w analyze)
    geocoded_at: Mapped[datetime | None] = mapped_column(DateTime)
    # w kolejce do analizy LLM od (LLM-06); NULL = poza kolejką
    llm_queued_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    # scalona z inną nieruchomością (DATA-07, WEB-06); NULL = samodzielna
    merged_into_id: Mapped[int | None] = mapped_column(ForeignKey("property.id"), index=True)

    listings: Mapped[list[Listing]] = relationship(
        back_populates="property", foreign_keys="Listing.property_id"
    )
    overrides: Mapped[list[PropertyOverride]] = relationship(
        back_populates="property", cascade="all, delete-orphan"
    )
    rental_links: Mapped[list[PropertyRental]] = relationship(
        back_populates="property", cascade="all, delete-orphan"
    )
    # RENT-06: próba najmu wariantu „po podziale” (oferty ok. połowy metrażu)
    split_rental_links: Mapped[list[PropertyRentalSplit]] = relationship(
        back_populates="property", cascade="all, delete-orphan"
    )
    analyses: Mapped[list[Analysis]] = relationship(
        back_populates="property", cascade="all, delete-orphan"
    )
    comparables: Mapped[list[PropertyComparable]] = relationship(
        back_populates="property",
        cascade="all, delete-orphan",
        foreign_keys="PropertyComparable.property_id",
    )
    rcn_links: Mapped[list[PropertyRcn]] = relationship(
        back_populates="property", cascade="all, delete-orphan"
    )


class Listing(Base):
    """Ogłoszenie sprzedaży na portalu."""

    __tablename__ = "listing"
    __table_args__ = (UniqueConstraint("portal", "portal_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("property.id"), index=True)
    portal: Mapped[str] = mapped_column(String(30))
    portal_id: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(1000))
    title: Mapped[str | None] = mapped_column(String(500))
    price: Mapped[float | None] = mapped_column(Float)
    price_m2: Mapped[float | None] = mapped_column(Float)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    # data szacowana (Adresowo: z numeru ID albo „ponad tydzień temu”) — SCAN-02
    published_at_estimated: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    agency_name: Mapped[str | None] = mapped_column(String(200))
    agent_name: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(40))
    # skąd telefon (SCAN-06): description / portal / manual
    phone_source: Mapped[str | None] = mapped_column(String(20))
    is_business: Mapped[bool | None] = mapped_column(Boolean)
    raw_snapshot_ref: Mapped[str | None] = mapped_column(String(500))
    # klucz źródła oferty (DATA-14): `gratka:<id>`, `domy:<konto biura>:<numer CRM>` — ten sam
    # klucz u dwóch ogłoszeń = ta sama oferta (kopia lub ponowny eksport)
    source_ref: Mapped[str | None] = mapped_column(String(100), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    # NULL = szczegóły ogłoszenia jeszcze niepobrane (kolejka SCAN-05)
    details_fetched_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    # nieruchomość, do której ogłoszenie należało przed scaleniem (WEB-06 „rozdziel”); bez
    # klucza obcego — drugi FK do `property` uczyniłby niejednoznacznymi złączenia property–listing
    origin_property_id: Mapped[int | None] = mapped_column(Integer, index=True)

    property: Mapped[Property] = relationship(back_populates="listings", foreign_keys=[property_id])
    price_history: Mapped[list[PriceHistory]] = relationship(
        back_populates="listing", cascade="all, delete-orphan"
    )


class PriceHistory(Base):
    __tablename__ = "price_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listing.id"), index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    price: Mapped[float] = mapped_column(Float)

    listing: Mapped[Listing] = relationship(back_populates="price_history")


class PropertyOverride(Base):
    """Ręczne nadpisanie pola nieruchomości (DATA-02). Wartość jako JSON (zachowuje typ)."""

    __tablename__ = "property_override"
    __table_args__ = (UniqueConstraint("property_id", "field"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("property.id"))
    field: Mapped[str] = mapped_column(String(50))
    value: Mapped[Any] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    property: Mapped[Property] = relationship(back_populates="overrides")


class MergeCandidate(Base):
    __tablename__ = "merge_candidate"
    __table_args__ = (UniqueConstraint("property_a_id", "property_b_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    property_a_id: Mapped[int] = mapped_column(ForeignKey("property.id"))
    property_b_id: Mapped[int] = mapped_column(ForeignKey("property.id"))
    score: Mapped[float] = mapped_column(Float)
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    group_color: Mapped[str | None] = mapped_column(String(20))
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # DATA-12
    state: Mapped[MergeState] = mapped_column(
        _enum(MergeState, "merge_state"), default=MergeState.OPEN
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)


class Rental(Base):
    """Oferta najmu (zbierana zbiorczo, RENT-01)."""

    __tablename__ = "rental"
    __table_args__ = (UniqueConstraint("portal", "portal_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    portal: Mapped[str] = mapped_column(String(30))
    portal_id: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(1000))
    title: Mapped[str | None] = mapped_column(String(500))
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    rent: Mapped[float | None] = mapped_column(Float)
    admin_fee: Mapped[float | None] = mapped_column(Float)
    heating_fee: Mapped[float | None] = mapped_column(Float)
    area_m2: Mapped[float | None] = mapped_column(Float)
    rooms: Mapped[int | None] = mapped_column(Integer)
    street: Mapped[str | None] = mapped_column(String(200))
    building_no: Mapped[str | None] = mapped_column(String(20))
    district: Mapped[str | None] = mapped_column(String(100))
    city: Mapped[str | None] = mapped_column(String(100))
    is_business: Mapped[bool | None] = mapped_column(Boolean)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    geo_precision: Mapped[GeoPrecision | None] = mapped_column(
        _enum(GeoPrecision, "rental_geo_precision")
    )
    # NULL = jeszcze niegeokodowana (kolejka GEO-01)
    geocoded_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    # True = lokalizacja do ustalenia z mapy na stronie oferty (brak ulicy / ulica nieznaleziona)
    needs_map: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # promień przybliżenia pinezki na mapie portalu (m)
    map_radius_m: Mapped[float | None] = mapped_column(Float)
    ignored: Mapped[bool] = mapped_column(Boolean, default=False)

    property_links: Mapped[list[PropertyRental]] = relationship(back_populates="rental")
    split_links: Mapped[list[PropertyRentalSplit]] = relationship(back_populates="rental")


class PropertyRental(Base):
    """Powiązanie nieruchomość ↔ oferta najmu (wiele-do-wielu, RENT-03/05)."""

    __tablename__ = "property_rental"

    property_id: Mapped[int] = mapped_column(ForeignKey("property.id"), primary_key=True)
    rental_id: Mapped[int] = mapped_column(ForeignKey("rental.id"), primary_key=True)
    distance_m: Mapped[float | None] = mapped_column(Float)
    auto: Mapped[bool] = mapped_column(Boolean, default=True)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)

    property: Mapped[Property] = relationship(back_populates="rental_links")
    rental: Mapped[Rental] = relationship(back_populates="property_links")


class PropertyRentalSplit(Base):
    """Powiązanie z ofertą najmu w wariancie „po podziale” (RENT-06) — jak `PropertyRental`.

    Osobna tabela zamiast kolumny `variant` w kluczu `property_rental` (bez przebudowy tabeli
    i bez zmian w ścieżce „całe mieszkanie”)."""

    __tablename__ = "property_rental_split"

    property_id: Mapped[int] = mapped_column(ForeignKey("property.id"), primary_key=True)
    rental_id: Mapped[int] = mapped_column(ForeignKey("rental.id"), primary_key=True)
    distance_m: Mapped[float | None] = mapped_column(Float)
    auto: Mapped[bool] = mapped_column(Boolean, default=True)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)

    property: Mapped[Property] = relationship(back_populates="split_rental_links")
    rental: Mapped[Rental] = relationship(back_populates="split_links")


class PropertyComparable(Base):
    """Ręczna zmiana próby ofert sprzedaży do rabatu (CALC-09).

    Próba automatyczna (grupa dzielnica + rynek) nie jest zapisywana; tu tylko oferty dodane
    ręcznie (`manual`) i usunięte z próby (`excluded`).
    """

    __tablename__ = "property_comparable"

    property_id: Mapped[int] = mapped_column(ForeignKey("property.id"), primary_key=True)
    other_property_id: Mapped[int] = mapped_column(ForeignKey("property.id"), primary_key=True)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    property: Mapped[Property] = relationship(
        back_populates="comparables", foreign_keys=[property_id]
    )
    other: Mapped[Property] = relationship(foreign_keys=[other_property_id])


class Analysis(Base):
    """Wynik analizy opłacalności (CALC). Najnowszy wpis = bieżący."""

    __tablename__ = "analysis"

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("property.id"), index=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    price: Mapped[float | None] = mapped_column(Float)
    price_m2: Mapped[float | None] = mapped_column(Float)
    monthly_rent: Mapped[float | None] = mapped_column(Float)
    renovation_cost: Mapped[float | None] = mapped_column(Float)
    broker_cost: Mapped[float | None] = mapped_column(Float)
    pcc_cost: Mapped[float | None] = mapped_column(Float)
    notary_cost: Mapped[float | None] = mapped_column(Float)
    furnishing_cost: Mapped[float | None] = mapped_column(Float)
    total_investment: Mapped[float | None] = mapped_column(Float)
    annual_rent_gross: Mapped[float | None] = mapped_column(Float)
    annual_rent_net: Mapped[float | None] = mapped_column(Float)
    roi_pct: Mapped[float | None] = mapped_column(Float)
    loan_amount: Mapped[float | None] = mapped_column(Float)
    loan_monthly_payment: Mapped[float | None] = mapped_column(Float)
    annual_cash_flow: Mapped[float | None] = mapped_column(Float)
    cash_on_cash_pct: Mapped[float | None] = mapped_column(Float)
    loan_commission: Mapped[float | None] = mapped_column(Float)  # CALC-04: prowizja banku
    own_funds: Mapped[float | None] = mapped_column(Float)  # inwestycja − kredyt + prowizja
    rent_sample_size: Mapped[int | None] = mapped_column(Integer)
    low_data: Mapped[bool] = mapped_column(Boolean, default=False)
    discount_vs_offers_pct: Mapped[float | None] = mapped_column(Float)
    offers_sample_size: Mapped[int | None] = mapped_column(Integer)
    discount_vs_rcn_pct: Mapped[float | None] = mapped_column(Float)
    rcn_sample_size: Mapped[int | None] = mapped_column(Integer)
    # RCN-03: mediana ceny/m² transakcji próby i użyty promień
    rcn_median_m2: Mapped[float | None] = mapped_column(Float)
    rcn_radius_m: Mapped[int | None] = mapped_column(Integer)
    # CALC-07: dwa niezależne wskaźniki; is_opportunity = którykolwiek
    is_opportunity_offers: Mapped[bool] = mapped_column(Boolean, default=False)
    is_opportunity_rcn: Mapped[bool] = mapped_column(Boolean, default=False)
    is_opportunity: Mapped[bool] = mapped_column(Boolean, default=False)
    opportunity_source: Mapped[str | None] = mapped_column(String(20))  # offers / rcn / offers+rcn
    has_assumptions: Mapped[bool] = mapped_column(Boolean, default=False)
    # CALC-12: wariant „po podziale na dwa” (NULL — mieszkanie poniżej split.rent_min_area_m2)
    rent_split: Mapped[float | None] = mapped_column(Float)  # mediana próby podziału (1 lokal)
    split_sample_size: Mapped[int | None] = mapped_column(Integer)
    split_adaptation_cost: Mapped[float | None] = mapped_column(Float)
    split_total_investment: Mapped[float | None] = mapped_column(Float)
    split_annual_rent_net: Mapped[float | None] = mapped_column(Float)
    roi_split: Mapped[float | None] = mapped_column(Float)
    # CALC-13: kredyt po podziale (kredyt, rata i prowizja jak dla całego mieszkania)
    split_own_funds: Mapped[float | None] = mapped_column(Float)
    split_annual_cash_flow: Mapped[float | None] = mapped_column(Float)
    split_cash_on_cash_pct: Mapped[float | None] = mapped_column(Float)

    property: Mapped[Property] = relationship(back_populates="analyses")


class RcnTransaction(Base):
    """Transakcja lokalu mieszkalnego z Rejestru Cen Nieruchomości (RCN-01/02).

    `id` = `<nr przestrzeni nazw>:<TRAN_LOKALNY_ID_IIP>:<LOK_ID_LOKALU>` (knowledge/rcn.md).
    `price_gross` — cena transakcji, `unit_price_gross` — cena lokalu (gdy podana),
    `unit_price_m2` — cena/m² lokalu do porównania (RCN-03; NULL = nieustalona).
    """

    __tablename__ = "rcn_transaction"
    __table_args__ = (Index("ix_rcn_transaction_lat_lon", "lat", "lon"),)

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    teryt: Mapped[str] = mapped_column(String(10), index=True)
    deed_date: Mapped[date | None] = mapped_column(Date, index=True)
    price_gross: Mapped[float | None] = mapped_column(Float)
    unit_price_gross: Mapped[float | None] = mapped_column(Float)
    unit_price_m2: Mapped[float | None] = mapped_column(Float)
    area_m2: Mapped[float | None] = mapped_column(Float)
    rooms: Mapped[int | None] = mapped_column(Integer)
    floor: Mapped[int | None] = mapped_column(Integer)
    market: Mapped[Market | None] = mapped_column(_enum(Market, "rcn_market"))
    transaction_type: Mapped[str | None] = mapped_column(String(40))  # TRAN_RODZAJ_TRANS
    share: Mapped[float | None] = mapped_column(Float)
    address_raw: Mapped[str | None] = mapped_column(String(300))  # LOK_ADRES
    city: Mapped[str | None] = mapped_column(String(100))
    street: Mapped[str | None] = mapped_column(String(200))
    building_no: Mapped[str | None] = mapped_column(String(20))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    # building = punkt z RCN albo adres z numerem z Nominatim; street = tylko ulica
    geo_precision: Mapped[GeoPrecision | None] = mapped_column(
        _enum(GeoPrecision, "rcn_geo_precision")
    )
    # NULL = rekord bez punktu jeszcze niegeokodowany (kolejka geokodowania RCN-01)
    geocoded_at: Mapped[datetime | None] = mapped_column(DateTime)
    version_id: Mapped[str | None] = mapped_column(String(40))  # TRAN_WERSJA_ID
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    first_fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class LlmResult(Base):
    __tablename__ = "llm_result"

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("property.id"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    raw_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    valid: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)


class GeocodeCache(Base):
    __tablename__ = "geocode_cache"

    query: Mapped[str] = mapped_column(String(500), primary_key=True)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    precision: Mapped[GeoPrecision | None] = mapped_column(_enum(GeoPrecision, "cache_precision"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class JobRun(Base):
    __tablename__ = "job_run"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[JobKind] = mapped_column(_enum(JobKind, "job_kind"), index=True)
    trigger: Mapped[JobTrigger] = mapped_column(_enum(JobTrigger, "job_trigger"))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    state: Mapped[JobState] = mapped_column(_enum(JobState, "job_state"), default=JobState.RUNNING)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    log: Mapped[str] = mapped_column(Text, default="")
    errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    pid: Mapped[int | None] = mapped_column(Integer)  # proces wykonujący (blokady osierocone)
    args: Mapped[list[str]] = mapped_column(JSON, default=list)  # argumenty komendy
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # wynik (liczniki)
    # żądanie zatrzymania (JOB-03): czas i tryb `stop` / `rollback`
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancel_mode: Mapped[str | None] = mapped_column(String(10))


class ScanStat(Base):
    """Statystyka skanu jednej pary (profil, portal) — SCAN-11.

    Liczniki (bilans: fetched = filtered + known + reposted + cross_linked + cross_merged
    + copies_skipped + new): N pobrane, F odrzucone filtrem, D1 znane (ten sam portal_id),
    D2 ponowne wystawienie (scalone z ogłoszeniem tego samego portalu), S1 kopia dołączona do
    oryginału z innego portalu, S2 scalone z ogłoszeniem innego portalu, K kopie bez oryginału,
    W nowe; S? (`cross_possible`) — nowe z otwartym kandydatem do scalenia (w W).
    `scan_at` = znacznik czasu skanu (`price_history.observed_at` zmian cen z tego skanu).
    """

    __tablename__ = "scan_stat"
    __table_args__ = (Index("ix_scan_stat_portal_tx_scan_at", "portal", "transaction", "scan_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_run_id: Mapped[int | None] = mapped_column(ForeignKey("job_run.id"), index=True)
    scan_at: Mapped[datetime] = mapped_column(DateTime)
    profile: Mapped[str] = mapped_column(String(100))
    portal: Mapped[str] = mapped_column(String(30))
    transaction: Mapped[str] = mapped_column(String(10))
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    search_s: Mapped[float] = mapped_column(Float, default=0.0)
    details_s: Mapped[float] = mapped_column(Float, default=0.0)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    pages_reported: Mapped[int | None] = mapped_column(Integer)
    page_limit_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched: Mapped[int] = mapped_column(Integer, default=0)
    filtered: Mapped[int] = mapped_column(Integer, default=0)
    known: Mapped[int] = mapped_column(Integer, default=0)
    reposted: Mapped[int] = mapped_column(Integer, default=0)
    cross_linked: Mapped[int] = mapped_column(Integer, default=0)
    cross_merged: Mapped[int] = mapped_column(Integer, default=0)
    cross_possible: Mapped[int] = mapped_column(Integer, default=0)
    copies_skipped: Mapped[int] = mapped_column(Integer, default=0)
    new: Mapped[int] = mapped_column(Integer, default=0)
    price_changes: Mapped[int] = mapped_column(Integer, default=0)
    details_fetched: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    max_age_days: Mapped[int | None] = mapped_column(Integer)
    portal_max_age_days: Mapped[int | None] = mapped_column(Integer)  # okno wysłane do portalu
    max_pages: Mapped[int | None] = mapped_column(Integer)
    oldest_published_at: Mapped[datetime | None] = mapped_column(DateTime)
    newest_published_at: Mapped[datetime | None] = mapped_column(DateTime)
    oldest_new_published_at: Mapped[datetime | None] = mapped_column(DateTime)


class JobLock(Base):
    __tablename__ = "job_lock"

    kind: Mapped[JobKind] = mapped_column(_enum(JobKind, "lock_kind"), primary_key=True)
    holder_run_id: Mapped[int] = mapped_column(ForeignKey("job_run.id"))
    acquired_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ReportSent(Base):
    __tablename__ = "report_sent"

    id: Mapped[int] = mapped_column(primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    criteria_files: Mapped[list[str]] = mapped_column(JSON, default=list)
    recipients: Mapped[list[str]] = mapped_column(JSON, default=list)
    success: Mapped[bool] = mapped_column(Boolean, default=True)


class PropertyRcn(Base):
    """Próba transakcji RCN nieruchomości (RCN-03/04/05) — wzór `PropertyRental`.

    `auto` — w próbie automatycznej; `manual` — dodana ręcznie; `excluded` — wykluczona.
    Wykluczone i ręczne przetrwają przeliczenia.
    """

    __tablename__ = "property_rcn"

    property_id: Mapped[int] = mapped_column(ForeignKey("property.id"), primary_key=True)
    rcn_id: Mapped[str] = mapped_column(
        ForeignKey("rcn_transaction.id"), primary_key=True, index=True
    )
    distance_m: Mapped[float | None] = mapped_column(Float)
    auto: Mapped[bool] = mapped_column(Boolean, default=True)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)

    property: Mapped[Property] = relationship(back_populates="rcn_links")
    transaction: Mapped[RcnTransaction] = relationship()
