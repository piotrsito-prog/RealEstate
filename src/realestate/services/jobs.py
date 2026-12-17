"""Przebiegi zadań i blokady (JOB-01, JOB-02, WEB-07, OPS-04).

Każdy przebieg (CLI, cron, WWW) ma wiersz `job_run`: wyzwalacz, czas, stan, postęp, log
(rekordy `logging` z maskowaniem sekretów), błędy, wynik. Blokada `job_lock` na rodzaj
zadania; `run` wyklucza się z `scan`/`analyze`/`recalc`. Blokada osierocona (proces nie żyje
albo starsza niż `jobs.lock_timeout_h`) jest zwalniana przy kolejnej próbie.

Zadania z WWW: serwer zakłada `job_run` i blokadę, potem uruchamia osobny proces CLI
(`--job-id`), który przejmuje przebieg (decyzja użytkownika przy planowaniu E1.7).
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import JobKind, JobLock, JobRun, JobState, JobTrigger
from realestate.logging_setup import FORMAT, SecretMaskingFilter

log = logging.getLogger(__name__)

CHAINED = {JobKind.SCAN, JobKind.ANALYZE, JobKind.RECALC}
MAX_LOG_CHARS = 200_000
BACKGROUND_KINDS = {JobKind.SCAN, JobKind.ANALYZE, JobKind.RECALC, JobKind.RUN, JobKind.RCN_SYNC}


class JobBusy(RuntimeError):
    """Zadanie tego rodzaju (lub kolidujące) już trwa."""

    def __init__(self, run: JobRun | None, kind: JobKind):
        self.run = run
        what = f"{run.kind.value} #{run.id}" if run is not None else kind.value
        super().__init__(f"Zadanie już trwa: {what}")


def conflicts(kind: JobKind) -> set[JobKind]:
    """Rodzaje, których trwający przebieg blokuje `kind`."""
    if kind is JobKind.RUN:
        return {JobKind.RUN, *CHAINED}
    if kind in CHAINED:
        return {kind, JobKind.RUN}
    return {kind}


def pid_alive(pid: int | None) -> bool:
    """Czy proces istnieje (bez wysyłania sygnałów — na Windows `os.kill` zabija proces)."""
    if not pid:
        return False
    if sys.platform == "win32":
        import ctypes

        process_query_limited_information = 0x1000
        still_active = 259
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(process_query_limited_information, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            return bool(ok) and code.value == still_active
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _orphaned(run: JobRun | None, lock: JobLock, cfg: AppConfig, now: datetime) -> str | None:
    if run is None or run.state is not JobState.RUNNING:
        return "przebieg zakończony"
    if lock.acquired_at < now - timedelta(hours=cfg.jobs.lock_timeout_h):
        return f"przekroczony czas {cfg.jobs.lock_timeout_h} h"
    if run.pid is not None and not pid_alive(run.pid):
        return f"proces {run.pid} nie działa"
    return None


def release_orphans(session: Session, cfg: AppConfig, now: datetime | None = None) -> list[int]:
    """Zwolnij blokady osierocone; ich przebiegi → `failed`. Zwraca ID zwolnionych przebiegów."""
    now = now or utcnow()
    released = []
    for lock in session.scalars(select(JobLock)).all():
        run = session.get(JobRun, lock.holder_run_id)
        reason = _orphaned(run, lock, cfg, now)
        if reason is None:
            continue
        session.delete(lock)
        if run is not None and run.state is JobState.RUNNING:
            run.state = JobState.FAILED
            run.finished_at = now
            run.errors = [*(run.errors or []), f"przerwany: blokada osierocona ({reason})"]
            released.append(run.id)
        log.warning("zwolniono blokadę %s (%s)", lock.kind.value, reason)
    session.commit()
    return released


def running(session: Session, cfg: AppConfig, kind: JobKind) -> JobRun | None:
    """Trwający przebieg kolidujący z `kind` (po zwolnieniu osieroconych)."""
    release_orphans(session, cfg)
    q = select(JobLock).where(JobLock.kind.in_(conflicts(kind)))
    lock = session.scalars(q).first()
    return session.get(JobRun, lock.holder_run_id) if lock else None


def start(
    session: Session,
    cfg: AppConfig,
    kind: JobKind,
    trigger: JobTrigger = JobTrigger.CLI,
    args: Iterable[str] = (),
    pid: int | None = None,
    now: datetime | None = None,
) -> JobRun:
    """Nowy przebieg z blokadą. Rzuca `JobBusy`, gdy trwa kolidujący."""
    now = now or utcnow()
    busy = running(session, cfg, kind)
    if busy is not None:
        raise JobBusy(busy, kind)
    run = JobRun(kind=kind, trigger=trigger, started_at=now, state=JobState.RUNNING,
                 progress=0.0, log="", errors=[], args=list(args),
                 pid=os.getpid() if pid is None else pid)  # fmt: skip
    session.add(run)
    session.flush()
    session.add(JobLock(kind=kind, holder_run_id=run.id, acquired_at=now))
    try:
        session.commit()
    except IntegrityError as e:  # równoczesny start tego samego rodzaju
        session.rollback()
        raise JobBusy(None, kind) from e
    return run


def adopt(session: Session, run_id: int) -> JobRun:
    """Proces uruchomiony z WWW przejmuje przebieg założony przez serwer."""
    run = session.get(JobRun, run_id)
    if run is None or run.state is not JobState.RUNNING:
        raise ValueError(f"Brak trwającego przebiegu {run_id}")
    run.pid = os.getpid()
    session.commit()
    return run


def set_progress(session: Session, run: JobRun, value: float) -> None:
    run.progress = max(0.0, min(1.0, value))
    session.commit()


def finish(
    session: Session,
    run: JobRun,
    *,
    errors: Iterable[str] = (),
    summary: dict[str, Any] | None = None,
    failed: bool = False,
    now: datetime | None = None,
) -> bool:
    """Zakończ przebieg. Atomowo: tylko gdy nie zgłoszono zatrzymania (JOB-03) — wtedy
    zwraca False i nic nie zmienia (wywołujący kończy przez `finish_cancelled`)."""
    all_errors = [*(run.errors or []), *errors]
    state = JobState.FAILED if failed or all_errors else JobState.SUCCEEDED
    res = session.execute(
        update(JobRun)
        .where(JobRun.id == run.id, JobRun.cancel_requested_at.is_(None))
        .values(
            errors=all_errors,
            summary=summary,
            state=state,
            finished_at=now or utcnow(),
            progress=1.0,
        )
    )
    if not res.rowcount:
        session.rollback()
        session.refresh(run)
        return False
    session.execute(delete(JobLock).where(JobLock.holder_run_id == run.id))
    session.commit()
    session.refresh(run)
    return True


LOG_BUSY_MS = 200  # zapis logu przebiegu nie czeka na zajętą bazę (E3.1)
DEFAULT_BUSY_MS = 15000  # jak db/session.py


class JobLogHandler(logging.Handler):
    """Dopisuje rekordy logów do `job_run.log` (osobna sesja, zapis od razu)."""

    def __init__(self, factory: sessionmaker, run_id: int, secrets: Iterable[str] = ()):
        super().__init__(logging.INFO)
        self.factory = factory
        self.run_id = run_id
        self._pending: list[str] = []
        self.setFormatter(logging.Formatter(FORMAT))
        self.addFilter(SecretMaskingFilter(secrets))

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(("sqlalchemy", "alembic", "httpx", "httpcore")):
            return
        try:
            self._pending.append(self.format(record) + "\n")
            self._flush_pending(busy_ms=LOG_BUSY_MS)
        except Exception:  # pragma: no cover - log nie może przerwać zadania
            self.handleError(record)

    def _flush_pending(self, busy_ms: int | None) -> None:
        """Dopisz zaległe linie. Baza zajęta (np. zapis w toku w sesji przebiegu — log wołany
        między `flush` a `commit`) → linie czekają na kolejny rekord zamiast blokować przebieg
        na `busy_timeout` (15 s) — E3.1, geokodowanie najmu OLX."""
        if not self._pending:
            return
        with self.factory() as s:
            sqlite = s.get_bind().dialect.name == "sqlite"
            if sqlite and busy_ms is not None:
                s.execute(text(f"PRAGMA busy_timeout={int(busy_ms)}"))
            try:
                run = s.get(JobRun, self.run_id)
                if run is not None and len(run.log or "") < MAX_LOG_CHARS:
                    run.log = (run.log or "") + "".join(self._pending)
                    s.commit()
                self._pending.clear()
            except OperationalError:
                s.rollback()  # zajęta — spróbujemy przy następnym rekordzie
            finally:
                if sqlite and busy_ms is not None:
                    s.execute(text(f"PRAGMA busy_timeout={DEFAULT_BUSY_MS}"))

    def close(self) -> None:
        with suppress(Exception):  # log nie może przerwać zadania
            self._flush_pending(busy_ms=None)
        super().close()


@contextmanager
def job_logging(factory: sessionmaker, run: JobRun, secrets: Iterable[str] = ()) -> Iterator[None]:
    handler = JobLogHandler(factory, run.id, secrets)
    root = logging.getLogger()
    level = root.level
    root.addHandler(handler)
    if level > logging.INFO or level == logging.NOTSET:
        root.setLevel(logging.INFO)  # log przebiegu zawsze od INFO
    try:
        yield
    except BaseException as e:
        if isinstance(e, JobCancelled):
            log.warning("%s", e)
        elif not isinstance(e, SystemExit) and type(e).__name__ != "Exit":
            log.error("przebieg przerwany: %s", e, exc_info=True)
        raise
    finally:
        root.removeHandler(handler)
        handler.close()
        root.setLevel(level)


# --- zadania w tle z WWW ------------------------------------------------------------------


def command_args(
    kind: JobKind, property_id: int | None = None, extra: Iterable[str] = ()
) -> list[str]:
    """Argumenty CLI dla rodzaju zadania (bez opcji globalnych); `extra` — np. opcje analizy."""
    if kind is JobKind.ANALYZE and property_id is not None:
        return ["analyze", "--property", str(property_id), "--force", *extra]
    if kind is JobKind.RECALC:
        return ["recalc", "--all"]
    return [kind.value, *extra]


def launch_background(
    session: Session,
    cfg: AppConfig,
    kind: JobKind,
    property_id: int | None = None,
    popen=subprocess.Popen,
    extra_args: Iterable[str] = (),
) -> JobRun:
    """Załóż przebieg (blokada od razu) i uruchom proces CLI, który go przejmie (JOB-01)."""
    if kind not in BACKGROUND_KINDS:
        raise ValueError(f"Zadanie {kind.value} nie jest dostępne z WWW")
    if cfg.config_file is None:
        raise ValueError("Nieznany plik konfiguracji — nie można uruchomić procesu")
    args = command_args(kind, property_id, extra_args)
    server_pid = os.getpid()  # do czasu przejęcia przez proces potomny
    run = start(session, cfg, kind, JobTrigger.WEB, args=args, pid=server_pid)
    cmd = [sys.executable, "-m", "realestate.cli", "--config", str(cfg.config_file),
           "--job-id", str(run.id), *args]  # fmt: skip
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    out = Path(cfg.log_dir) / "jobs-web.log"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # wyjście procesu w logu jako UTF-8
    kw: dict[str, Any] = {"cwd": str(cfg.base_dir), "stdin": subprocess.DEVNULL, "env": env}
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    try:
        with open(out, "ab") as fh:
            proc = popen(cmd, stdout=fh, stderr=subprocess.STDOUT, **kw)
    except Exception as e:
        finish(session, run, errors=[f"nie udało się uruchomić procesu: {e}"], failed=True)
        raise
    session.refresh(run)
    if run.pid == server_pid:  # proces jeszcze nie przejął przebiegu
        run.pid = proc.pid
        session.commit()
    return run


# --- anulowanie i wycofanie (JOB-03) -----------------------------------------------------

MODE_STOP = "stop"
MODE_ROLLBACK = "rollback"
ROLLBACK_KINDS = {JobKind.SCAN, JobKind.ANALYZE, JobKind.RUN}
CANCELLABLE_KINDS = {JobKind.SCAN, JobKind.ANALYZE, JobKind.RECALC, JobKind.RUN, JobKind.RCN_SYNC}


class JobCancelled(BaseException):
    """Przebieg zatrzymany na żądanie. `BaseException` — żeby nie przechwyciło go
    żadne `except Exception` w usługach (jak KeyboardInterrupt)."""

    def __init__(self, mode: str = MODE_STOP):
        self.mode = mode
        super().__init__(f"przebieg zatrzymany na żądanie ({mode})")


class NotRunning(ValueError):
    """Przebieg już się zakończył (nie ma czego zatrzymywać)."""


_checker: Callable[[], None] | None = None


def checkpoint() -> None:
    """Bezpieczny punkt przerwania w usługach (po zapisaniu elementu). Bez przebiegu — nic."""
    if _checker is not None:
        _checker()


@contextmanager
def cancellation(
    factory: sessionmaker,
    run_id: int,
    interval_s: float = 1.0,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[None]:
    """Włącz sprawdzanie żądania zatrzymania przebiegu `run_id` (najwyżej co `interval_s`)."""
    global _checker
    last = [float("-inf")]

    def check() -> None:
        now = clock()
        if now - last[0] < interval_s:
            return
        last[0] = now
        with factory() as s:
            run = s.get(JobRun, run_id)
            if run is not None and run.cancel_requested_at is not None:
                raise JobCancelled(run.cancel_mode or MODE_STOP)

    prev, _checker = _checker, check
    try:
        yield
    finally:
        _checker = prev


def kill_tree(pid: int) -> None:
    """Zakończ proces wraz z potomnymi (Playwright, claude -p)."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
    else:  # pragma: no cover - Linux (E5)
        import signal

        with suppress(ProcessLookupError):
            os.killpg(os.getpgid(pid), signal.SIGTERM)


