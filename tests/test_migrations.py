from sqlalchemy import create_engine, inspect

from realestate.services import db_admin

EXPECTED_TABLES = {
    "property",
    "listing",
    "price_history",
    "property_override",
    "merge_candidate",
    "rental",
    "property_rental",
    "analysis",
    "rcn_transaction",
    "llm_result",
    "geocode_cache",
    "job_run",
    "job_lock",
    "report_sent",
}


def test_upgrade_head_creates_schema(cfg):
    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    db_admin.upgrade(cfg.db_url)
    tables = set(inspect(create_engine(cfg.db_url)).get_table_names())
    assert tables >= EXPECTED_TABLES
    assert "alembic_version" in tables


def test_models_match_migrations(cfg):
    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    db_admin.upgrade(cfg.db_url)
    db_admin.check(cfg.db_url)  # rzuca, jeśli brakuje migracji


def test_upgrade_is_idempotent(cfg):
    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    db_admin.upgrade(cfg.db_url)
    db_admin.upgrade(cfg.db_url)


def test_upgrade_with_data_rebuilds_referenced_table(cfg):
    """Przebudowa `property` (batch, CHECK nowej kolumny) przy powiązanych wierszach —
    na pustej bazie błąd kluczy obcych nie wychodzi (E1.8, migracja 0009)."""
    from realestate.db.session import make_engine

    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    db_admin.upgrade(cfg.db_url, "0008")
    engine = make_engine(cfg.db_url)  # PRAGMA foreign_keys=ON jak w aplikacji
    with engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO property (id, status, first_seen_at, last_seen_at, active, "
            "analysis_state) VALUES (1, 'new', '2026-12-01', '2026-12-01', 1, 'pending')"
        )
        c.exec_driver_sql(
            "INSERT INTO listing (property_id, portal, portal_id, url, first_seen_at, "
            "last_seen_at, active) VALUES (1, 'otodom', '1', 'https://x/1', '2026-12-01', "
            "'2026-12-01', 1)"
        )
    engine.dispose()
    db_admin.upgrade(cfg.db_url)
    engine = make_engine(cfg.db_url)
    with engine.connect() as c:
        assert c.exec_driver_sql("SELECT heating FROM property").scalar() is None
        assert c.exec_driver_sql("SELECT count(*) FROM listing").scalar() == 1
        assert c.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    engine.dispose()


def test_failed_migration_rolls_back_completely(cfg):
    """Migracja przerwana w połowie (po CREATE TABLE) nie zostawia zmian — DDL w transakcji."""
    import pytest

    from realestate.db.session import make_engine

    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    db_admin.upgrade(cfg.db_url, "0008")
    engine = make_engine(cfg.db_url)
    with engine.begin() as c:  # blokuje przebudowę `property` w 0009 (po utworzeniu tabeli)
        c.exec_driver_sql("CREATE TABLE _alembic_tmp_property (x INTEGER)")
    with pytest.raises(Exception, match="_alembic_tmp_property"):
        db_admin.upgrade(cfg.db_url)
    with engine.connect() as c:
        assert c.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == "0008"
        tables = {r[0] for r in c.exec_driver_sql("SELECT name FROM sqlite_master")}
        assert "property_comparable" not in tables
    with engine.begin() as c:
        c.exec_driver_sql("DROP TABLE _alembic_tmp_property")
    engine.dispose()
    db_admin.upgrade(cfg.db_url)
