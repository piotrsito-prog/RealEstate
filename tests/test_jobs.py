"""Przebiegi zadań, blokady, log, uruchamianie w tle (JOB-01, JOB-02)."""

from __future__ import annotations

import logging
import os
import subprocess
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from typer.testing import CliRunner

from realestate.cli import EXIT_ERROR, app
from realestate.db.base import utcnow
from realestate.db.models import JobKind, JobLock, JobRun, JobState, JobTrigger
from realestate.db.session import engine_for, session_factory
from realestate.services import jobs

runner = CliRunner()
DEAD_PID = 999_999_99


@pytest.fixture
def factory(session, cfg):
    return session_factory(engine_for(cfg))


def locks(session):
    return session.scalar(select(func.count()).select_from(JobLock))


def test_start_finish_and_lock(session, cfg):
    run = jobs.start(session, cfg, JobKind.SCAN, JobTrigger.CRON, args=["scan"])
    assert run.state is JobState.RUNNING and run.pid == os.getpid() and locks(session) == 1
    with pytest.raises(jobs.JobBusy, match="Zadanie już trwa: scan"):
        jobs.start(session, cfg, JobKind.SCAN)
    jobs.finish(session, run, summary={"scan": {"new": 1}})
    assert run.state is JobState.SUCCEEDED and run.finished_at and locks(session) == 0
    assert run.summary == {"scan": {"new": 1}} and run.trigger is JobTrigger.CRON
    jobs.finish(session, jobs.start(session, cfg, JobKind.SCAN), errors=["blokada portalu"])
    last = session.scalar(select(JobRun).order_by(JobRun.id.desc()))
    assert last.state is JobState.FAILED and last.errors == ["blokada portalu"]


@pytest.mark.parametrize(
    ("first", "second", "blocked"),
    [
        (JobKind.RUN, JobKind.SCAN, True),
        (JobKind.SCAN, JobKind.RUN, True),
        (JobKind.RECALC, JobKind.RUN, True),
        (JobKind.SCAN, JobKind.ANALYZE, False),
        (JobKind.BACKUP, JobKind.RUN, False),
    ],
)
def test_conflicts(session, cfg, first, second, blocked):
    jobs.start(session, cfg, first)
    if blocked:
        with pytest.raises(jobs.JobBusy):
            jobs.start(session, cfg, second)
    else:
        jobs.start(session, cfg, second)


def test_orphan_dead_process_released(session, cfg):
    run = jobs.start(session, cfg, JobKind.SCAN, pid=DEAD_PID)
    new = jobs.start(session, cfg, JobKind.SCAN)  # martwy proces → blokada zwolniona
    session.refresh(run)
    assert run.state is JobState.FAILED and "nie działa" in run.errors[0]
    assert new.state is JobState.RUNNING and locks(session) == 1


def test_orphan_timeout_released(session, cfg):
    jobs.start(session, cfg, JobKind.ANALYZE, now=utcnow() - timedelta(hours=7))
    assert jobs.start(session, cfg, JobKind.ANALYZE).state is JobState.RUNNING


def test_pid_alive():
    assert jobs.pid_alive(os.getpid())
    assert not jobs.pid_alive(DEAD_PID) and not jobs.pid_alive(None) and not jobs.pid_alive(0)


def test_log_handler_masks_secrets(session, cfg, factory):
    run = jobs.start(session, cfg, JobKind.SCAN)
    lg = logging.getLogger("realestate.test")
    with jobs.job_logging(factory, run, secrets=["tajne-haslo"]):
        lg.info("start skanu, hasło tajne-haslo")
        logging.getLogger("sqlalchemy.engine").warning("pomijane")
    lg.info("po zakończeniu — nie trafia")
    session.refresh(run)
    assert "start skanu, hasło ***" in run.log and "tajne-haslo" not in run.log
    assert "pomijane" not in run.log and "po zakończeniu" not in run.log


