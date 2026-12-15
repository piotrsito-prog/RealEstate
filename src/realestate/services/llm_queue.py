"""Kolejka analizy LLM (LLM-06): oferty zaznaczone przez użytkownika do analizy."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from realestate.db.base import utcnow
from realestate.db.models import AnalysisState, Property


@dataclass
class QueueResult:
    added: int = 0
    already: int = 0  # były już w kolejce
    skipped_analyzed: int = 0  # przeanalizowane, pominięte (bez „także już przeanalizowane”)
    removed: int = 0
    missing: int = 0  # nieistniejące ID
    queued_total: int = 0


def queued_count(session: Session) -> int:
    q = select(func.count()).select_from(Property).where(Property.llm_queued_at.is_not(None))
    return session.scalar(q) or 0


def queued_ids(session: Session) -> list[int]:
    q = select(Property.id).where(Property.llm_queued_at.is_not(None))
    return list(session.scalars(q.order_by(Property.llm_queued_at, Property.id)))


def add(
    session: Session,
    ids: Iterable[int],
    *,
    include_analyzed: bool = False,
    now: datetime | None = None,
) -> QueueResult:
    """Dodaj do kolejki; przeanalizowane pomijane, chyba że `include_analyzed`."""
    now = now or utcnow()
    wanted = set(ids)
    res = QueueResult()
    props = list(session.scalars(select(Property).where(Property.id.in_(wanted)))) if wanted else []
    res.missing = len(wanted) - len(props)
    for p in props:
        if p.llm_queued_at is not None:
            res.already += 1
        elif p.analysis_state is not AnalysisState.PENDING and not include_analyzed:
            res.skipped_analyzed += 1
        else:
            p.llm_queued_at = now
            res.added += 1
    session.commit()
    res.queued_total = queued_count(session)
    return res


def remove(session: Session, ids: Iterable[int] | None = None) -> QueueResult:
    """Zdejmij z kolejki wskazane (None = całą kolejkę)."""
    q = select(Property).where(Property.llm_queued_at.is_not(None))
    if ids is not None:
        q = q.where(Property.id.in_(set(ids)))
    res = QueueResult()
    for p in session.scalars(q):
        p.llm_queued_at = None
        res.removed += 1
    session.commit()
    res.queued_total = queued_count(session)
    return res
