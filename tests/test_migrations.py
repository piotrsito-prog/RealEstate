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
