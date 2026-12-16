"""Scalanie automatyczne pewnych duplikatów (DATA-12) i oferent/agent z LLM (LLM-07)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from realestate.db.models import MergeCandidate, MergeState, Property
from realestate.db.session import engine_for, session_factory
from realestate.llm.base import ListingFacts, facts_json_schema
from realestate.services import merge as m
from realestate.services.analyze import analyze
from realestate.web import create_app

from .test_analyze import FACTS, add_property
from .test_llm_claude_cli import FakeProvider
from .test_matching import NOW
from .test_merge import flat


def two(session, **kw_b):
    a = flat(session, 1, first_seen_at=NOW - timedelta(days=3))
    b = flat(session, 2, portal="olx", **({"first_seen_at": NOW} | kw_b))
    session.commit()
    return a, b


def test_exact_duplicate_merged_into_older(session, cfg):
    a, b = two(session)
    r = m.auto_merge(session, cfg, NOW)
    assert r.merged == 1 and r.pairs == [(b.id, a.id)]
    session.expire_all()
    assert b.merged_into_id == a.id and a.merged_into_id is None
    assert {x.portal for x in a.listings} == {"otodom", "olx"}
    [c] = session.scalars(select(MergeCandidate)).all()
    assert c.state is MergeState.MERGED and c.auto
    assert c.reasons[0] == "scalono automatycznie" and any("oferent" in x for x in c.reasons)


@pytest.mark.parametrize(
    "kw",
    [dict(price=600_001), dict(district="Wola"), dict(area=50.5), dict(rooms=3), dict(floor=4),
     dict(agency="Inne biuro")],
)  # fmt: skip
def test_not_exact_not_merged(session, cfg, kw):
    two(session, **kw)
    assert m.auto_merge(session, cfg, NOW).merged == 0


def test_unknown_rooms_on_one_side_still_merged(session, cfg):
    two(session, rooms=None, floor=None)
    assert m.auto_merge(session, cfg, NOW).merged == 1


def test_contact_from_llm_on_one_side(session, cfg):
    _a, b = two(session, agency=None)
    assert m.auto_merge(session, cfg, NOW).merged == 0
    b.advertiser_name = "BIURO  x"  # LLM-07, inna wielkość liter i spacje
    session.commit()
    assert m.auto_merge(session, cfg, NOW).merged == 1


def test_split_pair_not_merged_again(session, cfg):
    _a, b = two(session)
    m.auto_merge(session, cfg, NOW)
    m.split(session, cfg, b.id, NOW)
    session.expire_all()
    assert b.merged_into_id is None
    assert m.auto_merge(session, cfg, NOW).merged == 0
    [c] = session.scalars(select(MergeCandidate)).all()
    assert c.state is MergeState.DISMISSED


def test_group_of_three_to_oldest(session, cfg):
    a = flat(session, 1, first_seen_at=NOW - timedelta(days=5))
    b = flat(session, 2, first_seen_at=NOW - timedelta(days=1))
    c = flat(session, 3, first_seen_at=NOW - timedelta(days=9), portal="olx")
    session.commit()
    r = m.auto_merge(session, cfg, NOW)
    assert r.merged == 2
    session.expire_all()
    assert a.merged_into_id == c.id and b.merged_into_id == c.id and len(c.listings) == 3


def test_disabled(session, cfg):
    two(session)
    cfg.merge.auto = False
    assert m.auto_merge(session, cfg, NOW).merged == 0


def test_merge_section_shows_auto_and_split(session, cfg):
    a, b = two(session)
    m.auto_merge(session, cfg, NOW)
    app = create_app(cfg, session_factory(engine_for(cfg)))
    with TestClient(app) as client:
        html = client.get(f"/properties/{a.id}/merge").text
        assert "scalono automatycznie" in html and f"/properties/{b.id}/split" in html
        api = client.get(f"/api/v1/properties/{a.id}/merge-candidates").json()
        assert api["candidates"][0]["auto"] is True


# --- LLM-07 ------------------------------------------------------------------------------


def test_facts_schema_has_contact_fields():
    props = facts_json_schema()["properties"]
    assert "advertiser_name" in props and "agent_name" in props
    assert ListingFacts.model_validate(FACTS).advertiser_name is None


def test_analyze_saves_llm_contacts_portal_wins(session, cfg):
    p1 = add_property(session, 1)  # ogłoszenie ma agency_name="Biuro"
    p2 = add_property(session, 2)
    p2.listings[0].agency_name = None
    session.commit()
    facts = FACTS | {"advertiser_name": "  Dom  Nieruchomości ", "agent_name": "Jan Kowalski"}
    analyze(session, cfg, [FakeProvider(facts)], now=NOW)
    session.expire_all()
    assert p1.advertiser_name is None and p1.agent_name == "Jan Kowalski"
    assert p2.advertiser_name == "Dom Nieruchomości"


def test_analyze_triggers_auto_merge(session, cfg):
    p1 = add_property(session, 1)
    p2 = add_property(session, 2)
    for p in (p1, p2):
        p.listings[0].agency_name = None
    session.commit()
    facts = FACTS | {"advertiser_name": "Dom Nieruchomości"}
    r = analyze(session, cfg, [FakeProvider(facts)], now=NOW)
    assert r.auto_merged == 1
    session.expire_all()
    merged = [p for p in session.scalars(select(Property)) if p.merged_into_id]
    assert [x.id for x in merged] == [p1.id]  # młodsza (p1 ma później first_seen_at) → starsza
