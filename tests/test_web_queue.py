"""Kolejka LLM na stronie i w API, panel analizy (WEB-11, LLM-06, WEB-07)."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from realestate.db.models import AnalysisState
from realestate.db.session import engine_for, session_factory
from realestate.services import jobs, llm_queue
from realestate.web import create_app

from .test_analyze import add_property


class Launcher:
    def __init__(self):
        self.calls = []

    def __call__(self, session, cfg, kind, property_id=None, extra_args=()):
        self.calls.append((kind.value, property_id, list(extra_args)))
        args = jobs.command_args(kind, property_id, extra_args)
        return jobs.start(session, cfg, kind, jobs.JobTrigger.WEB, args=args, pid=os.getpid())


@pytest.fixture
def props(session):
    ps = [add_property(session, i) for i in range(1, 6)]
    ps[4].analysis_state = AnalysisState.DONE
    ps[3].district = "Wola"
    session.commit()
    return ps


@pytest.fixture
def launcher():
    return Launcher()


@pytest.fixture
def client(session, cfg, props, launcher):
    app = create_app(cfg, session_factory(engine_for(cfg)))
    app.state.launch = launcher
    with TestClient(app) as c:
        yield c


def queued(session):
    session.expire_all()
    return set(llm_queue.queued_ids(session))


def test_list_has_checkboxes_and_bar(client, props):
    html = client.get("/properties?active=true").text
    assert f'name="ids" value="{props[0].id}" form="queue-form"' in html
    for part in ["Dodaj zaznaczone", "Dodaj całą stronę (5)", "Dodaj wszystkie wyniki (5)",
                 "Analizuj kolejkę teraz (0)", "także już przeanalizowane"]:  # fmt: skip
        assert part in html, part


def test_add_selected_skips_analyzed_and_flash(client, session, props):
    ids = [props[0].id, props[4].id]
    r = client.post("/queue", data={"action": "selected", "ids": ids, "query": "active=true"},
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and r.headers["location"] == "/properties?active=true"
    assert queued(session) == {props[0].id}
    page = client.get(r.headers["location"]).text
    assert "Dodano do kolejki LLM: 1, pominięto już przeanalizowane: 1. W kolejce: 1." in page
    assert "w kolejce LLM" in page and "Analizuj kolejkę teraz (1)" in page
    assert "Dodano do kolejki" not in client.get("/properties?active=true").text  # jednorazowy


def test_add_page_and_all_results(client, session, props):
    client.post("/queue", data={"action": "page", "page_ids": [props[1].id, props[2].id]})
    assert queued(session) == {props[1].id, props[2].id}
    client.post("/queue", data={"action": "all", "query": "districts=Wola&active=true"})
    assert props[3].id in queued(session)
    client.post(
        "/queue", data={"action": "all", "query": "active=true", "include_analyzed": "true"}
    )
    assert queued(session) == {p.id for p in props}
    client.post("/queue", data={"action": "remove", "ids": [props[0].id]})
    assert props[0].id not in queued(session)
    r = client.post("/queue", data={"action": "selected"}, follow_redirects=False)
    assert "Nie zaznaczono" in client.get(r.headers["location"]).text


def test_api_queue(client, session, props):
    r = client.post(
        "/api/v1/llm-queue", json={"ids": [props[0].id], "criteria": {"districts": ["Wola"]}}
    )
    assert r.json()["added"] == 2 and r.json()["queued_total"] == 2
    assert client.get("/api/v1/llm-queue").json() == {"count": 2, "ids": [props[0].id, props[3].id]}
    assert client.request("DELETE", "/api/v1/llm-queue", json={"ids": None}).json()["removed"] == 2
    bad = client.post("/api/v1/llm-queue", json={"criteria": {"nieznane": 1}})
    assert bad.status_code == 422


def test_jobs_panel_analyze_form(client, launcher):
    html = client.get("/jobs").text
    assert 'type="datetime-local" name="since"' in html and 'step="3600"' in html
    assert "tylko kolejka" in html and "także już przeanalizowane" in html
    r = client.post("/jobs", data={"kind": "analyze", "since": "2026-12-14T11:00",
                                   "include_analyzed": "true"}, follow_redirects=False)  # fmt: skip
    assert r.status_code == 303
    # checkbox „analizuj rzut” niezaznaczony → --no-floorplan (LLM-08)
    expected = ["--no-floorplan", "--since", "2026-12-14T11:00", "--include-analyzed"]
    assert launcher.calls[-1] == ("analyze", None, expected)


def test_jobs_queue_only_and_api_validation(client, session, cfg, launcher):
    client.post("/jobs", data={"kind": "analyze", "queue_only": "true"})
    assert launcher.calls[-1] == ("analyze", None, ["--no-floorplan", "--queue-only"])
    run = session.scalar(jobs.select(jobs.JobRun).order_by(jobs.JobRun.id.desc()))
    jobs.finish(session, run)
    r = client.post("/api/v1/jobs", json={"kind": "analyze", "since": "wczoraj"})
    assert r.status_code == 422
    r = client.post("/api/v1/jobs", json={"kind": "analyze", "since": "2026-12-14T09:00"})
    assert r.status_code == 202 and r.json()["args"] == ["analyze", "--since", "2026-12-14T09:00"]
