"""Kopie zapasowe bazy SQLite z rotacją (OPS-03)."""

from __future__ import annotations

import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from realestate.db.base import utcnow

log = logging.getLogger(__name__)

PREFIX = "realestate-"
_NAME_RE = re.compile(r"^realestate-(\d{8}-\d{6})\.db$")
_STAMP = "%Y%m%d-%H%M%S"


@dataclass
class BackupResult:
    created: Path
    removed: list[Path]


def backup_name(ts: datetime) -> str:
    return f"{PREFIX}{ts.strftime(_STAMP)}.db"


def create_backup(db_path: Path, backup_dir: Path, now: datetime | None = None) -> Path:
    """Spójna kopia przez API kopii SQLite (bezpieczna przy otwartej bazie)."""
    if not db_path.is_file():
        raise FileNotFoundError(f"Brak bazy do skopiowania: {db_path}")
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / backup_name(now or utcnow())
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    log.info("backup created path=%s", target)
    return target


def _parse(path: Path) -> datetime | None:
    m = _NAME_RE.match(path.name)
    return datetime.strptime(m.group(1), _STAMP) if m else None


def select_to_keep(
    stamps: list[datetime], now: datetime, keep_daily: int, keep_monthly: int
) -> set[datetime]:
    """Najnowsza kopia z każdego z ostatnich `keep_daily` dni i `keep_monthly` miesięcy."""
    keep: set[datetime] = set()
    newest_first = sorted(stamps, reverse=True)

    today = now.date()
    seen_days: set = set()
    for ts in newest_first:
        d = ts.date()
        if (today - d).days < keep_daily and d not in seen_days:
            seen_days.add(d)
            keep.add(ts)

    month_index_now = now.year * 12 + now.month
    seen_months: set = set()
    for ts in newest_first:
        m = ts.year * 12 + ts.month
        if month_index_now - m < keep_monthly and m not in seen_months:
            seen_months.add(m)
            keep.add(ts)
    return keep


def rotate(backup_dir: Path, now: datetime, keep_daily: int, keep_monthly: int) -> list[Path]:
    files = {ts: p for p in backup_dir.glob(f"{PREFIX}*.db") if (ts := _parse(p))}
    keep = select_to_keep(list(files), now, keep_daily, keep_monthly)
    removed = []
    for ts, p in sorted(files.items()):
        if ts not in keep:
            p.unlink()
            removed.append(p)
    if removed:
        log.info("backup rotation removed=%d", len(removed))
    return removed


def backup(
    db_path: Path, backup_dir: Path, keep_daily: int, keep_monthly: int, now: datetime | None = None
) -> BackupResult:
    now = now or utcnow()
    created = create_backup(db_path, backup_dir, now)
    removed = rotate(backup_dir, now, keep_daily, keep_monthly)
    return BackupResult(created=created, removed=removed)
