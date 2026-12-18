"""Strona listy i API /api/v1 (WEB-01..03, API-01) — TestClient, bez sieci."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from realestate.db.models import PropertyStatus
from realestate.db.session import engine_for, session_factory
from realestate.web import create_app

from .test_listing_query import data  # noqa: F401 — fikstura z danymi


@pytest.fixture
def client(session, cfg, data):  # noqa: F811
    app = create_app(cfg, session_factory(engine_for(cfg)))
    with TestClient(app) as c:
        yield c


# --- strona -------------------------------------------------------------------------


def test_root_redirects(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/properties"


def test_list_page(client, data):  # noqa: F811
    r = client.get("/properties?active=true")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    html = r.text
    assert "Znaleziono: <strong>7</strong>" in html
    assert "okazja" in html and "/static/htmx.min.js" in html
    assert f'href="/properties/{data["cheap"].id}"' in html
    assert "https://s/9" in html  # link do ogłoszenia
    assert "600 000" in html  # format zł


def test_filter_from_form(client):
    r = client.get("/properties", params={"districts": "Wola", "price_min": "", "active": "true"})
    assert "Znaleziono: <strong>1</strong>" in r.text


def test_sort_links_and_pagination(client):
    r = client.get("/properties", params={"sort": "price", "order": "asc", "page_size": 3})
    assert r.status_code == 200 and "strona 1 z 3" in r.text
    # klik w nagłówek sortowanej kolumny odwraca kierunek (desc — domyślny, pomijany w adresie)
    assert 'href="/properties?sort=price&amp;page_size=3"' in r.text


def test_last_criteria_remembered(client):
    client.get("/properties", params={"districts": "Wola"})
    r = client.get("/properties", follow_redirects=False)
    assert r.status_code == 307 and "districts=Wola" in r.headers["location"]


def test_bad_filter_value(client):
    assert client.get("/properties", params={"price_min": "abc"}).status_code == 422


def test_unknown_profile_shows_error(client):
    r = client.get("/properties", params={"profile": "nie-ma"})
    assert r.status_code == 200 and "Nieznany profil" in r.text


def test_change_status_htmx_and_form(client, session, data):  # noqa: F811
    pid = data["wola"].id
    r = client.post(f"/properties/{pid}/status", data={"status": "watched"},
                    headers={"HX-Request": "true"})  # fmt: skip
    assert r.status_code == 200 and 'value="watched" selected' in r.text and "✓" in r.text
    r = client.post(f"/properties/{pid}/status", data={"status": "rejected"},
                    headers={"referer": "/properties?x=1"}, follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and r.headers["location"] == "/properties?x=1"
    session.expire_all()
    assert data["wola"].status is PropertyStatus.REJECTED
    # odrzucona znika z domyślnej listy (DATA-05)
    assert "Znaleziono: <strong>6</strong>" in client.get("/properties?active=true").text
    assert client.post("/properties/999/status", data={"status": "new"}).status_code == 404


def test_change_notes(client, session, data):  # noqa: F811
    pid = data["m0"].id
    r = client.post(f"/properties/{pid}/notes", data={"notes": " zadzwonić "},
                    headers={"HX-Request": "true"})  # fmt: skip
    assert "zapisano" in r.text
    session.expire_all()
    assert data["m0"].notes == "zadzwonić"


def test_save_load_delete_criteria_pages(client, cfg):
    form = {"name": "Wola tanie", "query": "districts=Wola&price_max=800000"}
    r = client.post("/criteria", data=form, follow_redirects=False)
    assert r.status_code == 303
    assert (cfg.criteria_dir / "wola-tanie.yaml").is_file()
    assert "wola-tanie" in client.get("/properties?active=true").text
    r = client.get("/criteria/wola-tanie", follow_redirects=False)
    assert "districts=Wola" in r.headers["location"] and "price_max=800000" in r.headers["location"]
    assert "Znaleziono: <strong>1</strong>" in client.get(r.headers["location"]).text
    client.post("/criteria/wola-tanie/delete")
    assert not (cfg.criteria_dir / "wola-tanie.yaml").exists()
    assert client.get("/criteria/wola-tanie").status_code == 404


def test_static_htmx(client):
    r = client.get("/static/htmx.min.js")
    assert r.status_code == 200 and "htmx" in r.text[:200]


# --- API ------------------------------------------------------------------------------


def test_api_list(client, data):  # noqa: F811
    r = client.get("/api/v1/properties", params={"districts": ["Mokotów"], "sort": "price",
                                                 "order": "asc"})  # fmt: skip
    body = r.json()
    assert r.status_code == 200 and body["total"] == 5
    assert body["items"][0]["id"] == data["cheap"].id and body["items"][0]["price"] == 500_000
    assert {"roi_pct", "flags", "url", "discount_pct"} <= body["items"][0].keys()
    assert client.get("/api/v1/properties", params={"flags": "nie-ma"}).status_code == 422


def test_api_patch(client, data):  # noqa: F811
    pid = data["m1"].id
    r = client.patch(f"/api/v1/properties/{pid}", json={"status": "contact", "notes": "x"})
    assert r.status_code == 200 and r.json()["status"] == "contact" and r.json()["notes"] == "x"
    assert client.patch(f"/api/v1/properties/{pid}", json={"price": 1}).status_code == 422
    assert client.patch("/api/v1/properties/999", json={"notes": "x"}).status_code == 404


def test_api_criteria(client):
    body = {"filters": {"districts": ["Wola"]}, "sort": "price", "order": "asc"}
    r = client.put("/api/v1/criteria/wola", json=body)
    assert r.status_code == 200 and r.json()["filters"] == {"districts": ["Wola"]}
    assert client.get("/api/v1/criteria").json() == ["wola"]
    assert client.get("/api/v1/criteria/wola").json()["sort"] == "price"
    bad = client.put("/api/v1/criteria/zle", json={"filters": {"nieznane": 1}})
    assert bad.status_code == 422
    assert client.delete("/api/v1/criteria/wola").status_code == 204
    assert client.delete("/api/v1/criteria/wola").status_code == 404


def test_api_meta_and_openapi(client):
    meta = client.get("/api/v1/meta").json()
    assert "Mokotów" in meta["districts"] and "rejected" in meta["statuses"]
    assert "opportunity" in meta["flags"] and "roi_pct" in meta["sort_keys"]
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/v1/properties" in paths and "/properties" not in paths  # strony poza schematem


def test_every_page_action_has_api_endpoint(client):
    """GEN-01 / API-01: akcje strony mają odpowiedniki w /api/v1 (te same usługi)."""
    page_to_api = {
        ("GET", "/properties"): ("get", "/api/v1/properties"),
        ("POST", "/properties/{property_id}/status"): ("patch", "/api/v1/properties/{property_id}"),
        ("POST", "/properties/{property_id}/notes"): ("patch", "/api/v1/properties/{property_id}"),
        ("POST", "/criteria"): ("put", "/api/v1/criteria/{name}"),
        ("GET", "/criteria/{name}"): ("get", "/api/v1/criteria/{name}"),
        ("POST", "/criteria/{name}/delete"): ("delete", "/api/v1/criteria/{name}"),
        # E1.7
        ("GET", "/properties/{property_id}"): ("get", "/api/v1/properties/{property_id}"),
        ("POST", "/properties/{property_id}/edit"):
            ("patch", "/api/v1/properties/{property_id}/overrides"),
        ("POST", "/properties/{property_id}/recalc"):
            ("post", "/api/v1/properties/{property_id}/recalc"),
        ("POST", "/properties/{property_id}/analyze"):
            ("post", "/api/v1/properties/{property_id}/analyze"),
        ("POST", "/properties/{property_id}/rentals"):
            ("post", "/api/v1/properties/{property_id}/rentals"),
        ("POST", "/properties/{property_id}/rentals/{rental_id}/exclude"):
            ("patch", "/api/v1/properties/{property_id}/rentals/{rental_id}"),
        ("POST", "/rentals/{rental_id}/ignore"): ("patch", "/api/v1/rentals/{rental_id}"),
        ("GET", "/jobs"): ("get", "/api/v1/jobs"),
        ("POST", "/jobs"): ("post", "/api/v1/jobs"),
        ("GET", "/jobs/{job_id}"): ("get", "/api/v1/jobs/{job_id}"),
        ("GET", "/jobs/{job_id}/status"): ("get", "/api/v1/jobs/{job_id}"),
        ("POST", "/jobs/{job_id}/cancel"): ("post", "/api/v1/jobs/{job_id}/cancel"),
        ("GET", "/stats"): ("get", "/api/v1/stats"),
        ("POST", "/queue"): ("post", "/api/v1/llm-queue"),
        ("GET", "/stats/status"): ("get", "/api/v1/stats"),
        ("POST", "/settings/loan"): ("put", "/api/v1/settings/loan"),  # WEB-22
        # E1.9
        ("GET", "/properties/{property_id}/map"):
            ("get", "/api/v1/properties/{property_id}/area-map"),
        # E1.11
        ("POST", "/properties/{property_id}/location"):
            ("put", "/api/v1/properties/{property_id}/location"),
        ("POST", "/properties/{property_id}/location/restore"):
            ("delete", "/api/v1/properties/{property_id}/location"),
        ("GET", "/properties/{property_id}/comparables/map"):
            ("get", "/api/v1/properties/{property_id}/sale-map"),
        # E1.8
        ("GET", "/properties/{property_id}/rentals/map"):
            ("get", "/api/v1/properties/{property_id}/rental-map"),
        ("POST", "/properties/{property_id}/rentals/link"):
            ("post", "/api/v1/properties/{property_id}/rentals/link"),
        ("POST", "/properties/{property_id}/rentals/{rental_id}/unlink"):
            ("delete", "/api/v1/properties/{property_id}/rentals/{rental_id}"),
        ("POST", "/properties/{property_id}/comparables"):
            ("post", "/api/v1/properties/{property_id}/comparables"),
        ("POST", "/properties/{property_id}/comparables/{other_id}/exclude"):
            ("patch", "/api/v1/properties/{property_id}/comparables/{other_id}"),
        ("POST", "/properties/{property_id}/comparables/{other_id}/remove"):
            ("delete", "/api/v1/properties/{property_id}/comparables/{other_id}"),
    }  # fmt: skip
    from realestate.web.pages import router as pages_router

    page_routes = {(m, r.path) for r in pages_router.routes for m in r.methods if m != "HEAD"}
    assert page_routes == set(page_to_api)
    paths = client.get("/openapi.json").json()["paths"]
    for method, path in page_to_api.values():
        assert method in paths[path], (method, path)


def test_market_filter_in_form_and_api(client):
    html = client.get("/properties?markets=primary&statuses=new").text
    assert 'name="markets"' in html and '<option value="primary" selected>' in html
    r = client.get("/api/v1/properties", params={"markets": ["primary"]})
    assert r.status_code == 200
    assert client.get("/api/v1/properties", params={"markets": "x"}).status_code == 422


def test_share_auction_filters_in_form(client):
    html = client.get("/properties?share=partial&auction=true&statuses=new").text
    assert '<option value="partial" selected>' in html and '<option value="true" selected>' in html


def test_sort_levels_form_and_headers(client):
    """WEB-02: wybór 2. i 3. poziomu w formularzu i znacznik poziomu w nagłówku."""
    r = client.get(
        "/properties",
        params={"sort": "status", "order": "asc", "sort2": "price", "order2": "desc", "sort3": ""},
    )
    assert r.status_code == 200
    html = r.text
    assert 'name="sort2"' in html and 'name="sort3"' in html
    assert '<option value="price" selected>' in html
    assert 'class="sorted desc" data-level="2"' in html
    # klik w nagłówek zmienia pierwszy poziom, dalsze zostają
    assert "sort=area_m2&amp;sort2=price&amp;order2=desc" in html


def test_sort_levels_api_and_criteria_file(client):
    api = client.get(
        "/api/v1/properties",
        params={"sort": "district", "order": "asc", "sort2": "price", "order2": "desc"},
    ).json()
    keys = [(x["district"] or "~", -(x["price"] or 0)) for x in api["items"]]
    assert keys == sorted(keys)
    assert client.get("/api/v1/properties", params={"sort2": "nope"}).status_code == 422
    body = {"filters": {}, "sort": "status", "order": "asc", "sort2": "price", "order2": "desc"}
    assert client.put("/api/v1/criteria/multi", json=body).status_code == 200
    saved = client.get("/api/v1/criteria/multi").json()
    assert (saved["sort2"], saved["order2"]) == ("price", "desc") and "sort3" not in saved