def test_log_handler_does_not_wait_for_locked_db(session, cfg, factory):
    """Rekord logu wołany, gdy sesja przebiegu trzyma zapis (flush przed commit) — bez
    czekania 15 s; linia trafia do logu przy kolejnym rekordzie (E3.1)."""
    import time

    from realestate.db.models import GeocodeCache

    run = jobs.start(session, cfg, JobKind.SCAN)
    lg = logging.getLogger("realestate.test")
    with jobs.job_logging(factory, run):
        session.add(GeocodeCache(query="blokada"))
        session.flush()  # transakcja zapisu otwarta
        t0 = time.monotonic()
        lg.info("w trakcie zapisu")
        assert time.monotonic() - t0 < 5
        session.commit()
        lg.info("po zapisie")
    session.refresh(run)
    assert "w trakcie zapisu" in run.log and "po zapisie" in run.log
    assert run.log.index("w trakcie zapisu") < run.log.index("po zapisie")


def test_launch_background(session, cfg):
    calls = []

    class Proc:
        pid = os.getpid()  # „żywy” proces potomny

    def popen(cmd, **kw):
        calls.append((cmd, kw))
        return Proc()

    run = jobs.launch_background(session, cfg, JobKind.ANALYZE, property_id=7, popen=popen)
    cmd, kw = calls[0]
    assert cmd[1:4] == ["-m", "realestate.cli", "--config"] and cmd[4] == str(cfg.config_file)
    assert cmd[5:] == ["--job-id", str(run.id), "analyze", "--property", "7", "--force"]
    assert kw["stdin"] is subprocess.DEVNULL and run.trigger is JobTrigger.WEB
    assert run.pid == os.getpid() and run.args == ["analyze", "--property", "7", "--force"]
    with pytest.raises(jobs.JobBusy):
        jobs.launch_background(session, cfg, JobKind.RUN, popen=popen)
    with pytest.raises(ValueError):
        jobs.launch_background(session, cfg, JobKind.BACKUP, popen=popen)


def test_launch_failure_marks_failed(session, cfg):
    def popen(cmd, **kw):
        raise OSError("brak pliku")

    with pytest.raises(OSError):
        jobs.launch_background(session, cfg, JobKind.SCAN, popen=popen)
    run = session.scalar(select(JobRun))
    assert run.state is JobState.FAILED and locks(session) == 0


# --- CLI -----------------------------------------------------------------------------


def test_cli_records_job_run(config_file, session):
    r = runner.invoke(app, ["--config", str(config_file), "--trigger", "cron", "recalc"])
    assert r.exit_code == 0, r.output
    run = session.scalar(select(JobRun))
    assert (run.kind, run.trigger, run.state) == (
        JobKind.RECALC,
        JobTrigger.CRON,
        JobState.SUCCEEDED,
    )
    assert run.args == ["recalc", "--all"] and run.summary["recalc"]["computed"] == 0
    assert run.progress == 1.0


def test_cli_busy_exit_1(config_file, session, cfg):
    jobs.start(session, cfg, JobKind.RUN)  # bieżący proces żyje
    r = runner.invoke(app, ["--config", str(config_file), "recalc"])
    assert r.exit_code == EXIT_ERROR and "zadanie już trwa" in r.output


def test_cli_adopts_web_job(config_file, session, cfg):
    run = jobs.start(session, cfg, JobKind.RECALC, JobTrigger.WEB, args=["recalc", "--all"])
    r = runner.invoke(
        app, ["--config", str(config_file), "--job-id", str(run.id), "recalc", "--all"]
    )
    assert r.exit_code == 0, r.output
    session.refresh(run)
    assert run.state is JobState.SUCCEEDED and locks(session) == 0
    assert session.scalar(select(func.count()).select_from(JobRun)) == 1


def test_cli_failure_recorded(config_file, session, monkeypatch):
    from realestate import cli

    def boom(*a, **k):
        raise RuntimeError("awaria")

    monkeypatch.setattr(cli, "_recalc_step", boom)
    r = runner.invoke(app, ["--config", str(config_file), "recalc"])
    assert r.exit_code == EXIT_ERROR
    run = session.scalar(select(JobRun))
    assert run.state is JobState.FAILED and locks(session) == 0
    assert "awaria" in run.log


def test_bad_trigger(config_file):
    r = runner.invoke(app, ["--config", str(config_file), "--trigger", "x", "recalc"])
    assert r.exit_code != 0
