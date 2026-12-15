"""Zatrzymanie i wycofanie przebiegów (JOB-03, WEB-08)."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from typer.testing import CliRunner

from realestate.cli import EXIT_ERROR, app
from realestate.config import load_config
from realestate.db.models import (
    AnalysisState,
    GeoPrecision,
    JobKind,
    JobLock,
    JobState,
    JobTrigger,
    Listing,
    LlmResult,
    Property,
    Rental,
)
from realestate.db.session import engine_for, session_factory
from realestate.services import jobs
from realestate.services.analyze import analyze
from realestate.services.recalc import recalc
from realestate.services.scan import scan
from realestate.web import create_app

from .conftest import write_config
from .test_analyze import FACTS, add_property
from .test_llm_claude_cli import FakeProvider
from .test_matching import NOW
from .test_recalc import sale
from .test_scan_rent import RENT, rent_item
from .test_scan_service import PROFILE, FakeFetcher, item

DEAD = 999_999_99


@pytest.fixture
def factory(session, cfg):
    return session_factory(engine_for(cfg))


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def request(session, run, mode=jobs.MODE_STOP):
    run.cancel_requested_at = NOW
    run.cancel_mode = mode
    session.commit()


# --- checkpoint ---------------------------------------------------------------------------


def test_checkpoint_noop_outside_job():
    jobs.checkpoint()  # bez przebiegu — nic


def test_checkpoint_interval(session, cfg, factory):
    run = jobs.start(session, cfg, JobKind.SCAN)
    t = [0.0]
    with jobs.cancellation(factory, run.id, interval_s=1.0, clock=lambda: t[0]):
        jobs.checkpoint()  # brak żądania
        request(session, run, jobs.MODE_ROLLBACK)
        t[0] = 0.5
        jobs.checkpoint()  # w odstępie — bez sprawdzania bazy
        t[0] = 1.1
        with pytest.raises(jobs.JobCancelled) as e:
            jobs.checkpoint()
    assert e.value.mode == "rollback"
    jobs.checkpoint()  # po wyjściu z kontekstu — znowu nic


def test_cancelled_not_caught_by_except_exception():
    try:
        try:
            raise jobs.JobCancelled()
        except Exception:
            pytest.fail("JobCancelled przechwycony przez except Exception")
    except jobs.JobCancelled:
        pass


# --- przerwanie skanu w bezpiecznym punkcie ------------------------------------------------


def test_scan_stops_after_current_page(session, cfg, factory, tmp_path):
    profiles = [PROFILE, {**PROFILE, "name": "wola", "districts": ["Wola"]}]
    cfg2 = load_config(write_config(tmp_path, {"search_profiles": profiles}))
    run = jobs.start(session, cfg2, JobKind.SCAN)

    class CancelOnFirst(FakeFetcher):
        def get(self, url, *, portal, expect=None):
            html = super().get(url, portal=portal, expect=expect)
            if len(self.calls) == 1:
                request(session, run)  # „ktoś kliknął Zatrzymaj” podczas pobierania 1. strony
            return html

    f = CancelOnFirst({"mokotow": [item(1), item(2)], "wola": [item(3, district="Wola")]})
    with jobs.cancellation(factory, run.id, interval_s=0), pytest.raises(jobs.JobCancelled):
        scan(session, cfg2, f, now=NOW)
    assert [c for c in f.calls if "/wola" in c] == []  # drugi profil nie pobrany
    assert count(session, Listing) == 2  # strona 1 zapisana przed przerwaniem


# --- wycofanie ----------------------------------------------------------------------------------


def test_rollback_scan_removes_only_new_records(session, cfg):
    cfg.search_profiles = [cfg.search_profiles[0].model_copy(update={**PROFILE}),
                           cfg.search_profiles[0].model_copy(update={**RENT})]  # fmt: skip
    from .test_scan_rent import FakeFetcher as RentFetcher

    cfg.scan.max_details_per_run = 0  # atrapa nie ma stron ogłoszeń sprzedaży

    # stan sprzed przebiegu: ogłoszenie 1, oferta najmu 100 i powiązana nieruchomość
    old = RentFetcher([rent_item(100)], sales=[item(1)])
    scan(session, cfg, old, now=NOW - timedelta(days=1))
    old_prop = session.scalar(select(Listing).where(Listing.portal_id == "1")).property
    old_prop.analysis_state = AnalysisState.DONE
    session.commit()
    start = NOW
    run = jobs.start(session, cfg, JobKind.SCAN, now=start)
    new = RentFetcher([rent_item(100), rent_item(101, rent=9000)], sales=[item(1), item(2)])
    scan(session, cfg, new, now=start + timedelta(seconds=5))
    session.commit()
    rental101 = session.scalar(select(Rental).where(Rental.portal_id == "101"))
    new_listing = session.scalar(select(Listing).where(Listing.portal_id == "2"))
    new_listing.raw_snapshot_ref = "otodom/2.json"  # snapshot jak po pobraniu szczegółów
    snap = cfg.snapshot_dir / new_listing.raw_snapshot_ref
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.write_text("{}", encoding="utf-8")
    assert count(session, Listing) == 2 and count(session, Rental) == 2
    # nieruchomość sprzed przebiegu powiązana z nową ofertą najmu
    rental101.lat, rental101.lon, rental101.geo_precision = 52.2, 21.0, GeoPrecision.STREET
    old_prop.lat, old_prop.lon = 52.2, 21.0
    session.commit()
    recalc(session, cfg, [old_prop.id])
    assert any(link.rental_id == rental101.id for link in old_prop.rental_links)

    out = jobs.rollback_run(session, cfg, run)
    session.expire_all()
    assert out["listings"] == 1 and out["properties"] == 1 and out["rentals"] == 1
    assert out["recalculated"] == 1
    assert [x.portal_id for x in session.scalars(select(Listing))] == ["1"]
    assert [x.portal_id for x in session.scalars(select(Rental))] == ["100"]
    assert count(session, Property) == 1 and not snap.exists()
    assert all(
        link.rental_id != rental101.id for link in session.get(Property, old_prop.id).rental_links
    )


def test_rollback_analyze_returns_to_queue(session, cfg):
    before = add_property(session, 1)
    analyze(session, cfg, [FakeProvider(FACTS)], now=NOW - timedelta(days=1))
    p = add_property(session, 2)
    session.commit()
    run = jobs.start(session, cfg, JobKind.ANALYZE, now=NOW)
    analyze(session, cfg, [FakeProvider(FACTS)], now=NOW + timedelta(seconds=1))
    recalc(session, cfg, [p.id], NOW + timedelta(seconds=2))
    out = jobs.rollback_run(session, cfg, run)
    session.expire_all()
    assert out["llm_results"] == 1 and out["reanalyze"] == 1
    assert p.analysis_state is AnalysisState.PENDING and p.analyzed_at is None
    assert before.analysis_state is AnalysisState.DONE  # sprzed przebiegu — bez zmian
    assert count(session, LlmResult) == 1 and not p.analyses


def test_rollback_not_for_recalc(session, cfg):
    run = jobs.start(session, cfg, JobKind.RECALC, pid=DEAD)
    with pytest.raises(ValueError, match="Wycofanie niedostępne"):
        jobs.request_cancel(session, cfg, run.id, rollback=True)


# --- request_cancel ------------------------------------------------------------------------


def test_cancel_dead_process_immediately(session, cfg):
    run = jobs.start(session, cfg, JobKind.SCAN, pid=DEAD)
    jobs.request_cancel(session, cfg, run.id, rollback=True)
    assert run.state is JobState.CANCELLED and run.cancel_mode == "rollback"
    assert run.summary["rollback"]["listings"] == 0 and count(session, JobLock) == 0
    with pytest.raises(jobs.NotRunning):
        jobs.request_cancel(session, cfg, run.id)


def test_cancel_live_process_waits_then_force(session, cfg):
    live = os.getppid()  # żyjący proces inny niż bieżący
    run = jobs.start(session, cfg, JobKind.RUN, pid=live)
    killed = []
    jobs.request_cancel(session, cfg, run.id, kill=killed.append)
    assert run.state is JobState.RUNNING and run.cancel_requested_at and killed == []
    first = run.cancel_requested_at
    jobs.request_cancel(session, cfg, run.id, rollback=True, force=True, kill=killed.append)
    assert killed == [live] and run.state is JobState.CANCELLED
    assert run.cancel_requested_at == first and run.cancel_mode == "rollback"


# --- CLI -----------------------------------------------------------------------------------------


def test_cli_cancelled_run(config_file, session, cfg):
    sale(session, 1)
    session.commit()
    run = jobs.start(session, cfg, JobKind.RECALC, JobTrigger.WEB, args=["recalc", "--all"])
    request(session, run)  # żądanie przed przejęciem — pierwszy punkt kontrolny przerwie
    r = CliRunner().invoke(app, ["--config", str(config_file), "--job-id", str(run.id), "recalc"])
    assert r.exit_code == EXIT_ERROR and "zatrzymany" in r.output
    session.refresh(run)
    assert run.state is JobState.CANCELLED and count(session, JobLock) == 0
    assert "zatrzymany na żądanie" in run.log


# --- WWW i API ------------------------------------------------------------------------------------


@pytest.fixture
def client(session, cfg):
    application = create_app(cfg, session_factory(engine_for(cfg)))
    application.state.kill = lambda pid: None
    with TestClient(application) as c:
        yield c


def test_api_cancel(client, session, cfg):
    run = jobs.start(session, cfg, JobKind.ANALYZE, pid=DEAD)
    r = client.post(f"/api/v1/jobs/{run.id}/cancel", json={"rollback": True})
    assert r.status_code == 200 and r.json()["state"] == "cancelled"
    assert r.json()["cancel_mode"] == "rollback" and "rollback" in r.json()["summary"]
    assert client.post(f"/api/v1/jobs/{run.id}/cancel", json={}).status_code == 409
    assert client.post("/api/v1/jobs/999/cancel", json={}).status_code == 404
    rec = jobs.start(session, cfg, JobKind.RECALC, pid=DEAD)
    assert client.post(f"/api/v1/jobs/{rec.id}/cancel", json={"rollback": True}).status_code == 422


def test_page_buttons_and_cancel(client, session, cfg):
    run = jobs.start(session, cfg, JobKind.SCAN, pid=os.getppid())
    page = client.get(f"/jobs/{run.id}").text
    assert "Zatrzymaj</button>" in page and "Zatrzymaj i wycofaj" in page
    r = client.post(f"/jobs/{run.id}/cancel", data={"rollback": "false"}, follow_redirects=False)
    assert r.status_code == 303
    page = client.get(r.headers["location"]).text
    assert "bezpiecznym punkcie" in page and "Wymuś zakończenie" in page
    r = client.post(f"/jobs/{run.id}/cancel", data={"force": "true"}, follow_redirects=False)
    assert "anulowany" in client.get(r.headers["location"]).text
    session.refresh(run)
    assert run.state is JobState.CANCELLED
    rec = jobs.start(session, cfg, JobKind.RECALC, pid=os.getppid())
    assert "Zatrzymaj i wycofaj" not in client.get(f"/jobs/{rec.id}").text


# --- wyścig: żądanie po ostatnim punkcie kontrolnym ------------------------------------------


def test_finish_after_cancel_request_is_refused(session, cfg):
    run = jobs.start(session, cfg, JobKind.SCAN, pid=os.getppid())
    jobs.request_cancel(session, cfg, run.id, rollback=True, kill=lambda pid: None)
    assert not jobs.finish(session, run, summary={"x": 1})
    assert run.state is JobState.RUNNING and run.cancel_mode == "rollback"
    jobs.finish_cancelled(session, cfg, run)
    assert run.state is JobState.CANCELLED and "rollback" in run.summary


def test_cli_honours_request_without_checkpoint(config_file, session, cfg):
    run = jobs.start(session, cfg, JobKind.RECALC, JobTrigger.WEB, args=["recalc", "--all"])
    request(session, run)  # brak nieruchomości → żaden punkt kontrolny nie zadziała
    r = CliRunner().invoke(app, ["--config", str(config_file), "--job-id", str(run.id), "recalc"])
    assert r.exit_code == EXIT_ERROR
    session.refresh(run)
    assert run.state is JobState.CANCELLED and count(session, JobLock) == 0
