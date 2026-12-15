"""Środowisko Alembic. URL bazy: opcja `sqlalchemy.url` albo z konfiguracji aplikacji."""

from __future__ import annotations

from alembic import context
from sqlalchemy import event

from realestate.db import Base
from realestate.db.session import make_engine

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url
    from realestate.config import load_config

    cfg = load_config()
    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    return cfg.db_url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _transactional_sqlite(engine) -> None:  # type: ignore[no-untyped-def]
    """pysqlite nie obejmuje DDL transakcją — nieudana migracja zostawiała bazę w połowie.
    Jawne BEGIN (przepis SQLAlchemy dla SQLite: „transactional DDL”)."""

    @event.listens_for(engine, "connect")
    def _no_driver_tx(dbapi_conn, _rec):  # type: ignore[no-untyped-def]
        dbapi_conn.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin(conn):  # type: ignore[no-untyped-def]
        conn.exec_driver_sql("BEGIN")


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection")
    if connectable is not None:
        _run(connectable)
        return
    engine = make_engine(_url())
    if engine.dialect.name == "sqlite":
        _transactional_sqlite(engine)
    with engine.connect() as connection:
        _run(connection)
    engine.dispose()


def _raw(connection, sql: str) -> list:  # type: ignore[no-untyped-def]
    """Polecenie przez kursor sterownika (PRAGMA foreign_keys działa tylko poza transakcją)."""
    cur = connection.connection.cursor()
    try:
        cur.execute(sql)
        return cur.fetchall()
    finally:
        cur.close()


def _run(connection) -> None:  # type: ignore[no-untyped-def]
    # SQLite: zmiana tabeli przez kopię (batch) usuwa starą tabelę — przy włączonych kluczach
    # obcych DROP tabeli z powiązanymi wierszami się nie uda. Wyłączone na czas migracji;
    # nowe naruszenia kluczy obcych wycofują całą migrację.
    sqlite = connection.dialect.name == "sqlite"
    if sqlite:
        before = len(_raw(connection, "PRAGMA foreign_key_check"))
        _raw(connection, "PRAGMA foreign_keys=OFF")
    try:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # SQLite: ALTER przez kopię tabeli
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
            if sqlite:
                bad = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                if len(bad) > before:
                    raise RuntimeError(f"Migracja naruszyła klucze obce: {bad[:5]}")
    finally:
        if sqlite:
            _raw(connection, "PRAGMA foreign_keys=ON")


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
