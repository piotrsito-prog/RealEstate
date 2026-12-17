"""Statystyki skanów per portal i wnioski (SCAN-11, WEB-20, WEB-21).

Źródło: wiersze `scan_stat` (jeden na parę profil–portal w każdym skanie, od E1.16) oraz
`job_run.summary["scan"]` dla przebiegów sprzed E1.16 (dane zbiorcze, bez wniosków).
Reguły wniosków to czyste funkcje na liście wierszy (`Row`) — testowalne bez bazy.
"""

from __future__ import annotations

import itertools
import math
import statistics
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.config import AppConfig, ScanStats
from realestate.db.base import utcnow
from realestate.db.models import (
    Analysis,
    JobKind,
    JobRun,
    JobState,
    Listing,
    PriceHistory,
    Property,
    ScanStat,
)
from realestate.services.properties import effective_value

WARNING = "warning"
INFO = "info"
EXCLUDED_STATES = {JobState.CANCELLED, JobState.RUNNING}


def _iso(v: datetime | None) -> str | None:
    return v.isoformat(timespec="seconds") if v else None


def _pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _days(td: timedelta) -> float:
    return td.total_seconds() / 86400


def _fmt_days(d: float) -> str:
    return f"{d:.1f}".replace(".", ",") + " dnia" if d < 2 else f"{round(d)} dni"


# --- wiersz ----------------------------------------------------------------------------


@dataclass
class Row:
    """Wiersz `scan_stat` z polami pochodnymi (D, S, udziały)."""

    id: int | None
    run_id: int | None
    scan_at: datetime
    profile: str
    portal: str
    transaction: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    search_s: float = 0.0
    details_s: float = 0.0
    pages: int = 0
    pages_reported: int | None = None
    page_limit_hit: bool = False
    fetched: int = 0
    filtered: int = 0
    known: int = 0
    reposted: int = 0
    cross_linked: int = 0
    cross_merged: int = 0
    cross_possible: int = 0
    copies_skipped: int = 0
    new: int = 0
    price_changes: int = 0
    details_fetched: int = 0
    errors: list[str] = field(default_factory=list)
    blocked: bool = False
    max_age_days: int | None = None
    portal_max_age_days: int | None = None
    max_pages: int | None = None
    oldest_published_at: datetime | None = None
    newest_published_at: datetime | None = None
    oldest_new_published_at: datetime | None = None

    @classmethod
    def of(cls, s: ScanStat) -> Row:
        names = {f for f in cls.__dataclass_fields__} - {"id", "run_id"}
        return cls(id=s.id, run_id=s.job_run_id, **{n: getattr(s, n) for n in names})

    @property
    def dup(self) -> int:  # D
        return self.known + self.reposted

    @property
    def cross(self) -> int:  # S
        return self.cross_linked + self.cross_merged

    @property
    def accepted(self) -> int:  # N - F
        return self.fetched - self.filtered

    @property
    def balanced(self) -> bool:
        return (
            self.fetched == self.filtered + self.dup + self.cross + self.copies_skipped + self.new
        )

    @property
    def total_s(self) -> float:
        return (self.search_s or 0) + (self.details_s or 0)

    @property
    def ok(self) -> bool:
        """Skan pary się udał: co najmniej jedna strona, bez blokady."""
        return self.pages > 0 and not self.blocked

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = _iso(v)
        n = self.fetched
        d.update(
            dup=self.dup, cross=self.cross, balanced=self.balanced,
            duration_s=round(self.total_s, 1),
            s_per_page=round(self.search_s / self.pages, 1) if self.pages else None,
            share={
                "filtered": _pct(self.filtered, n), "dup": _pct(self.dup, n),
                "cross": _pct(self.cross, n), "copies_skipped": _pct(self.copies_skipped, n),
                "new": _pct(self.new, n),
            },
        )  # fmt: skip
        return d


# --- przebiegi --------------------------------------------------------------------------


def _rolled_back(run: JobRun | None) -> bool:
    return run is not None and "rollback" in (run.summary or {})


