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
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from realestate.config import AppConfig
from realestate.db.base import utcnow
from realestate.db.models import JobKind, JobLock, JobRun, JobState, JobTrigger
from realestate.logging_setup import FORMAT, SecretMaskingFilter

log = logging.getLogger(__name__)

CHAINED = {JobKind.SCAN, JobKind.ANALYZE, JobKind.RECALC}
MAX_LOG_CHARS = 200_000
BACKGROUND_KINDS = {JobKind.SCAN, JobKind.ANALYZE, JobKind.RECALC, JobKind.RUN}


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
) -> None:
    run.errors = [*(run.errors or []), *errors]
    run.summary = summary
    run.state = JobState.FAILED if failed or run.errors else JobState.SUCCEEDED
    run.finished_at = now or utcnow()
    run.progress = 1.0
    session.execute(delete(JobLock).where(JobLock.holder_run_id == run.id))
    session.commit()


class JobLogHandler(logging.Handler):
    """Dopisuje rekordy logów do `job_run.log` (osobna sesja, zapis od razu)."""

    def __init__(self, factory: sessionmaker, run_id: int, secrets: Iterable[str] = ()):
        super().__init__(logging.INFO)
        self.factory = factory
        self.run_id = run_id
        self.setFormatter(logging.Formatter(FORMAT))
        self.addFilter(SecretMaskingFilter(secrets))

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(("sqlalchemy", "alembic", "httpx", "httpcore")):
            return
        try:
            line = self.format(record) + "\n"
            with self.factory() as s:
                run = s.get(JobRun, self.run_id)
                if run is not None and len(run.log or "") < MAX_LOG_CHARS:
                    run.log = (run.log or "") + line
                    s.commit()
        except Exception:  # pragma: no cover - log nie może przerwać zadania
            self.handleError(record)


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
        if not isinstance(e, SystemExit) and type(e).__name__ != "Exit":
            log.error("przebieg przerwany: %s", e, exc_info=True)
        raise
    finally:
        root.removeHandler(handler)
        root.setLevel(level)


# --- zadania w tle z WWW ------------------------------------------------------------------


def command_args(kind: JobKind, property_id: int | None = None) -> list[str]:
    """Argumenty CLI dla rodzaju zadania (bez opcji globalnych)."""
    if kind is JobKind.ANALYZE and property_id is not None:
        return ["analyze", "--property", str(property_id), "--force"]
    if kind is JobKind.RECALC:
        return ["recalc", "--all"]
    return [kind.value]


def launch_background(
    session: Session,
    cfg: AppConfig,
    kind: JobKind,
    property_id: int | None = None,
    popen=subprocess.Popen,
) -> JobRun:
    """Załóż przebieg (blokada od razu) i uruchom proces CLI, który go przejmie (JOB-01)."""
    if kind not in BACKGROUND_KINDS:
        raise ValueError(f"Zadanie {kind.value} nie jest dostępne z WWW")
    if cfg.config_file is None:
        raise ValueError("Nieznany plik konfiguracji — nie można uruchomić procesu")
    args = command_args(kind, property_id)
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