def _delete_snapshot(cfg: AppConfig, ref: str | None) -> None:
    if ref:
        try:
            (cfg.snapshot_dir / ref).unlink(missing_ok=True)
        except OSError as e:  # pragma: no cover
            log.warning("snapshot %s: %s", ref, e)


def _delete_merge_candidates(session: Session, property_ids: set[int]) -> None:
    from realestate.db.models import MergeCandidate

    session.execute(
        delete(MergeCandidate).where(
            MergeCandidate.property_a_id.in_(property_ids)
            | MergeCandidate.property_b_id.in_(property_ids)
        )
    )


def rollback_run(session: Session, cfg: AppConfig, run: JobRun) -> dict[str, int]:
    """Usuń rekordy utworzone przez przebieg (od `run.started_at`), JOB-03.

    Zmian w rekordach istniejących wcześniej nie cofamy (data widzenia, cena, szczegóły).
    """
    from realestate.db.models import Analysis, Listing, LlmResult, Property, Rental

    from .recalc import recalc

    if run.kind not in ROLLBACK_KINDS:
        raise ValueError(f"Wycofanie niedostępne dla zadania {run.kind.value}")
    since = run.started_at
    out = {"listings": 0, "properties": 0, "rentals": 0, "llm_results": 0, "reanalyze": 0}
    affected: set[int] = set()
    if run.kind in (JobKind.SCAN, JobKind.RUN):
        new_props = list(session.scalars(select(Property).where(Property.first_seen_at >= since)))
        new_ids = {p.id for p in new_props}
        for lst in session.scalars(select(Listing).where(Listing.first_seen_at >= since)):
            _delete_snapshot(cfg, lst.raw_snapshot_ref)
            session.delete(lst)  # z historią cen (cascade)
            out["listings"] += 1
        for r in session.scalars(select(Rental).where(Rental.first_seen_at >= since)):
            links = [*r.property_links, *r.split_links]  # RENT-06: także próba podziału
            affected |= {link.property_id for link in links}
            for link in links:
                session.delete(link)
            session.delete(r)
            out["rentals"] += 1
        session.flush()
        if new_ids:
            session.execute(delete(LlmResult).where(LlmResult.property_id.in_(new_ids)))
            _delete_merge_candidates(session, new_ids)  # DATA-07 (E3.1)
        for p in new_props:
            if not p.listings:  # nieruchomość bez ogłoszeń sprzed przebiegu
                session.delete(p)
                out["properties"] += 1
        affected -= new_ids
    if run.kind in (JobKind.ANALYZE, JobKind.RUN):
        from realestate.db.models import AnalysisState

        llm = list(session.scalars(select(LlmResult).where(LlmResult.created_at >= since)))
        ids = {x.property_id for x in llm}
        for x in llm:
            session.delete(x)
        out["llm_results"] = len(llm)
        for p in session.scalars(select(Property).where(Property.id.in_(ids))):
            p.analysis_state = AnalysisState.PENDING  # wraca do kolejki analizy
            p.analyzed_at = None
            out["reanalyze"] += 1
        if ids:
            session.execute(delete(Analysis).where(Analysis.property_id.in_(ids)))
    session.commit()
    if affected:
        recalc(session, cfg, sorted(affected))
    out["recalculated"] = len(affected)
    log.warning("wycofano przebieg %s: %s", run.id, out)
    return out


