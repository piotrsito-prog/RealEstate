"""Kandydaci do scalenia, scalanie i rozdzielanie nieruchomości (DATA-07, WEB-06, SCAN-06).

Wyszukiwanie: pary aktywnych, niescalonych nieruchomości z ceną i metrażem; para musi mieć wspólny
kontakt (telefon lub biuro/agent — `merge.require_contact`) i zgodne: metraż (±m²), cenę (±%),
pokoje i piętro (gdy znane po obu stronach), położenie (≤ `max_distance_m`, gdy obie mają
współrzędne; inaczej ta sama dzielnica). Scalenie ręczne (decyzja 0006) albo — dla pewnych
duplikatów — automatyczne (DATA-12, decyzja 0012): pełna zgodność ceny, dzielnicy, metrażu,
ceny/m², pokoi i piętra (gdy znane) oraz wspólny oferent/agent (portal lub LLM-07).

Scalenie przenosi ogłoszenia źródłowej do docelowej (`listing.origin_property_id` pamięta
pochodzenie), źródłowa dostaje `merged_into_id` i znika z listy; dane, nadpisania i najem
docelowej wygrywają. Rozdzielenie przywraca ogłoszenia; para dostaje stan „odrzucona”.

Ten sam klucz źródła oferty (`listing.source_ref`, DATA-14) u ogłoszeń dwóch nieruchomości to
też pewny duplikat (ponowny eksport z CRM pod nowym ID, kopia na innym portalu) — scalenie
automatyczne bez porównywania danych.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import Listing, MergeCandidate, MergeState, Property
from realestate.geo.distance import haversine_m
from realestate.portals.base import fold, normalize_phone

from .properties import current_price, effective_value

log = logging.getLogger(__name__)

# kolory grup (WEB-06) — czytelne w jasnym i ciemnym motywie
PALETTE = ("#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6",
           "#9a6324", "#469990", "#808000", "#000075", "#aaaa00")  # fmt: skip

PHONE_SOURCES = ("description", "portal", "manual")


class MergeError(ValueError):
    pass


@dataclass
class FindResult:
    open: int = 0  # otwartych kandydatów po wyszukaniu
    added: int = 0
    removed: int = 0  # otwarte, które przestały spełniać kryteria
    groups: int = 0
    errors: list[str] = field(default_factory=list)


# --- dane porównywane -------------------------------------------------------------------


@dataclass
class _Facts:
    id: int
    area: float
    price: float
    rooms: int | None
    floor: int | None
    lat: float | None
    lon: float | None
    district: str | None
    phones: set[str]
    contacts: set[str]  # biura i agenci (bez polskich znaków, małe litery)
    area_slack: float = 0.0  # metraż zaokrąglony (Adresowo bez szczegółów) — decyzja 0013
    geo_error: float = 0.0  # współrzędne przybliżone (tylko z portali z `geo_error_m`)


def _portal_attr(name: str, attr: str) -> float:
    from realestate.portals import get_portal

    return float(getattr(get_portal(name), attr, 0) or 0)


def area_slack(p: Property) -> float:
    """Połowa kroku zaokrąglenia metrażu, gdy metraż pochodzi z wyników portalu, który go
    zaokrągla (`area_precision_m2`), a strony ogłoszenia jeszcze nie pobrano (DATA-12)."""
    if p.overrides and any(o.field == "area_m2" for o in p.overrides):
        return 0.0
    if any(x.details_fetched_at is not None for x in p.listings):
        return 0.0
    return max((_portal_attr(x.portal, "area_precision_m2") / 2 for x in p.listings), default=0.0)


def geo_error(p: Property) -> float:
    """Błąd położenia, gdy wszystkie ogłoszenia są z portali z przybliżonymi współrzędnymi."""
    errs = [_portal_attr(x.portal, "geo_error_m") for x in p.listings]
    return min(errs) if errs and all(errs) else 0.0


def _facts(p: Property) -> _Facts | None:
    area, price = effective_value(p, "area_m2"), effective_value(p, "price")
    if area is None or price is None:
        return None
    lat, lon = effective_value(p, "lat"), effective_value(p, "lon")
    district = effective_value(p, "district")
    phones, contacts = set(), set()
    for lst in p.listings:
        if lst.phone:
            phones.add(normalize_phone(lst.phone) or lst.phone)
        for name in (lst.agency_name, lst.agent_name):
            if name and name.strip():
                contacts.add(" ".join(fold(name).split()))
    return _Facts(
        id=p.id, area=float(area), price=float(price),
        rooms=effective_value(p, "rooms"), floor=effective_value(p, "floor"),
        lat=None if lat is None else float(lat), lon=None if lon is None else float(lon),
        district=fold(district) if district else None, phones=phones, contacts=contacts,
        area_slack=area_slack(p), geo_error=geo_error(p),
    )  # fmt: skip


def compare(a: _Facts, b: _Facts, cfg: AppConfig) -> tuple[float, list[str]] | None:
    """(ocena, powody) gdy para spełnia kryteria DATA-07, inaczej None."""
    m = cfg.merge
    reasons: list[str] = []
    score = 0.0
    phone = a.phones & b.phones
    contact = a.contacts & b.contacts
    if phone:
        reasons.append(f"ten sam telefon {sorted(phone)[0]}")
        score += 2
    if contact:
        reasons.append(f"to samo biuro/agent: {sorted(contact)[0]}")
        score += 1
    if m.require_contact and not (phone or contact):
        return None
    da = abs(a.area - b.area)
    slack = max(a.area_slack, b.area_slack)
    if da > m.area_tolerance_m2 + slack + 1e-9:
        return None
    reasons.append(f"metraż {a.area:g} / {b.area:g} m²" + (" (zaokrąglony)" if slack else ""))
    dp = abs(a.price - b.price) / max(a.price, b.price) * 100
    if dp > m.price_tolerance_pct + 1e-9:
        return None
    reasons.append(f"cena różni się o {dp:.1f} %")
    for name, x, y in (("pokoje", a.rooms, b.rooms), ("piętro", a.floor, b.floor)):
        if x is not None and y is not None:
            if x != y:
                return None
            reasons.append(f"{name} {x}")
            score += 0.5
    if None not in (a.lat, a.lon, b.lat, b.lon):
        dist = haversine_m(a.lat, a.lon, b.lat, b.lon)  # type: ignore[arg-type]
        if dist > m.max_distance_m + max(a.geo_error, b.geo_error):
            return None
        reasons.append(f"odległość {dist:.0f} m")
        score += 1
    else:
        if not a.district or a.district != b.district:
            return None
        reasons.append("ta sama dzielnica (brak współrzędnych)")
    score += 2  # metraż i cena
    return score, reasons


# --- wyszukiwanie ---------------------------------------------------------------------------


def _candidates_query():
    return (
        select(Property)
        .where(Property.active.is_(True), Property.merged_into_id.is_(None))
        .options(selectinload(Property.listings), selectinload(Property.overrides))
    )


def find_candidates(session: Session, cfg: AppConfig, now: datetime | None = None) -> FindResult:
    """DATA-07: zapisz/odśwież otwartych kandydatów; odrzuconych i scalonych nie zmieniaj."""
    now = now or utcnow()
    res = FindResult()
    facts = sorted(
        (f for p in session.scalars(_candidates_query()) if (f := _facts(p)) is not None),
        key=lambda f: f.area,
    )
    tol = cfg.merge.area_tolerance_m2 + max((f.area_slack for f in facts), default=0.0)
    found: dict[tuple[int, int], tuple[float, list[str]]] = {}
    for i, a in enumerate(facts):  # okno po metrażu — bez porównywania wszystkich par
        for b in facts[i + 1 :]:
            if b.area - a.area > tol + 1e-9:
                break
            hit = compare(a, b, cfg)
            if hit is not None:
                found[(min(a.id, b.id), max(a.id, b.id))] = hit

    existing = {
        (c.property_a_id, c.property_b_id): c for c in session.scalars(select(MergeCandidate))
    }
    for key, (score, reasons) in found.items():
        c = existing.get(key)
        if c is None:
            c = MergeCandidate(property_a_id=key[0], property_b_id=key[1], score=score,
                               reasons=reasons, state=MergeState.OPEN, created_at=now)  # fmt: skip
            session.add(c)
            existing[key] = c
            res.added += 1
        elif c.state is MergeState.OPEN and (c.reasons != reasons or c.score != score):
            c.score, c.reasons, c.updated_at = score, reasons, now
    for key, c in list(existing.items()):
        if c.state is MergeState.OPEN and key not in found:
            session.delete(c)  # nie spełnia już kryteriów (zmiana ceny, scalenie, nieaktywna)
            del existing[key]
            res.removed += 1
    session.flush()
    res.groups = assign_colors([c for c in existing.values() if c.state is MergeState.OPEN])
    res.open = sum(1 for c in existing.values() if c.state is MergeState.OPEN)
    session.commit()
    log.info("kandydaci do scalenia: %s", res)
    return res


def assign_colors(cands: list[MergeCandidate]) -> int:
    """Grupy = spójne składowe par; kolor wg najmniejszego ID w grupie (stabilny)."""
    parent: dict[int, int] = {}

    def root(x: int) -> int:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for c in cands:
        ra, rb = root(c.property_a_id), root(c.property_b_id)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    groups = {root(x) for x in list(parent)}
    for c in cands:
        c.group_color = PALETTE[root(c.property_a_id) % len(PALETTE)]
    return len(groups)


def open_colors(session: Session) -> dict[int, str]:
    """{id nieruchomości: kolor grupy} dla otwartych kandydatów (flaga na liście, WEB-01)."""
    out: dict[int, str] = {}
    q = select(MergeCandidate).where(MergeCandidate.state == MergeState.OPEN)
    for c in session.scalars(q):
        color = c.group_color or PALETTE[0]
        out.setdefault(c.property_a_id, color)
        out.setdefault(c.property_b_id, color)
    return out


# --- scalanie automatyczne (DATA-12) ---------------------------------------------------------


@dataclass
class AutoMergeResult:
    merged: int = 0
    pairs: list[tuple[int, int]] = field(default_factory=list)  # (źródłowa, docelowa)
    errors: list[str] = field(default_factory=list)


@dataclass
class _Exact:
    id: int
    first_seen_at: datetime
    price: float
    area: float
    district: str
    rooms: int | None
    floor: int | None
    contacts: set[str]
    area_slack: float = 0.0
    primary: bool = False


def _norm(name: str | None) -> str | None:
    v = " ".join(fold(name).split()) if name and name.strip() else ""
    return v or None


def _exact(p: Property) -> _Exact | None:
    area, price = effective_value(p, "area_m2"), effective_value(p, "price")
    district = effective_value(p, "district")
    if not area or not price or not district:
        return None
    names = [p.advertiser_name, p.agent_name]
    for lst in p.listings:
        names += [lst.agency_name, lst.agent_name]
    contacts = {n for n in map(_norm, names) if n}
    if not contacts:
        return None
    return _Exact(
        id=p.id, first_seen_at=p.first_seen_at, price=float(price), area=float(area),
        district=fold(district).strip(), rooms=effective_value(p, "rooms"),
        floor=effective_value(p, "floor"), contacts=contacts, area_slack=area_slack(p),
        primary=str(effective_value(p, "market") or "") == "primary",
    )  # fmt: skip


def exact_match(a: _Exact, b: _Exact, cfg: AppConfig) -> list[str] | None:
    """DATA-12: powody, gdy para jest pewnym duplikatem; inaczej None."""
    if a.price != b.price or a.district != b.district:
        return None
    slack = max(a.area_slack, b.area_slack)  # metraż zaokrąglony — decyzja 0013
    if abs(a.area - b.area) > cfg.merge.auto_area_tolerance_m2 + slack + 1e-9:
        return None
    if slack and (a.primary or b.primary):
        return None  # rynek pierwotny: lokale o tej samej cenie i metrażu — tylko kandydat
    if not slack and round(a.price / a.area) != round(b.price / b.area):
        return None
    area = f"metraż {a.area:g} m²" if a.area == b.area else f"metraż {a.area:g} / {b.area:g} m²"
    reasons = [f"cena {a.price:,.0f} zł".replace(",", " "),
               area + (" (zaokrąglony)" if slack else ""),
               f"dzielnica {a.district}"]  # fmt: skip
    for name, x, y in (("pokoje", a.rooms, b.rooms), ("piętro", a.floor, b.floor)):
        if x is not None and y is not None:
            if x != y:
                return None
            reasons.append(f"{name} {x}")
    common = a.contacts & b.contacts
    if not common:
        return None
    return [*reasons, f"oferent/agent: {sorted(common)[0]}"]


def auto_merge(session: Session, cfg: AppConfig, now: datetime | None = None) -> AutoMergeResult:
    """DATA-12: scal automatycznie pewne duplikaty (młodsza → najstarsza w grupie).

    Pary odrzucone („to nie duplikat”, rozdzielone) nie są scalane ponownie."""
    now = now or utcnow()
    res = AutoMergeResult()
    if not (cfg.merge.enabled and cfg.merge.auto):
        return res
    facts = sorted(
        (f for p in session.scalars(_candidates_query()) if (f := _exact(p)) is not None),
        key=lambda f: (f.price, f.area),
    )
    blocked = {
        (c.property_a_id, c.property_b_id)
        for c in session.scalars(
            select(MergeCandidate).where(MergeCandidate.state != MergeState.OPEN)
        )
    }
    _merge_same_source(session, cfg, now, blocked, res)
    if res.merged:
        facts = sorted(
            (f for p in session.scalars(_candidates_query()) if (f := _exact(p)) is not None),
            key=lambda f: (f.price, f.area),
        )
    # pary z tą samą ceną (sortowanie po cenie — okno bez porównywania wszystkich par)
    hits: dict[tuple[int, int], list[str]] = {}
    for i, a in enumerate(facts):
        for b in facts[i + 1 :]:
            if b.price != a.price:
                break
            key = (min(a.id, b.id), max(a.id, b.id))
            if key in blocked:
                continue
            reasons = exact_match(a, b, cfg)
            if reasons is not None:
                hits[key] = reasons
    if not hits:
        if res.merged:
            _finish_auto(session)
        return res
    by_id = {f.id: f for f in facts}
    parent: dict[int, int] = {}

    def root(x: int) -> int:
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x

    for a_id, b_id in hits:
        ra, rb = root(a_id), root(b_id)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    groups: dict[int, list[_Exact]] = {}
    for x in list(parent):
        groups.setdefault(root(x), []).append(by_id[x])
    for members in groups.values():
        members.sort(key=lambda f: (f.first_seen_at, f.id))
        target = members[0]
        for m in members[1:]:
            key = (min(target.id, m.id), max(target.id, m.id))
            if key in blocked:
                continue  # odrzucona para z najstarszą — zostaje osobno
            reasons = hits.get(key) or exact_match(target, m, cfg)
            if reasons is None:
                # łańcuch: m pasuje do innego członka grupy — ten sam zestaw danych kluczowych
                reasons = next(
                    (hits[k] for k in hits if m.id in k and set(k) <= {f.id for f in members}),
                    None,
                )
            if reasons is None:
                continue
            try:
                _auto_merge_pair(session, cfg, target.id, m.id, reasons, now)
            except (MergeError, LookupError) as e:
                session.rollback()
                res.errors.append(f"{m.id} -> {target.id}: {e}")
                continue
            res.merged += 1
            res.pairs.append((m.id, target.id))
            log.info("scalono automatycznie %s do %s: %s", m.id, target.id, "; ".join(reasons))
    if res.merged:
        _finish_auto(session)
    log.info("scalanie automatyczne: %s", res)
    return res


def _finish_auto(session: Session) -> None:
    assign_colors(list(session.scalars(
        select(MergeCandidate).where(MergeCandidate.state == MergeState.OPEN)
    )))  # fmt: skip
    session.commit()


def _merge_same_source(session: Session, cfg: AppConfig, now: datetime,
                       blocked: set[tuple[int, int]], res: AutoMergeResult) -> None:  # fmt: skip
    """DATA-14: nieruchomości z ogłoszeniami o tym samym `source_ref` → najstarsza w grupie."""
    rows = session.execute(
        select(Listing.source_ref, Property.id, Property.first_seen_at)
        .join(Property, Listing.property_id == Property.id)
        .where(Listing.source_ref.is_not(None), Property.merged_into_id.is_(None))
    ).all()
    groups: dict[str, dict[int, datetime]] = {}
    for ref, pid, first in rows:
        groups.setdefault(ref, {})[pid] = first
    for ref, props in sorted(groups.items()):
        if len(props) < 2:
            continue
        ids = sorted(props, key=lambda i: (props[i], i))
        for src_id in ids[1:]:
            target = session.get(Property, ids[0])
            while target is not None and target.merged_into_id is not None:
                target = session.get(Property, target.merged_into_id)
            source = session.get(Property, src_id)
            if target is None or source is None or source.merged_into_id is not None:
                continue
            if target.id == source.id:
                continue
            if (min(target.id, source.id), max(target.id, source.id)) in blocked:
                continue  # rozdzielone ręcznie — zostają osobno
            reasons = [f"ten sam kod źródła oferty: {ref}"]
            try:
                _auto_merge_pair(session, cfg, target.id, source.id, reasons, now)
            except (MergeError, LookupError) as e:
                session.rollback()
                res.errors.append(f"{source.id} -> {target.id}: {e}")
                continue
            res.merged += 1
            res.pairs.append((source.id, target.id))
            log.info("scalono automatycznie %s do %s: %s", source.id, target.id, reasons[0])


def _auto_merge_pair(session: Session, cfg: AppConfig, target_id: int, source_id: int,
                     reasons: list[str], now: datetime) -> None:  # fmt: skip
    a, b = min(target_id, source_id), max(target_id, source_id)
    c = session.scalar(
        select(MergeCandidate).where(
            MergeCandidate.property_a_id == a, MergeCandidate.property_b_id == b
        )
    )
    if c is None:
        c = MergeCandidate(property_a_id=a, property_b_id=b, score=10, reasons=[],
                           state=MergeState.OPEN, created_at=now)  # fmt: skip
        session.add(c)
        session.flush()
    c.reasons = ["scalono automatycznie", *reasons]
    c.auto = True
    merge(session, cfg, c.id, target_id, now)


# --- szczegóły ------------------------------------------------------------------------------


def _address(p: Property) -> str | None:
    street = " ".join(
        str(y) for y in (effective_value(p, "street"), effective_value(p, "building_no")) if y
    )
    district = effective_value(p, "district")
    return ", ".join(x for x in (street, district) if x) or None


def _summary(p: Property) -> dict[str, Any]:
    lst = [x for x in p.listings if x.active] or list(p.listings)
    return {
        "id": p.id,
        "title": p.title,
        "address": _address(p),
        "area_m2": effective_value(p, "area_m2"),
        "price": current_price(p),
        "rooms": effective_value(p, "rooms"),
        "floor": effective_value(p, "floor"),
        "portals": sorted({x.portal for x in lst}),
        "agencies": sorted({x.agency_name for x in lst if x.agency_name}),
        "phones": sorted({x.phone for x in lst if x.phone}),
        "active": p.active,
        "merged_into_id": p.merged_into_id,
    }


def candidate_dict(c: MergeCandidate, this_id: int | None, session: Session) -> dict[str, Any]:
    other_id = c.property_b_id if this_id == c.property_a_id else c.property_a_id
    other = session.get(Property, other_id)
    return {
        "id": c.id,
        "property_a_id": c.property_a_id,
        "property_b_id": c.property_b_id,
        "other": _summary(other) if other is not None else None,
        "score": c.score,
        "reasons": list(c.reasons or []),
        "group_color": c.group_color,
        "state": c.state.value,
        "auto": bool(c.auto),
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def open_candidates(session: Session) -> list[dict[str, Any]]:
    """Otwarte pary z danymi obu nieruchomości (API)."""
    q = select(MergeCandidate).where(MergeCandidate.state == MergeState.OPEN)
    out = []
    for c in session.scalars(q.order_by(MergeCandidate.group_color, MergeCandidate.id)):
        d = candidate_dict(c, None, session)
        a, b = session.get(Property, c.property_a_id), session.get(Property, c.property_b_id)
        d.pop("other")
        d["a"], d["b"] = _summary(a), _summary(b)  # type: ignore[arg-type]
        out.append(d)
    return out


def property_info(session: Session, prop: Property) -> dict[str, Any]:
    """Sekcja „Kandydaci do scalenia” na szczegółach (WEB-06) i odpowiedź API."""
    q = select(MergeCandidate).where(
        or_(MergeCandidate.property_a_id == prop.id, MergeCandidate.property_b_id == prop.id)
    )
    cands = list(session.scalars(q.order_by(MergeCandidate.state, MergeCandidate.score.desc())))
    merged_from = list(
        session.scalars(
            select(Property).where(Property.merged_into_id == prop.id).order_by(Property.id)
        )
    )
    return {
        "property_id": prop.id,
        "merged_into_id": prop.merged_into_id,
        "merged_from": [_summary(p) for p in merged_from],
        "candidates": [candidate_dict(c, prop.id, session) for c in cands],
    }


# --- akcje -----------------------------------------------------------------------------------


def _get(session: Session, model, id_: int, what: str):
    obj = session.get(model, id_)
    if obj is None:
        raise LookupError(f"Brak {what} {id_}")
    return obj


def merge(
    session: Session,
    cfg: AppConfig,
    candidate_id: int,
    target_id: int,
    now: datetime | None = None,
) -> tuple[Property, Property]:
    """WEB-06 „scal”: (docelowa, źródłowa). Ogłoszenia źródłowej → docelowa; przeliczenie."""
    now = now or utcnow()
    c = _get(session, MergeCandidate, candidate_id, "kandydata")
    if target_id not in (c.property_a_id, c.property_b_id):
        raise MergeError("Nieruchomość docelowa nie należy do pary")
    if c.state is not MergeState.OPEN:
        raise MergeError(f"Para nie jest otwarta (stan: {c.state.value})")
    source_id = c.property_b_id if target_id == c.property_a_id else c.property_a_id
    target = _get(session, Property, target_id, "nieruchomości")
    source = _get(session, Property, source_id, "nieruchomości")
    if target.merged_into_id is not None or source.merged_into_id is not None:
        raise MergeError("Jedna z nieruchomości jest już scalona — najpierw rozdziel")
    for lst in list(source.listings):
        if lst.origin_property_id is None:
            lst.origin_property_id = source.id
        lst.property = target
    # wcześniej scalone do źródłowej — teraz wskazują docelową (ogłoszenia już przeniesione)
    for child in session.scalars(select(Property).where(Property.merged_into_id == source.id)):
        child.merged_into_id = target.id
    source.merged_into_id = target.id
    source.active = False
    target.active = any(x.active for x in target.listings)
    target.last_seen_at = max(target.last_seen_at, source.last_seen_at)
    c.state, c.updated_at = MergeState.MERGED, now
    _drop_open_candidates(session, source.id)
    session.commit()
    _recalc(session, cfg, [target.id, source.id], now)
    log.info("scalono nieruchomość %s do %s", source.id, target.id)
    return target, source


def split(
    session: Session, cfg: AppConfig, property_id: int, now: datetime | None = None
) -> tuple[Property, Property]:
    """WEB-06 „rozdziel”: przywróć ogłoszenia scalonej nieruchomości. (przywrócona, docelowa)."""
    now = now or utcnow()
    prop = _get(session, Property, property_id, "nieruchomości")
    if prop.merged_into_id is None:
        raise MergeError("Nieruchomość nie jest scalona")
    target = _get(session, Property, prop.merged_into_id, "nieruchomości")
    moved = session.scalars(select(Listing).where(Listing.origin_property_id == prop.id)).all()
    for lst in moved:
        lst.property = prop
        lst.origin_property_id = None
    prop.merged_into_id = None
    session.flush()
    session.refresh(prop)
    session.refresh(target)
    prop.active = any(x.active for x in prop.listings)
    target.active = any(x.active for x in target.listings)
    a, b = min(prop.id, target.id), max(prop.id, target.id)
    c = session.scalar(
        select(MergeCandidate).where(
            MergeCandidate.property_a_id == a, MergeCandidate.property_b_id == b
        )
    )
    if c is None:
        c = MergeCandidate(property_a_id=a, property_b_id=b, score=0, reasons=["rozdzielone"])
        session.add(c)
    c.state, c.updated_at = MergeState.DISMISSED, now  # rozdzielone = nie duplikat
    session.commit()
    _recalc(session, cfg, [prop.id, target.id], now)
    log.info("rozdzielono nieruchomość %s od %s", prop.id, target.id)
    return prop, target


def dismiss(session: Session, candidate_id: int, now: datetime | None = None) -> MergeCandidate:
    """WEB-06 „to nie duplikat” — para nie wraca przy kolejnych wyszukiwaniach."""
    c = _get(session, MergeCandidate, candidate_id, "kandydata")
    if c.state is MergeState.MERGED:
        raise MergeError("Para jest scalona — użyj „rozdziel”")
    c.state, c.updated_at = MergeState.DISMISSED, now or utcnow()
    session.flush()
    assign_colors(list(session.scalars(
        select(MergeCandidate).where(MergeCandidate.state == MergeState.OPEN)
    )))  # fmt: skip
    session.commit()
    return c


def reopen(session: Session, candidate_id: int, now: datetime | None = None) -> MergeCandidate:
    """Cofnięcie „to nie duplikat”."""
    c = _get(session, MergeCandidate, candidate_id, "kandydata")
    if c.state is not MergeState.DISMISSED:
        raise MergeError(f"Para nie jest odrzucona (stan: {c.state.value})")
    c.state, c.updated_at = MergeState.OPEN, now or utcnow()
    session.flush()
    assign_colors(list(session.scalars(
        select(MergeCandidate).where(MergeCandidate.state == MergeState.OPEN)
    )))  # fmt: skip
    session.commit()
    return c


def set_phone(session: Session, listing_id: int, phone: str | None) -> Listing:
    """SCAN-06: telefon wpisany ręcznie (pusty — usunięcie). Skan go nie nadpisuje."""
    lst = _get(session, Listing, listing_id, "ogłoszenia")
    text = (phone or "").strip()
    if not text:
        lst.phone, lst.phone_source = None, None
    else:
        norm = normalize_phone(text)
        if norm is None:
            raise MergeError(f"Niepoprawny numer telefonu: {text!r} (oczekiwano 9 cyfr)")
        lst.phone, lst.phone_source = norm, "manual"
    session.commit()
    return lst


def _drop_open_candidates(session: Session, property_id: int) -> None:
    q = select(MergeCandidate).where(
        MergeCandidate.state == MergeState.OPEN,
        or_(MergeCandidate.property_a_id == property_id,
            MergeCandidate.property_b_id == property_id),
    )  # fmt: skip
    for c in session.scalars(q):
        session.delete(c)


def _recalc(session: Session, cfg: AppConfig, ids: list[int], now: datetime) -> None:
    from .recalc import recalc

    recalc(session, cfg, ids, now, any_state=True)  # CALC-08
