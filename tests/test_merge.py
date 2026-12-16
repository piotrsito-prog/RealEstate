"""Kandydaci do scalenia, scalanie, rozdzielanie, telefony (DATA-07, WEB-06, WEB-01, SCAN-06)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from realestate.db.models import Analysis, Listing, MergeCandidate, MergeState, Property
from realestate.db.session import engine_for, session_factory
from realestate.services import listing_query as lq
from realestate.services import merge as m
from realestate.services.recalc import recalc
from realestate.web import create_app

from .test_matching import NOW, make_rental
from .test_recalc import sale


def flat(session, n, *, price=600_000, area=50.0, agency="Biuro X", phone=None, lat=52.2,
         lon=21.0, portal="otodom", rooms=2, floor=3, **kw) -> Property:  # fmt: skip
    p = sale(session, n, price=price, area=area, rooms=rooms, floor=floor, lat=lat, lon=lon, **kw)
    lst = p.listings[0]
    lst.portal, lst.agency_name, lst.phone = portal, agency, phone
    session.flush()
    return p


def cands(session) -> list[MergeCandidate]:
    return list(session.scalars(select(MergeCandidate).order_by(MergeCandidate.id)))


# --- DATA-07: wyszukiwanie ------------------------------------------------------------------


def test_pair_matching_criteria_becomes_candidate(session, cfg):
    a = flat(session, 1)
    b = flat(session, 2, price=610_000, area=50.3, lat=52.2005, portal="olx", agency="biuro x")
    session.commit()
    r = m.find_candidates(session, cfg, NOW)
    assert (r.open, r.added, r.groups) == (1, 1, 1)
    [c] = cands(session)
    assert (c.property_a_id, c.property_b_id) == (a.id, b.id) and c.state is MergeState.OPEN
    text = " ".join(c.reasons)
    assert "biuro" in text and "metraż" in text and "cena" in text and "odległość" in text
    assert c.group_color in m.PALETTE
    # bez zatwierdzenia nic nie jest scalane
    assert a.merged_into_id is None and b.merged_into_id is None
    assert len(a.listings) == 1 and len(b.listings) == 1


@pytest.mark.parametrize(
    "kw",
    [dict(area=51.0), dict(price=640_000), dict(rooms=3), dict(floor=4), dict(lat=52.21),
     dict(agency="Inne biuro"), dict(district="Wola", lat=None, lon=None)],
)  # fmt: skip
def test_pair_outside_criteria_is_not_candidate(session, cfg, kw):
    flat(session, 1, **({"lat": None, "lon": None} if "district" in kw else {}))
    flat(session, 2, **kw)
    session.commit()
    assert m.find_candidates(session, cfg, NOW).open == 0


def test_phone_instead_of_agency_and_district_without_coords(session, cfg):
    flat(session, 1, agency=None, phone="+48600100200", lat=None, lon=None)
    flat(session, 2, agency="Ktoś", phone="600 100 200", lat=None, lon=None)
    session.commit()
    assert m.find_candidates(session, cfg, NOW).open == 1
    [c] = cands(session)
    assert any("telefon" in x for x in c.reasons) and any("dzielnica" in x for x in c.reasons)


def test_require_contact_switch(session, cfg):
    flat(session, 1, agency="A")
    flat(session, 2, agency="B")
    session.commit()
    assert m.find_candidates(session, cfg, NOW).open == 0
    cfg.merge.require_contact = False
    assert m.find_candidates(session, cfg, NOW).open == 1


def test_dismissed_pair_does_not_return_and_stale_open_removed(session, cfg):
    flat(session, 1)
    b = flat(session, 2)
    flat(session, 3, area=80)
    flat(session, 4, area=80)
    session.commit()
    m.find_candidates(session, cfg, NOW)
    first, second = cands(session)
    assert first.group_color != second.group_color  # dwie grupy
    m.dismiss(session, first.id)
    assert m.find_candidates(session, cfg, NOW).open == 1
    assert cands(session)[0].state is MergeState.DISMISSED
    # para przestaje spełniać kryteria (obniżka) — otwarty kandydat znika
    b.listings[0].price = 400_000
    session.commit()
    flat_ids = {c.property_a_id for c in cands(session)}
    m.find_candidates(session, cfg, NOW)
    assert {c.property_a_id for c in cands(session)} <= flat_ids
    m.reopen(session, first.id)
    assert cands(session)[0].state is MergeState.OPEN


# --- WEB-06: scal / rozdziel ---------------------------------------------------------------


def _with_rentals(session, cfg):
    a = flat(session, 1)
    b = flat(session, 2, price=605_000, portal="olx")
    for i, rent in enumerate([3000, 3400, 3500]):
        make_rental(session, i, rent=rent)
    session.commit()
    recalc(session, cfg, now=NOW)
    m.find_candidates(session, cfg, NOW)
    return a, b, cands(session)[0]


def test_merge_then_split_restores_state(session, cfg):
    a, b, c = _with_rentals(session, cfg)
    a_listing, b_listing = a.listings[0].id, b.listings[0].id
    target, source = m.merge(session, cfg, c.id, target_id=a.id, now=NOW)
    assert (target.id, source.id) == (a.id, b.id)
    session.expire_all()
    a, b = session.get(Property, a.id), session.get(Property, b.id)
    assert {x.id for x in a.listings} == {a_listing, b_listing}
    assert b.merged_into_id == a.id and not b.active and b.listings == []
    assert session.get(Listing, b_listing).origin_property_id == b.id
    assert session.get(MergeCandidate, c.id).state is MergeState.MERGED
    a_an = session.scalar(select(Analysis).where(Analysis.property_id == a.id))
    assert a_an is not None and a_an.price == 600_000  # najniższa cena aktywnych ogłoszeń
    # lista: scalona ukryta, docelowa bez flagi kandydata
    rows = {r.id: r for r in lq.load_rows(session, cfg, NOW)}
    assert b.id not in rows and "merge" not in rows[a.id].flags
    with pytest.raises(m.MergeError):
        m.merge(session, cfg, c.id, target_id=a.id)

    m.split(session, cfg, b.id, now=NOW)
    session.expire_all()
    a, b = session.get(Property, a.id), session.get(Property, b.id)
    assert [x.id for x in a.listings] == [a_listing] and [x.id for x in b.listings] == [b_listing]
    assert b.merged_into_id is None and b.active
    assert session.get(Listing, b_listing).origin_property_id is None
    assert session.get(MergeCandidate, c.id).state is MergeState.DISMISSED  # nie wraca
    assert m.find_candidates(session, cfg, NOW).open == 0
    with pytest.raises(m.MergeError):
        m.split(session, cfg, b.id)


def test_merge_into_other_and_chain(session, cfg):
    a, b, c = _with_rentals(session, cfg)
    m.merge(session, cfg, c.id, target_id=b.id, now=NOW)  # „scal tam”
    session.expire_all()
    assert session.get(Property, a.id).merged_into_id == b.id
    d = flat(session, 5, price=600_500)
    session.commit()
    m.find_candidates(session, cfg, NOW)
    c2 = next(x for x in cands(session) if x.state is MergeState.OPEN)
    m.merge(session, cfg, c2.id, target_id=d.id, now=NOW)  # b (z ogłoszeniem a) → d
    session.expire_all()
    assert session.get(Property, a.id).merged_into_id == d.id  # łańcuch wskazuje docelową
    assert len(session.get(Property, d.id).listings) == 3
    m.split(session, cfg, a.id, now=NOW)
    session.expire_all()
    assert len(session.get(Property, a.id).listings) == 1
    assert len(session.get(Property, d.id).listings) == 2


def test_list_flag_with_group_color(session, cfg):
    flat(session, 1)
    flat(session, 2)
    session.commit()
    m.find_candidates(session, cfg, NOW)
    rows = lq.load_rows(session, cfg, NOW)
    assert all("merge" in r.flags and r.merge_color for r in rows)
    assert len({r.merge_color for r in rows}) == 1
    page = lq.query(session, cfg, lq.Criteria(flags=["merge"], statuses=[]), NOW)
    assert page.total == 2


def test_set_phone_manual(session, cfg):
    p = flat(session, 1)
    session.commit()
    lst = m.set_phone(session, p.listings[0].id, " 600-100-200 ")
    assert (lst.phone, lst.phone_source) == ("+48600100200", "manual")
    with pytest.raises(m.MergeError):
        m.set_phone(session, lst.id, "123")
    assert m.set_phone(session, lst.id, "").phone is None
    with pytest.raises(LookupError):
        m.set_phone(session, 999, "600100200")


# --- strona i API ---------------------------------------------------------------------------


@pytest.fixture
def pair(session, cfg):
    return _with_rentals(session, cfg)


@pytest.fixture
def client(session, cfg, pair):
    app = create_app(cfg, session_factory(engine_for(cfg)))
    with TestClient(app) as c:
        yield c


def test_detail_section_and_page_actions(client, session, pair):
    a, b, c = pair
    html = client.get(f"/properties/{a.id}").text
    assert 'id="merge"' in html and f'hx-get="/properties/{a.id}/merge"' in html
    assert 'action="/listings/' in html  # edycja telefonu w tabeli ogłoszeń
    sec = client.get(f"/properties/{a.id}/merge").text
    assert "Scal tutaj" in sec and "To nie duplikat" in sec and f"#{b.id}" in sec
    r = client.post(f"/merge-candidates/{c.id}/merge", data={"target_id": a.id, "back": a.id},
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and "Scalono" in client.get(r.headers["location"]).text
    sec_b = client.get(f"/properties/{b.id}/merge").text
    assert "Rozdziel" in sec_b
    r = client.post(f"/properties/{b.id}/split", follow_redirects=False)
    assert r.status_code == 303
    session.expire_all()
    assert session.get(Property, b.id).merged_into_id is None
    r = client.post(f"/listings/{a.listings[0].id}/phone", data={"phone": "600100200",
                    "back": a.id}, follow_redirects=False)  # fmt: skip
    assert r.status_code == 303
    assert "+48600100200" in client.get(f"/properties/{a.id}").text
    assert client.post("/merge-candidates/find", data={"back": a.id}).status_code == 200


def test_api(client, session, pair):
    a, b, c = pair
    info = client.get(f"/api/v1/properties/{a.id}/merge-candidates").json()
    assert info["candidates"][0]["other"]["id"] == b.id
    assert client.get("/api/v1/merge-candidates").json()[0]["a"]["id"] == a.id
    assert client.post(f"/api/v1/merge-candidates/{c.id}/dismiss").json()["state"] == "dismissed"
    assert client.post(f"/api/v1/merge-candidates/{c.id}/merge",
                       json={"target_id": a.id}).status_code == 409  # fmt: skip
    assert client.post(f"/api/v1/merge-candidates/{c.id}/reopen").json()["state"] == "open"
    r = client.post(f"/api/v1/merge-candidates/{c.id}/merge", json={"target_id": a.id})
    assert r.json() == {"target_id": a.id, "merged_id": b.id}
    assert client.post(f"/api/v1/properties/{b.id}/split").json()["was_merged_into"] == a.id
    assert client.post("/api/v1/merge-candidates/find").json()["open"] == 0
    r = client.put(f"/api/v1/listings/{a.listings[0].id}/phone", json={"phone": "+48 501 234 567"})
    assert r.json()["phone"] == "+48501234567" and r.json()["phone_source"] == "manual"
    assert client.put("/api/v1/listings/9999/phone", json={"phone": "1"}).status_code == 404
    assert client.get("/api/v1/properties/9999/merge-candidates").status_code == 404


def test_every_merge_page_action_has_api_endpoint(client):
    """API-01: akcje stron scalania (router `pages_merge`) mają odpowiedniki w /api/v1."""
    page_to_api = {
        ("GET", "/properties/{property_id}/merge"):
            ("get", "/api/v1/properties/{property_id}/merge-candidates"),
        ("POST", "/merge-candidates/{candidate_id}/merge"):
            ("post", "/api/v1/merge-candidates/{candidate_id}/merge"),
        ("POST", "/merge-candidates/{candidate_id}/dismiss"):
            ("post", "/api/v1/merge-candidates/{candidate_id}/dismiss"),
        ("POST", "/merge-candidates/{candidate_id}/reopen"):
            ("post", "/api/v1/merge-candidates/{candidate_id}/reopen"),
        ("POST", "/properties/{property_id}/split"):
            ("post", "/api/v1/properties/{property_id}/split"),
        ("POST", "/merge-candidates/find"): ("post", "/api/v1/merge-candidates/find"),
        ("POST", "/listings/{listing_id}/phone"): ("put", "/api/v1/listings/{listing_id}/phone"),
    }  # fmt: skip
    from realestate.web.pages_merge import router

    routes = {(meth, r.path) for r in router.routes for meth in r.methods if meth != "HEAD"}
    assert routes == set(page_to_api)
    paths = client.get("/openapi.json").json()["paths"]
    for method, path in page_to_api.values():
        assert method in paths[path], (method, path)


def test_cli_merge_find(session, cfg):
    from typer.testing import CliRunner

    from realestate.cli import app

    flat(session, 1)
    flat(session, 2)
    session.commit()
    r = CliRunner().invoke(app, ["--config", str(cfg.config_file), "merge", "find"])
    assert r.exit_code == 0, r.output
    assert "Kandydaci do scalenia: 1 (nowi: 1" in r.output
