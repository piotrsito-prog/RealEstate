import sqlite3
from datetime import datetime, timedelta

import pytest

from realestate.services.backup import backup, backup_name, rotate, select_to_keep

NOW = datetime(2026, 12, 14, 3, 0, 0)


def test_keeps_14_daily_and_6_monthly():
    daily = [NOW - timedelta(days=d) for d in range(40)]
    extra_same_day = [NOW - timedelta(hours=1)]  # starsza kopia z dzisiaj
    monthly = [datetime(2026 - (m >= 12), (12 - m - 1) % 12 + 1, 15) for m in range(1, 10)]
    keep = select_to_keep(daily + extra_same_day + monthly, NOW, 14, 6)

    kept_days = {ts.date() for ts in keep if (NOW.date() - ts.date()).days < 14}
    assert len(kept_days) == 14
    assert NOW in keep and extra_same_day[0] not in keep  # z dnia zostaje najnowsza
    months = {(ts.year, ts.month) for ts in keep}
    assert len(months) <= 6
    assert min(months) == (2026, 7)


def test_rotate_deletes_files(tmp_path):
    for d in range(20):
        (tmp_path / backup_name(NOW - timedelta(days=d))).write_bytes(b"")
    (tmp_path / "other.db").write_bytes(b"")  # obcy plik nietknięty
    removed = rotate(tmp_path, NOW, keep_daily=14, keep_monthly=0)
    assert len(removed) == 6
    assert (tmp_path / "other.db").exists()


def test_backup_creates_consistent_copy(cfg, session):
    res = backup(cfg.db_path, cfg.backup_dir, 14, 6, now=NOW)
    assert res.created.name == "realestate-20261214-030000.db"
    con = sqlite3.connect(res.created)
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    con.close()
    assert "property" in tables


def test_backup_missing_db(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup(tmp_path / "none.db", tmp_path / "b", 14, 6)