def _run_dict(run: JobRun | None, scan_at: datetime | None) -> dict[str, Any]:
    if run is None:
        return {"id": None, "kind": "scan", "trigger": None, "state": None,
                "rolled_back": False, "started_at": _iso(scan_at), "finished_at": None,
                "duration_s": None}  # fmt: skip
    dur = (run.finished_at - run.started_at).total_seconds() if run.finished_at else None
    return {
        "id": run.id, "kind": run.kind.value, "trigger": run.trigger.value,
        "state": run.state.value, "rolled_back": _rolled_back(run),
        "started_at": _iso(run.started_at), "finished_at": _iso(run.finished_at),
        "duration_s": round(dur) if dur is not None else None,
    }  # fmt: skip


LEGACY_FIELDS = ("pages", "new", "updated", "filtered_out", "price_changes", "copies_linked",
                 "copies_skipped", "auto_merged", "details_fetched", "rentals_new",
                 "rentals_updated", "rentals_price_changes", "rentals_copies_skipped")  # fmt: skip


def _legacy(run: JobRun) -> dict[str, Any] | None:
    """Przebieg sprzed E1.16: jeden wiersz „wszystkie portale (dane zbiorcze)”."""
    s = (run.summary or {}).get("scan")
    if not isinstance(s, dict):
        return None
    return {k: s.get(k) for k in LEGACY_FIELDS}


