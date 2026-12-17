"""Strony i API E1.7: szczegóły, edycja, najem, przeliczanie, zadania (WEB-04/05/07, RENT-05)."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from realestate.db.models import Analysis, JobRun, JobState, Rental
from realestate.db.session import engine_for, session_factory
from realestate.services import jobs
from realestate.services.recalc import recalc
from realestate.web import create_app

from .test_edit_rentals import AdFetcher
from .test_matching import NOW, make_rental
from .test_recalc import sale
from .test_scan_rent import FakeGeocoder


@pytest.fixture
def prop(session, cfg):
    p = sale(session, 1)
    for i, rent in enumerate([3000, 3400, 3500, 9000]):
        make_rental(session, i, rent=rent)
    session.commit()
    recalc(session, cfg, now=NOW)
    return p


class Launcher:
    """Zamiast procesu CLI: zakłada przebieg jak `launch_background` (blokada, wyzwalacz web)."""

    def __init__(self):
        self.calls = []

    def __call__(self, session, cfg, kind, property_id=None):
        self.calls.append((kind.value, property_id))
        return jobs.start(session, cfg, kind, jobs.JobTrigger.WEB,
                          args=jobs.command_args(kind, property_id), pid=os.getpid())  # fmt: skip


@pytest.fixture
def launcher():
    return Launcher()


@pytest.fixture
def client(session, cfg, prop, launcher):
    app = create_app(cfg, session_factory(engine_for(cfg)))
    app.state.make_fetcher = lambda cfg: AdFetcher()
    app.state.make_geocoder = lambda cfg: FakeGeocoder()
    app.state.launch = launcher
    with TestClient(app) as c:
        yield c


def roi(session, p):
    session.expire_all()
    return session.scalar(select(Analysis).where(Analysis.property_id == p.id)).roi_pct


# --- WEB-04 --------------------------------------------------------------------------------


def test_detail_page(client, prop):
    r = client.get(f"/properties/{prop.id}")
    assert r.status_code == 200
    html = r.text
    for part in ["Opłacalność", "Inwestycja", "Cash-on-cash", "Oferty najmu (4)", "Wyklucz",
                 "Ignoruj wszędzie", "Dane (edycja)", "Ogłoszenia", "https://s/1"]:  # fmt: skip
        assert part in html, part
    assert client.get("/properties/999").status_code == 404


def test_api_detail(client, prop):
    d = client.get(f"/api/v1/properties/{prop.id}").json()
    assert d["property"]["id"] == prop.id and len(d["rentals"]) == 4
    assert d["analysis"]["monthly_rent"] == 3450
    assert {f["name"] for f in d["fields"]} >= {"renovation", "price", "monthly_rent_estimate"}


# --- WEB-05 --------------------------------------------------------------------------------


def test_edit_form_changes_roi(client, session, prop):
    """Akceptacja WEB-05: zmiana stanu remontu na ekranie zmienia ROI po przeliczeniu."""
    before = roi(session, prop)
    form = {"renovation": "full", "furnished": "", "street": "", "price": ""}
    r = client.post(f"/properties/{prop.id}/edit", data=form, follow_redirects=False)
    assert r.status_code == 303 and "Zapisano" in client.get(r.headers["location"]).text
    assert roi(session, prop) < before
    page = client.get(f"/properties/{prop.id}").text
    assert "ręcznie" in page and 'value="full" selected' in page


def test_edit_form_error(client, prop):
    r = client.post(f"/properties/{prop.id}/edit", data={"area_m2": "abc"})
    assert r.status_code == 422 and "niepoprawna wartość" in r.text


def test_api_overrides(client, session, prop):
    before = roi(session, prop)
    r = client.put(f"/api/v1/properties/{prop.id}/overrides/renovation", json={"value": "full"})
    assert r.status_code == 200 and r.json()["analysis"]["roi_pct"] < before
    r = client.delete(f"/api/v1/properties/{prop.id}/overrides/renovation")
    assert r.json()["analysis"]["roi_pct"] == pytest.approx(before)
    r = client.patch(
        f"/api/v1/properties/{prop.id}/overrides", json={"monthly_rent_estimate": 5000}
    )
    assert r.json()["analysis"]["monthly_rent"] == 5000 - 900  # − czynsz szacowany (CALC-02)
    bad = client.put(f"/api/v1/properties/{prop.id}/overrides/nieznane", json={"value": 1})
    assert bad.status_code == 422


def test_recalc_buttons(client, prop):
    r = client.post(f"/properties/{prop.id}/recalc", follow_redirects=False)
    assert r.status_code == 303 and "Przeliczono" in client.get(r.headers["location"]).text
    assert client.post(f"/api/v1/properties/{prop.id}/recalc").json()["analysis"]


# --- RENT-05 --------------------------------------------------------------------------------


def test_exclude_and_restore(client, session, prop):
    big = session.scalar(select(Rental).where(Rental.rent == 9000))
    client.post(f"/properties/{prop.id}/rentals/{big.id}/exclude", data={"excluded": "true"})
    d = client.get(f"/api/v1/properties/{prop.id}").json()
    assert d["analysis"]["monthly_rent"] == 3400
    assert next(x for x in d["rentals"] if x["rental_id"] == big.id)["excluded"]
    r = client.patch(f"/api/v1/properties/{prop.id}/rentals/{big.id}", json={"excluded": False})
    assert r.json()["analysis"]["monthly_rent"] == 3450
    assert client.patch(f"/api/v1/properties/{prop.id}/rentals/999",
                        json={"excluded": True}).status_code == 404  # fmt: skip


def test_ignore_globally(client, session, prop):
    small = session.scalar(select(Rental).where(Rental.rent == 3000))
    r = client.post(f"/rentals/{small.id}/ignore", data={"ignored": "true", "property_id": prop.id},
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and "ignorowana" in client.get(r.headers["location"]).text
    assert client.get(f"/api/v1/properties/{prop.id}").json()["analysis"]["rent_sample_size"] == 3
    r = client.patch(f"/api/v1/rentals/{small.id}", json={"ignored": False})
    assert r.json() == {"rental_id": small.id, "ignored": False, "recalculated": 1}
    d = client.get(f"/api/v1/properties/{prop.id}").json()
    assert d["analysis"]["rent_sample_size"] == 4  # przywrócona oferta znów dopasowana


def test_add_rental_by_link(client, prop):
    url = "https://www.otodom.pl/pl/oferta/miedzylesie-spokojna-okolica-ID4Eptf"
    r = client.post(f"/properties/{prop.id}/rentals", data={"url": url}, follow_redirects=False)
    assert "Dodano" in client.get(r.headers["location"]).text
    d = client.get(f"/api/v1/properties/{prop.id}").json()
    assert any(x["manual"] and x["portal_id"] == "68736377" for x in d["rentals"])
    r = client.post(f"/api/v1/properties/{prop.id}/rentals", json={"url": "https://x.pl/a"})
    assert r.status_code == 422


# --- WEB-07 / JOB-01 / JOB-02 ---------------------------------------------------------------


def test_jobs_panel_start_and_busy(client, session, launcher):
    r = client.post("/jobs", data={"kind": "recalc"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/jobs/")
    assert launcher.calls == [("recalc", None)]
    page = client.get(r.headers["location"]).text
    assert "recalc" in page and 'hx-trigger="every 2s"' in page  # trwa → odświeżanie
    # druga próba — „zadanie już trwa”
    r2 = client.post("/api/v1/jobs", json={"kind": "run"})
    assert r2.status_code == 409 and "już trwa" in r2.json()["detail"]
    r3 = client.post("/jobs", data={"kind": "run"}, follow_redirects=False)
    assert "error=" in r3.headers["location"]
    assert "już trwa" in client.get(r3.headers["location"]).text
    assert "disabled" in client.get("/jobs").text  # przyciski zablokowane


def test_job_status_fragment_and_history(client, session, cfg):
    run = jobs.start(session, cfg, jobs.JobKind.SCAN, jobs.JobTrigger.CRON)
    run.log = "ts=... msg=strona 1\n"
    jobs.finish(session, run, errors=["otodom: captcha"], summary={"scan": {"new": 3}})
    frag = client.get(f"/jobs/{run.id}/status").text
    assert "every 2s" not in frag and "captcha" in frag and "strona 1" in frag
    hist = client.get("/api/v1/jobs").json()
    assert hist[0]["id"] == run.id and hist[0]["state"] == "failed" and "log" not in hist[0]
    one = client.get(f"/api/v1/jobs/{run.id}").json()
    assert one["log"].startswith("ts=") and one["summary"] == {"scan": {"new": 3}}
    assert "captcha" in client.get("/jobs").text
    assert client.get("/api/v1/jobs/999").status_code == 404


def test_force_analyze_button(client, prop, launcher, session):
    r = client.post(f"/properties/{prop.id}/analyze", follow_redirects=False)
    assert r.status_code == 303 and launcher.calls == [("analyze", prop.id)]
    run = session.scalar(select(JobRun))
    assert run.args == ["analyze", "--property", str(prop.id), "--force"]
    assert run.state is JobState.RUNNING
    r = client.post(f"/api/v1/properties/{prop.id}/analyze")
    assert r.status_code == 409  # analiza już trwa


def test_unknown_job_kind(client):
    assert client.post("/api/v1/jobs", json={"kind": "xyz"}).status_code == 422


# --- E1.8: próba rabatu (CALC-09) --------------------------------------------------------


def test_comparables_section_and_actions(client, session, cfg, prop):
    others = [sale(session, i) for i in range(10, 16)]
    session.commit()
    recalc(session, cfg, now=NOW)
    html = client.get(f"/properties/{prop.id}").text
    assert 'id="comparables"' in html and 'href="#comparables">próba 6</a>' in html
    r = client.post(f"/properties/{prop.id}/comparables/{others[0].id}/exclude",
                    data={"excluded": "true"}, follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and r.headers["location"].endswith("#comparables")
    rows = client.get(f"/api/v1/properties/{prop.id}/comparables").json()
    assert [x["state"] for x in rows].count("excluded") == 1
    rows = client.patch(f"/api/v1/properties/{prop.id}/comparables/{others[0].id}",
                        json={"excluded": False}).json()  # fmt: skip
    assert "excluded" not in {x["state"] for x in rows} and len(rows) == 6
    r = client.post(f"/api/v1/properties/{prop.id}/comparables", json={"ref": str(prop.id)})
    assert r.status_code == 422
    r = client.post(f"/properties/{prop.id}/comparables", data={"ref": "abc"})
    assert "Nie dodano oferty" in r.text
    detail = client.get(f"/api/v1/properties/{prop.id}").json()
    assert len(detail["comparables"]) == 6


def test_formulas_on_detail_page_and_api(client, prop):
    html = client.get(f"/properties/{prop.id}").text
    assert 'class="formula">(50' in html and ">4 ofert najmu</a>" in html
    a = client.get(f"/api/v1/properties/{prop.id}").json()["analysis"]
    assert a["formulas"]["pcc_cost"].startswith("cena")


# --- E1.8: mapa (WEB-12) -------------------------------------------------------------------


def test_osm_link_and_map_page(client, session, cfg, prop):
    html = client.get(f"/properties/{prop.id}").text
    assert "https://www.openstreetmap.org/?mlat=52.200000&amp;mlon=21.000000#map=17/" in html
    assert f'href="/properties/{prop.id}/rentals/map"' in html
    page = client.get(f"/properties/{prop.id}/rentals/map")
    assert page.status_code == 200
    assert "/static/leaflet/leaflet.js" in page.text and 'id="map-data"' in page.text
    assert "tile.memomaps.de" not in page.text  # adresy kafelków w map-core.js
    assert client.get("/static/rental-map.js").status_code == 200
    assert client.get("/static/leaflet/images/marker-icon.png").status_code == 200


def test_map_api_link_unlink(client, session, cfg, prop):
    far = make_rental(session, 50, dist=2500, rent=5000)
    session.commit()
    m = client.get(f"/api/v1/properties/{prop.id}/rental-map").json()
    st = {x["id"]: x["state"] for x in m["rentals"]}
    assert st[far.id] == "fits"
    m = client.post(f"/api/v1/properties/{prop.id}/rentals/link",
                    json={"rental_ids": [far.id]}).json()  # fmt: skip
    assert {x["id"]: x["state"] for x in m["rentals"]}[far.id] == "compared"
    assert m["analysis"]["rent_sample_size"] == 5
    m = client.delete(f"/api/v1/properties/{prop.id}/rentals/{far.id}").json()
    assert {x["id"]: x["state"] for x in m["rentals"]}[far.id] == "fits"
    r = client.post(f"/properties/{prop.id}/rentals/link", data={"rental_ids": [str(far.id)]},
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and "/rentals/map?msg=" in r.headers["location"]
    r = client.post(f"/properties/{prop.id}/rentals/{far.id}/unlink", follow_redirects=False)
    assert r.status_code == 303
    assert client.post(f"/api/v1/properties/{prop.id}/rentals/link",
                       json={"rental_ids": [9999]}).status_code == 404  # fmt: skip


def test_map_without_location(client, session, cfg):
    p = sale(session, 77, lat=None, lon=None)
    session.commit()
    html = client.get(f"/properties/{p.id}").text
    assert 'button" class="btn-map" disabled' in html  # mapy najmu i próby — wyłączone
    # GEO-03: mapę okolicy można otworzyć, by wskazać lokalizację
    assert f'href="/properties/{p.id}/map"> ' in html or f'href="/properties/{p.id}/map">' in html
    r = client.get(f"/properties/{p.id}/rentals/map", follow_redirects=False)
    assert r.status_code == 303
    assert client.get(f"/api/v1/properties/{p.id}/rental-map").status_code == 409
    m = client.get(f"/api/v1/properties/{p.id}/area-map").json()
    assert m["location"]["located"] is False and m["poi_radius_m"] is None
    assert client.get(f"/api/v1/properties/{p.id}/sale-map").status_code == 409


# --- E1.9: edycja — wartość bieżąca, pola wypełnione (WEB-05) ------------------------------


def _form_values(html: str) -> dict[str, str]:
    import re

    vals = dict(re.findall(r'<input id="f-\w+" name="(\w+)" value="([^"]*)"', html))
    for name, body in re.findall(r'<select id="f-\w+" name="(\w+)">(.*?)</select>', html, re.S):
        sel = re.search(r'<option value="([^"]*)" selected>', body)
        vals[name] = sel.group(1) if sel else ""
    return vals


def test_edit_form_prefilled_and_unchanged_submit(client, session, prop):
    html = client.get(f"/properties/{prop.id}").text
    assert "<th>Wartość bieżąca</th><th>Zmień na</th>" in html
    vals = _form_values(html)
    assert vals["area_m2"] == "50" and vals["renovation"] == "partial"
    assert vals["lat"] == "52.2" and vals["furnished"] == "false" and vals["price"] == "600000"
    r = client.post(f"/properties/{prop.id}/edit", data=vals, follow_redirects=False)
    assert "Bez+zmian" in r.headers["location"]
    session.expire_all()
    assert prop.overrides == []


def test_edit_change_then_back_to_source_clears_override(client, session, prop):
    vals = _form_values(client.get(f"/properties/{prop.id}").text)
    client.post(f"/properties/{prop.id}/edit", data={**vals, "area_m2": "55,5"})
    session.expire_all()
    assert [o.field for o in prop.overrides] == ["area_m2"]
    html = client.get(f"/properties/{prop.id}").text
    assert "ze skanu/LLM: 50" in html and 'name="area_m2" value="55.5"' in html
    vals = _form_values(html)
    client.post(f"/properties/{prop.id}/edit", data={**vals, "area_m2": "50"})
    session.expire_all()
    assert prop.overrides == []


# --- E1.9: mapy okolicy i próby rabatu, przyciski, link do najmu (WEB-04/12/14/15) -------


def test_map_buttons_and_rentals_link(client, prop):
    html = client.get(f"/properties/{prop.id}").text
    for href in ("map", "rentals/map", "comparables/map"):
        assert (
            f'<a class="button btn-map" href="/properties/{prop.id}/{href}"><svg class="map-icon"'
            in html
        )
    assert 'id="rentals"' in html and '<a href="#rentals">4 ofert najmu</a>' in html


def test_area_map_page_and_api(client, prop, cfg):
    page = client.get(f"/properties/{prop.id}/map")
    assert page.status_code == 200 and "/static/area-map.js" in page.text
    m = client.get(f"/api/v1/properties/{prop.id}/area-map").json()
    assert m["poi_radius_m"] == cfg.map.poi_radius_m == 1000 and m["rings_m"] == [500, 1000]
    assert m["property"]["lat"] == 52.2
    assert client.get("/static/map-core.js").status_code == 200


def test_sale_map_add_and_remove(client, session, cfg, prop):
    from realestate.db.models import Market

    others = [sale(session, i) for i in range(20, 26)]
    prim = sale(session, 30, market=Market.PRIMARY)
    far = sale(session, 31, district="Wola", lat=53.0)  # poza promieniem i poza próbą
    session.commit()
    recalc(session, cfg, now=NOW)
    page = client.get(f"/properties/{prop.id}/comparables/map")
    assert page.status_code == 200 and "/static/sale-map.js" in page.text
    m = client.get(f"/api/v1/properties/{prop.id}/sale-map").json()
    st = {x["id"]: x["state"] for x in m["offers"]}
    assert all(st[o.id] == "sample" for o in others) and st[prim.id] == "other"
    assert far.id not in st and prop.id not in st
    assert m["analysis"]["offers_sample_size"] == 6
    client.patch(
        f"/api/v1/properties/{prop.id}/comparables/{others[0].id}", json={"excluded": True}
    )
    m = client.get(f"/api/v1/properties/{prop.id}/sale-map").json()
    st = {x["id"]: x["state"] for x in m["offers"]}
    assert st[others[0].id] == "excluded" and m["analysis"]["offers_sample_size"] == 5
    client.post(f"/api/v1/properties/{prop.id}/comparables", json={"ref": str(prim.id)})
    m = client.get(f"/api/v1/properties/{prop.id}/sale-map").json()
    x = next(o for o in m["offers"] if o["id"] == prim.id)
    assert x["state"] == "sample" and x["manual"]


def test_detail_marks_estimated_publication_date(client, prop, session):
    lst = prop.listings[0]
    lst.published_at, lst.published_at_estimated = NOW, True  # SCAN-02 (Adresowo)
    session.commit()
    html = client.get(f"/properties/{prop.id}").text
    assert "Dodane" in html and f"≈ {NOW.date().isoformat()}" in html