def finish_cancelled(session: Session, cfg: AppConfig, run: JobRun) -> None:
    """Zakończ przebieg jako anulowany; przy trybie `rollback` — wycofaj jego rekordy."""
    summary = dict(run.summary or {})
    errors: list[str] = []
    if run.cancel_mode == MODE_ROLLBACK:
        try:
            summary["rollback"] = rollback_run(session, cfg, run)
        except Exception as e:
            session.rollback()
            errors.append(f"wycofanie nieudane: {e}")
            log.exception("wycofanie przebiegu %s", run.id)
    run.errors = [*(run.errors or []), *errors]
    run.summary = summary
    run.state = JobState.CANCELLED
    run.finished_at = utcnow()
    session.execute(delete(JobLock).where(JobLock.holder_run_id == run.id))
    session.commit()


def request_cancel(
    session: Session,
    cfg: AppConfig,
    run_id: int,
    *,
    rollback: bool = False,
    force: bool = False,
    kill=kill_tree,
    now: datetime | None = None,
) -> JobRun:
    """Żądanie zatrzymania (JOB-03). Żywy proces kończy się sam w bezpiecznym punkcie;
    martwy (albo `force`) — anulowanie od razu tutaj."""
    run = session.get(JobRun, run_id)
    if run is None:
        raise LookupError(f"Brak przebiegu {run_id}")
    if run.state is not JobState.RUNNING:
        raise NotRunning(f"Przebieg {run_id} nie trwa ({run.state.value})")
    if run.kind not in CANCELLABLE_KINDS:
        raise ValueError(f"Zadania {run.kind.value} nie można zatrzymać")
    if rollback and run.kind not in ROLLBACK_KINDS:
        raise ValueError(f"Wycofanie niedostępne dla zadania {run.kind.value}")
    # atomowo: tylko trwający przebieg (wyścig z jego zakończeniem)
    mode = MODE_ROLLBACK if rollback else func.coalesce(JobRun.cancel_mode, MODE_STOP)
    res = session.execute(
        update(JobRun)
        .where(JobRun.id == run_id, JobRun.state == JobState.RUNNING)
        .values(
            cancel_requested_at=func.coalesce(JobRun.cancel_requested_at, now or utcnow()),
            cancel_mode=mode,
        )
    )
    session.commit()
    session.refresh(run)
    if not res.rowcount:
        raise NotRunning(f"Przebieg {run_id} nie trwa ({run.state.value})")
    me = os.getpid()
    alive = run.pid not in (None, me) and pid_alive(run.pid)
    if alive and force:
        kill(run.pid)
        alive = False
    if not alive:
        finish_cancelled(session, cfg, run)
    return run
