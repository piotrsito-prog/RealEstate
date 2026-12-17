"""Szacunek daty dodania z numeru ID ogłoszenia (SCAN-02, Adresowo).

Adresowo podaje datę tylko na stronie ogłoszenia, a numery ID rosną w czasie (ok. 1500
dziennie, 2026-12). Punkty kalibracji: ogłoszenia portalu z dokładną datą ze strony
(`published_at_estimated = False`). Między punktami — interpolacja liniowa po monotonicznej
obwiedni (data nie maleje z ID); poza zakresem — ekstrapolacja średnim tempem przyrostu ID,
nie później niż „teraz”. Za mało danych (< 2 punkty albo rozpiętość < 1 doby) → skala zapasowa
wtyczki (punkt odniesienia i stałe tempo), a bez niej brak szacunku.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from realestate.db.models import Listing

MIN_SPAN = timedelta(days=1)


@dataclass
class IdDateScale:
    ids: list[int]
    times: list[float]  # sekundy POSIX (naiwny UTC), niemalejące
    rate: float  # ID na sekundę

    @classmethod
    def build(cls, points: list[tuple[int, datetime]]) -> IdDateScale | None:
        pts = sorted(points)
        if len(pts) < 2:
            return None
        ids: list[int] = []
        times: list[float] = []
        for pid, when in pts:
            t = when.replace(tzinfo=UTC).timestamp()
            if times and t < times[-1]:
                t = times[-1]  # obwiednia monotoniczna
            if ids and pid == ids[-1]:
                times[-1] = max(times[-1], t)
                continue
            ids.append(pid)
            times.append(t)
        span = times[-1] - times[0]
        if len(ids) < 2 or span < MIN_SPAN.total_seconds():
            return None
        return cls(ids=ids, times=times, rate=(ids[-1] - ids[0]) / span)

    def estimate(self, pid: int, now: datetime) -> datetime:
        ids, times = self.ids, self.times
        if pid <= ids[0]:
            t = times[0] - (ids[0] - pid) / self.rate
        elif pid >= ids[-1]:
            t = times[-1] + (pid - ids[-1]) / self.rate
        else:
            i = bisect_left(ids, pid)
            if ids[i] == pid:
                t = times[i]
            else:
                a, b = i - 1, i
                t = times[a] + (times[b] - times[a]) * (pid - ids[a]) / (ids[b] - ids[a])
        return min(datetime.fromtimestamp(t, UTC).replace(tzinfo=None), now)  # naiwny UTC


def calibration_points(session: Session, portal: str) -> list[tuple[int, datetime]]:
    rows = session.execute(
        select(Listing.portal_id, Listing.published_at).where(
            Listing.portal == portal,
            Listing.published_at.is_not(None),
            Listing.published_at_estimated.is_(False),
        )
    )
    return [(int(pid), when) for pid, when in rows if str(pid).isdigit()]


def fallback_scale(anchor: tuple[int, datetime], per_day: float) -> IdDateScale:
    """Skala z jednego punktu i stałego tempa (wtyczka) — gdy baza nie ma kalibracji."""
    pid, when = anchor
    return IdDateScale(
        ids=[pid - int(per_day), pid],
        times=[(when - timedelta(days=1)).replace(tzinfo=UTC).timestamp(),
               when.replace(tzinfo=UTC).timestamp()],
        rate=per_day / 86400,
    )  # fmt: skip


def scale_for(session: Session, portal: str, fallback: object = None) -> IdDateScale | None:
    """Skala z bazy; bez niej — zapasowa z wtyczki (`id_anchor`, `id_per_day`), jeśli jest."""
    scale = IdDateScale.build(calibration_points(session, portal))
    anchor, per_day = getattr(fallback, "id_anchor", None), getattr(fallback, "id_per_day", None)
    if scale is None and anchor and per_day:
        return fallback_scale(anchor, per_day)
    return scale
