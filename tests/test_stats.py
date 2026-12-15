"""Statystyki bazy (WEB-09): liczby, stan, dzielnice, przebiegi, strona i API."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from realestate.db.models import AnalysisState, GeoPrecision, JobKind, PriceHistory
from realestate.db.session import engine_for, session_factory
from realestate.services import jobs
from realestate.services.recalc import recalc
from realestate.services.stats import db_state, stats
from realestate.web import create_app

from .test_matching import NOW, make_rental
from .test_recalc import sale

DEAD = 999_999_99


@pytest.fixture
def data(session, cfg):
    props = [sale(session, i, price=600_000 + i * 1000) for i in range(4)]
    props.append(sale(session, 9, price=500_000))  # okazja
    props.append(sale(session, 10, district="Wola", area=60, rooms=3))
    pending = sale(session, 11, state=AnalysisState.PENDING, lat=None, lon=None)
    for i, rent in enumerate([3000, 3400, 3500, 9000]):
        make_rental(session, i, rent=rent, district="Mokotów")
    make_rental(session, 20, precision=GeoPrecision.DISTRICT, district="Wola")
    make_rental(session, 21, active=False, last_seen_at=NOW - timedelta(days=200))
    props[0].listings[0].first_seen_at = NOW - timedelta(days=1)
    props[0].listings[0].price_history.append(
        PriceHistory(observed_at=NOW - timedelta(days=1), price=610_000)
    )
    props[0].listings[0].price_history.append(PriceHistory(observed_at=NOW, price=600_000))
    props[0].listings[0].price_history.append(
        PriceHistory(observed_at=NOW + timedelta(hours=1), price=590_000)
    )
    session.commit()
    recalc(session, cfg, now=NOW)
    return props, pending


def test_counts(session, cfg, data):
    s = stats(session, cfg, now=NOW + timedelta(hours=2))
    sale_ = s["sale"]
    assert (sale_["properties"], sale_["listings"], sale_["listings_active"]) == (7, 7, 7)
    assert sale_["analysis"] == {"pending": 1, "done": 6, "failed": 0}
    assert sale_["opportunities"] == 1 and sale_["analyzed_with_roi"] == 6
    assert sale_["no_location"] == 1 and sale_["new_24h"] == 7
    assert sale_["status"]["new"] == 7 and sale_["median_roi_pct"] is not None
    assert sale_["price_changes_7d"] == 2  # bez pierwszej ceny ogłoszenia
    rent = s["rent"]
    assert (rent["rentals"], rent["rentals_active"], rent["for_average"]) == (6, 5, 5)
    assert rent["precision"] == {"street": 4, "district": 1}
    assert rent["median_rent"] == 3500  # mediana z [3000, 3400, 3500, 3500, 9000]
    assert s["other"]["llm_results"] == 0 and s["files"]["db_bytes"] > 0


def test_districts(session, cfg, data):
    s = stats(session, cfg, now=NOW)
    by = {d["district"]: d for d in s["districts"]}
    assert by["Mokotów"]["sale"] == 6 and by["Mokotów"]["rentals"] == 4
    assert by["Mokotów"]["median_rent"] == 3450
    assert by["Wola"]["sale"] == 1 and by["Wola"]["rentals"] == 1
    assert by["Mokotów"]["median_price_m2"] == pytest.approx(12_010)
    assert s["districts"][0]["district"] == "Mokotów"  # najwięcej ofert pierwsze


def test_db_state_idle_busy(session, cfg):
    assert db_state(session, cfg)["state"] == "idle"
    run = jobs.start(session, cfg, JobKind.SCAN, pid=os.getpid())
    st = db_state(session, cfg)
    assert st["state"] == "busy" and st["running"][0]["id"] == run.id
    assert st["last_write"] is not None
    jobs.finish(session, run)
    assert db_state(session, cfg)["state"] == "idle"
    jobs.start(session, cfg, JobKind.ANALYZE, pid=DEAD)  # martwy proces — nie „aktualizowana”
    assert db_state(session, cfg)["state"] == "idle"


def test_last_runs(session, cfg):
    ok = jobs.start(session, cfg, JobKind.SCAN, pid=os.getpid())
    jobs.finish(session, ok)
    bad = jobs.start(session, cfg, JobKind.SCAN, pid=os.getpid())
    jobs.finish(session, bad, errors=["captcha"])
    [r] = stats(session, cfg)["runs"]
    assert r["id"] == bad.id and r["state"] == "failed" and r["errors"] == 1
    assert r["last_success"] == ok.finished_at.isoformat()


@pytest.fixture
def client(session, cfg, data):
    with TestClient(create_app(cfg, session_factory(engine_for(cfg)))) as c:
        yield c


def test_page_and_api(client, session, cfg):
    page = client.get("/stats").text
    for part in ["Statystyki bazy", "Baza w spoczynku", "Sprzedaż", "Najem", "Dzielnice",
                 "Mokotów", 'href="/stats"', 'hx-trigger="every 5s"']:  # fmt: skip
        assert part in page, part
    api = client.get("/api/v1/stats").json()
    assert api["sale"]["properties"] == 7 and api["db"]["state"] == "idle"
    jobs.start(session, cfg, JobKind.RUN, pid=os.getpid())
    frag = client.get("/stats/status").text
    assert "Baza aktualizowana" in frag and "run" in frag
