"""Lokalizacja poprawiana na mapie (GEO-03, WEB-16) — bez sieci."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from realestate.db.models import Analysis
from realestate.services import location
from realestate.services.properties import effective_value, has_override
from realestate.services.recalc import recalc

from .test_matching import NOW, make_rental
from .test_recalc import sale
from .test_web_detail import client, launcher, prop  # noqa: F401 — fikstury


def _analysis(session, p):
    session.expire_all()
    return session.scalar(select(Analysis).where(Analysis.property_id == p.id))


def test_set_and_restore_location_recalcs(session, cfg):
    p = sale(session, 1)
    for i, rent in enumerate([3000, 3400, 3500]):
        make_rental(session, i, rent=rent)
    session.commit()
    recalc(session, cfg, now=NOW)
    assert _analysis(session, p).rent_sample_size == 3
    orig = (p.lat, p.lon)
    # przesunięcie ok. 5 km na północ — poza promieniem dopasowania najmu
    location.set_location(session, cfg, p, p.lat + 0.045, p.lon, now=NOW)
    assert location.is_manual(p) and p.geocoded_at == NOW
    assert effective_value(p, "lat") == pytest.approx(orig[0] + 0.045)
    assert (p.lat, p.lon) == orig  # kolumny geokodowania bez zmian
    assert _analysis(session, p).rent_sample_size == 0
    location.restore_location(session, cfg, p, now=NOW)
    assert not has_override(p, "lat") and not has_override(p, "lon")
    assert effective_value(p, "lat") == orig[0]
    assert _analysis(session, p).rent_sample_size == 3


def test_outside_area_rejected(session, cfg):
    p = sale(session, 1)
    session.commit()
    with pytest.raises(location.LocationError):
        location.set_location(session, cfg, p, 21.01, 52.23)  # zamienione lat/lon
    assert not has_override(p, "lat")


def test_detail_button_and_map_page(client, prop):  # noqa: F811
    html = client.get(f"/properties/{prop.id}").text
    assert "Pokaż lokalizację lub zmień na mapie" in html
    page = client.get(f"/properties/{prop.id}/map").text
    assert "Zapisz lokalizację" in page and "z geokodowania" in page
    assert "Przywróć z geokodowania" not in page


def test_page_set_and_restore(client, session, prop):  # noqa: F811
    lat, lon = prop.lat + 0.001, prop.lon - 0.001
    r = client.post(f"/properties/{prop.id}/location", data={"lat": f"{lat}", "lon": f"{lon}"})
    assert r.status_code == 200 and "Zapisano lokalizację ręczną" in r.text
    assert "Przywróć z geokodowania" in r.text and "ręczna" in r.text
    session.expire_all()
    assert effective_value(prop, "lat") == pytest.approx(lat)
    r = client.post(f"/properties/{prop.id}/location/restore")
    assert "Przywrócono lokalizację" in r.text and "Przywróć z geokodowania" not in r.text
    r = client.post(f"/properties/{prop.id}/location", data={"lat": "10", "lon": "10"})
    assert "poza obszarem" in r.text


def test_api_location(client, session, prop):  # noqa: F811
    url = f"/api/v1/properties/{prop.id}/location"
    m = client.put(url, json={"lat": 52.2, "lon": 21.0}).json()
    assert m["location"]["manual"] is True and m["property"]["precision"] == "manual"
    assert m["property"]["lat"] == 52.2
    assert client.put(url, json={"lat": 50, "lon": 19.9}).status_code == 422
    assert client.put(url, json={"lat": 52.2}).status_code == 422
    m = client.delete(url).json()
    assert m["location"]["manual"] is False and m["property"]["lat"] == prop.lat
    missing = client.put("/api/v1/properties/999/location", json={"lat": 52.2, "lon": 21})
    assert missing.status_code == 404
