"""WWW i API próby RCN (RCN-04, RCN-05, WEB-01/02, WEB-07, API-01)."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from realestate.db.session import engine_for, session_factory
from realestate.services.recalc import recalc
from realestate.web import create_app

from .test_matching import NOW
from .test_rcn_match import tx
from .test_recalc import sale
from .test_web_detail import Launcher


@pytest.fixture
def data(session, cfg):
    cfg.rcn.months = 600  # transakcje testowe z 2026-06 — niezależnie od daty uruchomienia
    p = sale(session, 1, price=500_000)  # 10 000 zł/m²
    for i in range(5):
        tx(session, i, m2=12_000, dist=100 + 50 * i)
    far = tx(session, 50, dist=1800, m2=11_000, area=120)  # nie pasuje metrażem
    other = sale(session, 2, lat=None, lon=None)
    session.commit()
    recalc(session, cfg, now=NOW)
    return {"p": p, "far": far, "other": other}


@pytest.fixture
def launcher():
    return Launcher()


@pytest.fixture
def client(session, cfg, data, launcher):
    app = create_app(cfg, session_factory(engine_for(cfg)))
    app.state.launch = launcher
    with TestClient(app) as c:
        yield c


def test_detail_section_and_api(client, data):
    pid = data["p"].id
    html = client.get(f"/properties/{pid}").text
    assert 'id="rcn"' in html and "Transakcje RCN (5)" in html and "mediana 12" in html
    assert f"/properties/{pid}/rcn/map" in html and "opóźnienie kilku miesięcy" in html
    assert "Rabat vs RCN" in html and "okazja" in html
    d = client.get(f"/api/v1/properties/{pid}").json()
    assert d["rcn"]["sample_size"] == 5 and d["rcn"]["median_m2"] == 12_000
    assert d["analysis"]["is_opportunity_rcn"] is True
    assert "discount_vs_rcn_pct" in d["analysis"]["formulas"]
    j = client.get(f"/api/v1/properties/{pid}/rcn").json()
    assert len(j["transactions"]) == 5 and j["transactions"][0]["state"] == "auto"


def test_api_exclude_add_remove(client, data):
    pid = data["p"].id
    base = f"/api/v1/properties/{pid}/rcn"
    j = client.patch(f"{base}/t0", json={"excluded": True}).json()
    assert j["sample_size"] == 4 and j["discount_pct"] is None  # za mało transakcji
    j = client.post(base, json={"rcn_ids": ["t50"]}).json()
    assert j["sample_size"] == 5 and j["median_m2"] == 12_000
    assert {x["rcn_id"]: x["state"] for x in j["transactions"]}["t50"] == "manual"
    j = client.delete(f"{base}/t50").json()
    assert "t50" not in {x["rcn_id"] for x in j["transactions"]}
    assert client.post(base, json={"rcn_ids": ["nie-ma"]}).status_code == 422
    assert client.patch(f"{base}/nie-ma", json={"excluded": True}).status_code == 404
    assert client.delete(f"{base}/nie-ma").status_code == 404


def test_pages_actions_redirect(client, data):
    pid = data["p"].id
    r = client.post(f"/properties/{pid}/rcn/t1/exclude", data={"excluded": "true"},
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and r.headers["location"].endswith("#rcn")
    r = client.post(f"/properties/{pid}/rcn", data={"rcn_ids": "t50, t1", "back": "map"},
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and "/rcn/map?" in r.headers["location"]
    j = client.get(f"/api/v1/properties/{pid}/rcn").json()
    states = {x["rcn_id"]: x["state"] for x in j["transactions"]}
    assert states["t50"] == "manual" and states["t1"] == "manual"
    r = client.post(f"/properties/{pid}/rcn/t50/remove", follow_redirects=False)
    assert r.status_code == 303
    r = client.post(f"/properties/{pid}/rcn", data={"rcn_ids": "zle"}, follow_redirects=False)
    assert "Nie+dodano" in r.headers["location"] or "Nie%20dodano" in r.headers["location"]


def test_map_page_and_api(client, data):
    pid = data["p"].id
    m = client.get(f"/api/v1/properties/{pid}/rcn-map").json()
    assert m["max_radius_m"] == 2000 and m["rings_m"] == [500, 1000]
    states = {x["rcn_id"]: (x["state"], x["reason"]) for x in m["transactions"]}
    assert states["t0"] == ("sample", None) and states["t50"] == ("other", "metraż")
    assert m["counts"]["sample"] == 5 and m["analysis"]["rcn_median_m2"] == 12_000
    html = client.get(f"/properties/{pid}/rcn/map").text
    assert 'id="map-data"' in html and "rcn-map.js" in html and "Dodaj zaznaczone" in html
    # bez lokalizacji: API 409, strona wraca do szczegółów
    oid = data["other"].id
    assert client.get(f"/api/v1/properties/{oid}/rcn-map").status_code == 409
    r = client.get(f"/properties/{oid}/rcn/map", follow_redirects=False)
    assert r.status_code == 303


def test_list_columns_and_filters(client, data):
    html = client.get("/properties?statuses=new&active=").text
    assert "Rabat RCN" in html and 'name="opportunity_sources"' in html
    assert "okazja: RCN" in html
    api = client.get("/api/v1/properties", params={"opportunity_sources": ["rcn"],
                                                   "active": ""}).json()  # fmt: skip
    assert [x["id"] for x in api["items"]] == [data["p"].id]
    assert api["items"][0]["opportunity_sources"] == ["rcn"]
    api = client.get("/api/v1/properties", params={"opportunity_sources": ["offers"]}).json()
    assert api["total"] == 0
    api = client.get("/api/v1/properties", params={"discount_rcn_min": 15, "active": ""}).json()
    assert api["total"] == 1
    api = client.get("/api/v1/properties", params={"sort": "discount_rcn_pct"}).json()
    assert api["items"][0]["discount_rcn_pct"] == pytest.approx(100 / 6)


def test_jobs_button_launches_rcn_sync(client, launcher):
    html = client.get("/jobs").text
    assert 'value="rcn-sync"' in html and "Synchronizacja RCN" in html
    r = client.post("/jobs", data={"kind": "rcn-sync"}, follow_redirects=False)
    assert r.status_code == 303 and launcher.calls == [("rcn-sync", None)]
    from realestate.db.models import JobKind
    from realestate.services.jobs import command_args

    assert command_args(JobKind.RCN_SYNC) == ["rcn-sync"]


def test_every_rcn_page_action_has_api_endpoint(client):
    """API-01: akcje stron RCN mają odpowiedniki w /api/v1 (te same usługi)."""
    page_to_api = {
        ("GET", "/properties/{property_id}/rcn/map"):
            ("get", "/api/v1/properties/{property_id}/rcn-map"),
        ("POST", "/properties/{property_id}/rcn"): ("post", "/api/v1/properties/{property_id}/rcn"),
        ("POST", "/properties/{property_id}/rcn/{rcn_id}/exclude"):
            ("patch", "/api/v1/properties/{property_id}/rcn/{rcn_id}"),
        ("POST", "/properties/{property_id}/rcn/{rcn_id}/remove"):
            ("delete", "/api/v1/properties/{property_id}/rcn/{rcn_id}"),
    }  # fmt: skip
    from realestate.web.pages_rcn import router

    routes = {(m, r.path) for r in router.routes for m in r.methods if m != "HEAD"}
    assert routes == set(page_to_api)
    paths = client.get("/openapi.json").json()["paths"]
    for method, path in page_to_api.values():
        assert method in paths[path], (method, path)


def test_real_style_ids_in_urls(client, session, data):
    """ID transakcji z RCN (dwukropki, kropki) działają w ścieżkach."""
    t = tx(session, 99, m2=12_500)
    t.id = "5346:618dc76c-8445:146505_8.0715.1029_BUD.1_LOK"
    session.commit()
    pid = data["p"].id
    j = client.post(f"/api/v1/properties/{pid}/rcn", json={"rcn_ids": [t.id]}).json()
    assert t.id in {x["rcn_id"] for x in j["transactions"]}
    r = client.patch(f"/api/v1/properties/{pid}/rcn/{quote(t.id, safe='')}",
                     json={"excluded": True})  # fmt: skip
    assert r.status_code == 200
    html = client.get(f"/properties/{pid}").text
    assert quote(t.id, safe="") in html or t.id in html