def runs(
    session: Session,
    *,
    portal: str | None = None,
    transaction: str | None = None,
    days: int | None = 30,
    now: datetime | None = None,
    insights: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Przebiegi skanu (najnowsze pierwsze) z wierszami per profil i portal (WEB-20)."""
    now = now or utcnow()
    since = now - timedelta(days=days) if days else None
    q = select(ScanStat).order_by(ScanStat.scan_at.desc(), ScanStat.id)
    if since is not None:
        q = q.where(ScanStat.scan_at >= since)
    if portal:
        q = q.where(ScanStat.portal == portal)
    if transaction:
        q = q.where(ScanStat.transaction == transaction)
    marks: dict[int, list[dict[str, str]]] = defaultdict(list)
    for ins in insights or []:
        for sid in ins.get("stat_ids", []):
            marks[sid].append({"code": ins["code"], "level": ins["level"], "title": ins["title"]})
    groups: dict[tuple, dict[str, Any]] = {}
    for s in session.scalars(q):
        key = ("run", s.job_run_id) if s.job_run_id is not None else ("at", s.scan_at)
        g = groups.get(key)
        if g is None:
            run = session.get(JobRun, s.job_run_id) if s.job_run_id is not None else None
            g = groups[key] = {**_run_dict(run, s.scan_at), "scan_at": _iso(s.scan_at),
                               "legacy": None, "rows": []}  # fmt: skip
        row = Row.of(s).to_dict()
        row["marks"] = marks.get(s.id, [])
        g["rows"].append(row)
    out = list(groups.values())
    if not portal and not transaction:
        with_stats = {s for (k, s) in groups if k == "run"}
        q = select(JobRun).where(JobRun.kind.in_([JobKind.SCAN, JobKind.RUN]))
        if since is not None:
            q = q.where(JobRun.started_at >= since)
        for run in session.scalars(q):
            if run.id in with_stats:
                continue
            legacy = _legacy(run)
            if legacy is not None:
                out.append({**_run_dict(run, None), "scan_at": None, "legacy": legacy,
                            "rows": []})  # fmt: skip
    for g in out:
        rows = g["rows"]
        g["totals"] = {k: sum(r[k] for r in rows) for k in
                       ("fetched", "filtered", "dup", "cross", "copies_skipped", "new",
                        "price_changes", "pages")}  # fmt: skip
        g["balanced"] = all(r["balanced"] for r in rows)
    out.sort(key=lambda g: g["scan_at"] or g["started_at"] or "", reverse=True)
    return out


# --- wnioski (reguły) -------------------------------------------------------------------


def _insight(level: str, code: str, rows: list[Row], title: str, detail: str = "",
             proposal: str = "", **evidence: Any) -> dict[str, Any]:  # fmt: skip
    last = rows[-1]
    return {
        "level": level, "code": code, "profile": last.profile, "portal": last.portal,
        "transaction": last.transaction, "title": title, "detail": detail,
        "proposal": proposal, "evidence": evidence, "stat_ids": [last.id] if last.id else [],
    }  # fmt: skip


def _gaps(rows: list[Row]) -> list[float]:
    ok = [r for r in rows if r.ok]
    return [_days(b.scan_at - a.scan_at) for a, b in itertools.pairwise(ok)]


SentWindow = Callable[[str, int], "int | bool | None"]


def local_filters_only(portal: str) -> bool:
    """Wtyczka nie wysyła filtrów w adresie (Adresowo) — cecha `local_filters_only`."""
    from realestate.portals import get_portal

    return bool(getattr(get_portal(portal), "local_filters_only", False))


def sent_window(portal: str, days: int) -> int | bool | None:
    """Okno, które portal dostałby dla `max_age_days = days` — opcjonalny hook wtyczki
    `sent_max_age_days(profile)` (Otodom: zaokrąglenie w górę do 1/3/7/14/30).

    False — wtyczka nie ma hooka (portal nie dostaje okna, tnie tylko filtr lokalny);
    None — hook jest, ale portal nie ma okna ≥ `days`."""
    from realestate.portals import get_portal

    fn = getattr(get_portal(portal), "sent_max_age_days", None)
    if fn is None:
        return False
    return fn(SimpleNamespace(max_age_days=days))


def rule_gap(rows: list[Row], prev: Row | None, cfg: ScanStats) -> list[dict[str, Any]]:
    """1. Okno za krótkie: przerwa od poprzedniego udanego skanu > okno."""
    last = rows[-1]
    out: list[dict[str, Any]] = []
    if last.max_age_days is None or not last.ok:
        return out
    window = last.max_age_days
    if prev is not None:
        gap = _days(last.scan_at - prev.scan_at)
        if gap > window:
            need = math.ceil(gap) + 1
            out.append(_insight(
                WARNING, "window_gap", rows,
                f"Okno za krótkie: przerwa {_fmt_days(gap)} > okno {window} d.",
                "Oferty opublikowane i zdjęte między skanami mogły przepaść.",
                f"max_age_days: {need} (przerwa + 1 dzień) albo częstsze skany.",
                gap_days=round(gap, 2), max_age_days=window,
            ))  # fmt: skip
    edge = last.scan_at - timedelta(days=window)
    margin = timedelta(days=window * 0.1)
    if last.new and last.oldest_new_published_at and last.oldest_new_published_at <= edge + margin:
        out.append(_insight(
            INFO, "window_edge", rows,
            "Nowe ogłoszenia wchodzą na brzegu okna.",
            f"Najstarsze nowe opublikowane {_iso(last.oldest_new_published_at)}, "
            f"krawędź okna {_iso(edge)}.",
            "Rozważ okno o 1 dzień dłuższe.",
            oldest_new=_iso(last.oldest_new_published_at),
        ))  # fmt: skip
    return out


def rule_window_long(
    rows: list[Row], cfg: ScanStats, window_of: SentWindow = sent_window
) -> list[dict[str, Any]]:
    """2. Okno za długie: D/(N-F) wysokie we wszystkich skanach i przerwa < okno/2."""
    ok = [r for r in rows if r.ok and r.accepted > 0]
    if not ok:
        return []
    shares = [100 * r.dup / r.accepted for r in ok]
    if min(shares) < cfg.known_share_high_pct:
        return []
    last = ok[-1]
    pages = statistics.mean(r.pages for r in ok)
    share = statistics.mean(shares) / 100
    spp = statistics.mean(r.search_s / r.pages for r in ok)
    waste = max(0, round(pages * share - 1))  # co najmniej jedna strona jest potrzebna
    saving = round(waste * spp)
    ev = {"known_share_pct": round(100 * share, 1), "pages_avg": round(pages, 1),
          "wasted_pages": waste, "saving_s": saving}  # fmt: skip
    if last.max_age_days is None:
        if waste <= 0:
            return []
        return [_insight(
            INFO, "known_pages", rows,
            f"Ok. {waste} z {pages:.0f} stron to tylko znane ogłoszenia.",
            "Profil bez okna wieku: każda strona wyników jest pobierana co skan.",
            f"Rozważ max_age_days albo mniejsze max_pages (oszczędność ok. {saving} s na skan).",
            **ev,
        )]  # fmt: skip
    gaps = _gaps(ok)
    if not gaps:
        return []
    typical = statistics.median(gaps)
    if typical >= last.max_age_days / 2:
        return []
    proposal_days = max(1, math.ceil(2 * typical))
    prop = f"max_age_days: {proposal_days}"
    sent = window_of(last.portal, proposal_days)
    if sent is False:
        prop += (
            " (portal nie dostaje okna — strony i tak pobierane do max_pages; tnie filtr lokalny)"
        )
    elif sent is None:
        prop += " (portal nie ma takiego okna — wyśle szersze albo żadne)"
    elif sent != proposal_days:
        prop += f" ({last.portal} zaokrągli do {sent})"
    return [_insight(
        INFO, "window_long", rows,
        "Okno za długie: większość stron to znane ogłoszenia.",
        f"Znane {round(100 * share)}% przyjętych, typowa przerwa {_fmt_days(typical)}, "
        f"okno {last.max_age_days} d.",
        f"{prop}; oszczędność ok. {saving} s na skan ({waste} stron).",
        typical_gap_days=round(typical, 2), **ev,
    )]  # fmt: skip


def rule_page_limit(rows: list[Row], cfg: ScanStats) -> list[dict[str, Any]]:
    """3. Wynik obcięty: pobrano `max_pages`, a portal zgłasza więcej."""
    last = rows[-1]
    if not last.page_limit_hit:
        return []
    return [_insight(
        WARNING, "page_limit", rows,
        f"Wynik obcięty: pobrano {last.pages} stron (limit {last.max_pages}), "
        f"portal zgłasza {last.pages_reported}.",
        "Nowe oferty z dalszych stron mogły nie wejść.",
        "Zwiększ max_pages albo zawęź filtr lub okno.",
        pages=last.pages, pages_reported=last.pages_reported, max_pages=last.max_pages,
    )]  # fmt: skip


def rule_no_new(rows: list[Row], cfg: ScanStats, exclusive: int | None) -> list[dict[str, Any]]:
    """4. Portal nic nie wnosi: W = 0 przez `no_new_runs` skanów albo S/(S+W) wysokie."""
    if rows[-1].transaction != "sale":
        return []
    ok = [r for r in rows if r.ok]
    tail = ok[-cfg.no_new_runs :]
    no_new = len(tail) >= cfg.no_new_runs and all(r.new == 0 for r in tail)
    s, w = sum(r.cross for r in ok), sum(r.new for r in ok)
    cross = _pct(s, s + w)
    dup_other = cross is not None and cross >= cfg.cross_share_high_pct
    if not (no_new or dup_other):
        return []
    if no_new:
        why = f"Brak nowych w {len(tail)} ostatnich skanach."
    else:
        why = f"{cross:g}% ogłoszeń z nowymi nieruchomościami jest już z innego portalu."
    strong = exclusive == 0
    excl = ""
    if strong:
        excl = "Żadna okazja nie jest tylko w tym portalu."
    elif exclusive is not None:
        excl = f"Okazje tylko w tym portalu: {exclusive}."
    return [_insight(
        WARNING if strong else INFO, "no_new", rows,
        "Portal nic nie wnosi" + (" — powiela inne." if dup_other else "."),
        f"{why} {excl}".strip(),
        "Usuń portal z profilu albo skanuj go rzadziej.",
        cross_share_pct=cross, exclusive_opportunities=exclusive, no_new_runs=len(tail),
    )]  # fmt: skip


def rule_filtered(rows: list[Row], cfg: ScanStats) -> list[dict[str, Any]]:
    """5. Filtr na portalu nieskuteczny: F/N wysokie; Otodom — okno wysłane szersze."""
    out: list[dict[str, Any]] = []
    n, f = sum(r.fetched for r in rows), sum(r.filtered for r in rows)
    share = _pct(f, n)
    if share is not None and share >= cfg.filtered_share_high_pct:
        if local_filters_only(rows[-1].portal):
            out.append(_insight(
                INFO, "filtered", rows,
                f"Filtr lokalny odrzuca {share:g}% pobranych - portal nie przyjmuje filtrów "
                "w adresie.",
                "Wtyczka czyta pełne listy (dzielnice) i filtruje lokalnie; wysoki udział F "
                "jest tu oczekiwany.",
                "Bez zmian; koszt to liczba stron list (pages).",
                filtered_share_pct=share, local_filters_only=True,
            ))  # fmt: skip
        else:
            out.append(_insight(
                INFO, "filtered", rows,
                f"Filtr portalu nieskuteczny: {share:g}% pobranych odrzuca filtr lokalny.",
                "Portal zwraca głównie oferty spoza profilu (np. OLX nie filtruje po wieku "
                "ani dzielnicy).",
                "Przenieś filtry do adresu wyszukiwania (refaktoryzacja wtyczek, E3.4) albo "
                "zmniejsz max_pages.",
                filtered_share_pct=share,
            ))  # fmt: skip
    last = rows[-1]
    if (last.portal_max_age_days is not None and last.max_age_days is not None
            and last.portal_max_age_days > last.max_age_days):  # fmt: skip
        out.append(_insight(
            INFO, "portal_window", rows,
            f"Okno wysłane do portalu ({last.portal_max_age_days} d) jest szersze niż "
            f"profilowe ({last.max_age_days} d).",
            "Nadmiar odrzuca filtr lokalny (F).",
            f"max_age_days: {last.portal_max_age_days} nie kosztuje dodatkowych stron.",
            portal_max_age_days=last.portal_max_age_days, max_age_days=last.max_age_days,
        ))  # fmt: skip
    return out


def rule_no_price_changes(
    rows: list[Row], cfg: ScanStats, last_change: datetime | None
) -> list[dict[str, Any]]:
    """6. Ceny nie są odczytywane: P = 0 przez `no_price_change_runs` skanów przy dużym D1."""
    ok = [r for r in rows if r.ok]
    tail = ok[-cfg.no_price_change_runs :]
    if len(tail) < cfg.no_price_change_runs or any(r.price_changes for r in tail):
        return []
    known = sum(r.known for r in tail)
    if known < cfg.min_known_for_price_check:
        return []
    when = _iso(last_change) or "nigdy"
    return [_insight(
        WARNING, "no_price_changes", rows,
        f"Brak zmian cen w {len(tail)} skanach przy {known} znanych ogłoszeniach.",
        f"Możliwa regresja parsera ceny (ostatnia zmiana: {when}).",
        "Sprawdź parser ceny na świeżej stronie wyników.",
        known=known, last_change=_iso(last_change),
    )]  # fmt: skip


def rule_errors(rows: list[Row], cfg: ScanStats) -> list[dict[str, Any]]:
    """8. Blokada w ostatnim skanie albo błędy w co najmniej 2 ostatnich."""
    last = rows[-1]
    recent = rows[-cfg.lookback_runs :]
    with_errors = [r for r in recent if r.errors]
    if not last.blocked and len(with_errors) < 2:
        return []
    msg = next((r.errors[-1] for r in reversed(rows) if r.errors), "")
    title = "Portal zablokowany w ostatnim skanie." if last.blocked else (
        f"Błędy w {len(with_errors)} z {len(recent)} ostatnich skanów.")  # fmt: skip
    return [_insight(
        WARNING, "errors", rows, title, f"Ostatni błąd: {msg}" if msg else "",
        "Sprawdź log przebiegu; przy blokadzie — logowanie w przeglądarce (browser-login).",
        blocked=last.blocked, runs_with_errors=len(with_errors),
    )]  # fmt: skip


def rule_balance(rows: list[Row], cfg: ScanStats) -> list[dict[str, Any]]:
    """9. Bilans N = F+D+S+K+W się nie zgadza (błąd liczenia)."""
    bad = [r for r in rows if not r.balanced]
    if not bad:
        return []
    ins = _insight(
        WARNING,
        "balance",
        rows,
        f"Bilans liczników się nie zgadza w {len(bad)} skanach.",
        "N różne od F+D+S+K+W — błąd liczenia statystyki (zgłoś).",
        bad_ids=[r.id for r in bad],
    )
    ins["stat_ids"] = [r.id for r in bad if r.id]
    return [ins]


def rule_time_cost(series: dict[tuple[str, str], list[Row]]) -> list[dict[str, Any]]:
    """7. Udział portalu w czasie skanu vs udział w nowych (per rodzaj transakcji)."""
    out: list[dict[str, Any]] = []
    by_tx: dict[str, dict[str, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for (_profile, portal), rows in series.items():
        by_tx[rows[-1].transaction][portal] += rows
    for tx, portals in by_tx.items():
        if len(portals) < 2:
            continue
        time_all = sum(r.total_s for rows in portals.values() for r in rows)
        new_all = sum(r.new for rows in portals.values() for r in rows)
        for portal, rows in sorted(portals.items()):
            t = sum(r.total_s for r in rows)
            w = sum(r.new for r in rows)
            pages = sum(r.pages for r in rows)
            spp = sum(r.search_s for r in rows) / pages if pages else None
            spn = t / w if w else None
            share_t, share_w = _pct(t, time_all), _pct(w, new_all)
            detail = (f"{spp:.1f} s/stronę" if spp is not None else "") + (
                f", {spn:.0f} s/nowe ogłoszenie" if spn is not None else ", brak nowych"
            )
            rows_sorted = sorted(rows, key=lambda r: r.scan_at)
            ins = _insight(
                INFO, "time_cost", rows_sorted,
                f"{portal} ({'sprzedaż' if tx == 'sale' else 'najem'}): "
                f"{share_t or 0:g}% czasu, {share_w or 0:g}% nowych.",
                detail.replace(".", ","),
                time_share_pct=share_t, new_share_pct=share_w,
            )  # fmt: skip
            ins["profile"] = None
            out.append(ins)
    return out


def exclusive_opportunities(session: Session, portal: str) -> int:
    """Nieruchomości z okazją (bieżąca analiza), których wszystkie ogłoszenia są z `portal`."""
    latest: dict[int, Analysis] = {}
    for a in session.scalars(select(Analysis).order_by(Analysis.computed_at, Analysis.id)):
        latest[a.property_id] = a
    ids = [pid for pid, a in latest.items() if a.is_opportunity]
    if not ids:
        return 0
    portals: dict[int, set[str]] = defaultdict(set)
    q = select(Listing.property_id, Listing.portal).where(Listing.property_id.in_(ids))
    for pid, p in session.execute(q):
        portals[pid].add(p)
    return sum(1 for s in portals.values() if s == {portal})


def _series(session: Session, cfg: ScanStats) -> dict[tuple[str, str], list[Row]]:
    """Ostatnie `lookback_runs` wierszy każdej pary (profil, portal), od najstarszych.

    Pomija przebiegi trwające, anulowane i wycofane (JOB-03)."""
    rows: dict[tuple[str, str], list[Row]] = defaultdict(list)
    runs_cache: dict[int, JobRun | None] = {}
    q = select(ScanStat).order_by(ScanStat.scan_at.desc(), ScanStat.id.desc())
    for s in session.scalars(q):
        key = (s.profile, s.portal)
        if len(rows[key]) >= max(cfg.lookback_runs, cfg.no_new_runs, cfg.no_price_change_runs):
            continue
        if s.job_run_id is not None:
            if s.job_run_id not in runs_cache:
                runs_cache[s.job_run_id] = session.get(JobRun, s.job_run_id)
            run = runs_cache[s.job_run_id]
            if run is not None and (run.state in EXCLUDED_STATES or _rolled_back(run)):
                continue
        rows[key].append(Row.of(s))
    return {k: list(reversed(v)) for k, v in rows.items() if v}


def _last_price_change(session: Session, portal: str, transaction: str) -> datetime | None:
    q = select(ScanStat.scan_at).where(
        ScanStat.portal == portal, ScanStat.transaction == transaction,
        ScanStat.price_changes > 0,
    ).order_by(ScanStat.scan_at.desc()).limit(1)  # fmt: skip
    return session.scalar(q)


def evaluate(
    series: dict[tuple[str, str], list[Row]],
    cfg: ScanStats,
    exclusive: dict[str, int] | None = None,
    last_change: dict[tuple[str, str], datetime | None] | None = None,
) -> list[dict[str, Any]]:
    """Wszystkie reguły na seriach wierszy (bez bazy)."""
    out: list[dict[str, Any]] = []
    for (_profile, portal), all_rows in sorted(series.items()):
        rows = all_rows[-cfg.lookback_runs :]
        ok = [r for r in all_rows[:-1] if r.ok]
        prev = ok[-1] if ok else None
        tx = rows[-1].transaction
        out += rule_gap(rows, prev, cfg)
        out += rule_window_long(rows, cfg)
        out += rule_page_limit(rows, cfg)
        out += rule_no_new(all_rows, cfg, (exclusive or {}).get(portal))
        out += rule_filtered(rows, cfg)
        out += rule_no_price_changes(all_rows, cfg, (last_change or {}).get((portal, tx)))
        out += rule_errors(rows, cfg)
        out += rule_balance(rows, cfg)
    lookback = {k: v[-cfg.lookback_runs :] for k, v in series.items()}
    out += rule_time_cost(lookback)
    out.sort(key=lambda i: (i["level"] != WARNING, i["portal"], i["profile"] or ""))
    return out


def insights(session: Session, cfg: AppConfig) -> list[dict[str, Any]]:
    """Wnioski z ostatnich skanów (WEB-20)."""
    series = _series(session, cfg.scan_stats)
    sale_portals = {k[1] for k, v in series.items() if v[-1].transaction == "sale"}
    exclusive = {p: exclusive_opportunities(session, p) for p in sale_portals}
    last_change = {
        (r[-1].portal, r[-1].transaction): _last_price_change(
            session, r[-1].portal, r[-1].transaction
        )
        for r in series.values()
    }
    return evaluate(series, cfg.scan_stats, exclusive, last_change)


def overview(
    session: Session,
    cfg: AppConfig,
    *,
    portal: str | None = None,
    transaction: str | None = None,
    days: int | None = 30,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Strona i API `/stats/scans`: przebiegi z wierszami i wnioski (filtrowane jak wiersze)."""
    ins = [
        i
        for i in insights(session, cfg)
        if (not portal or i["portal"] == portal)
        and (not transaction or i["transaction"] == transaction)
    ]
    portals = sorted(set(session.scalars(select(ScanStat.portal).distinct())))
    return {
        "filters": {"portal": portal, "transaction": transaction, "days": days},
        "portals": portals,
        "insights": ins,
        "runs": runs(
            session, portal=portal, transaction=transaction, days=days, now=now, insights=ins
        ),
        "thresholds": cfg.scan_stats.model_dump(),
    }


# --- zmiany cen (WEB-21) ----------------------------------------------------------------


class NotFoundStat(LookupError):
    pass


def price_changes(session: Session, stat_id: int) -> dict[str, Any]:
    """Zmiany cen z jednego skanu w portalu wiersza: `price_history.observed_at == scan_at`
    (bez pierwszej ceny nowych ogłoszeń), cena poprzednia z historii."""
    st = session.get(ScanStat, stat_id)
    if st is None:
        raise NotFoundStat(f"Brak statystyki skanu {stat_id}")
    out: dict[str, Any] = {"stat": Row.of(st).to_dict(), "supported": st.transaction == "sale",
                           "changes": []}  # fmt: skip
    if st.transaction != "sale":
        return out  # najem nie ma historii czynszów — tylko liczba P
    q = (
        select(PriceHistory, Listing)
        .join(Listing, Listing.id == PriceHistory.listing_id)
        .where(PriceHistory.observed_at == st.scan_at, Listing.portal == st.portal,
               Listing.first_seen_at < st.scan_at)
        .order_by(PriceHistory.listing_id, PriceHistory.id)
    )  # fmt: skip
    last: dict[int, tuple[PriceHistory, Listing]] = {}
    for ph, lst in session.execute(q):
        last[lst.id] = (ph, lst)  # kilka wpisów w jednym skanie — ostatni
    for ph, lst in last.values():
        before = session.scalar(
            select(PriceHistory.price)
            .where(PriceHistory.listing_id == lst.id, PriceHistory.observed_at < st.scan_at)
            .order_by(PriceHistory.observed_at.desc(), PriceHistory.id.desc())
            .limit(1)
        )
        prop = session.get(Property, lst.property_id)
        area = effective_value(prop, "area_m2") if prop is not None else None
        diff = ph.price - before if before is not None else None
        out["changes"].append({
            "property_id": lst.property_id, "listing_id": lst.id, "portal": lst.portal,
            "url": lst.url, "title": (prop.title if prop is not None else None) or lst.title,
            "district": effective_value(prop, "district") if prop is not None else None,
            "before": before, "after": ph.price, "diff": diff,
            "diff_pct": round(100 * diff / before, 1) if diff is not None and before else None,
            "price_m2_after": round(ph.price / area) if area else None,
        })  # fmt: skip
    out["changes"].sort(key=lambda x: (x["diff_pct"] is None, x["diff_pct"] or 0))
    return out
