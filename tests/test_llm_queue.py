"""Kolejka analizy LLM i wybór ofert (LLM-06, LLM-03)."""

from __future__ import annotations

from datetime import timedelta

from realestate.db.models import AnalysisState
from realestate.services import llm_queue
from realestate.services.analyze import Selection, analyze, select_targets
from realestate.services.listing_query import Criteria, load_rows, query_ids

from .test_analyze import FACTS, NOW, add_property
from .test_llm_claude_cli import FakeProvider


def published(session, p, when):
    for lst in p.listings:
        lst.published_at = when
    session.flush()


def test_add_skips_analyzed_unless_asked(session):
    new = add_property(session, 1)
    done = add_property(session, 2, analysis_state=AnalysisState.DONE)
    session.commit()
    r = llm_queue.add(session, [new.id, done.id, 999], now=NOW)
    assert (r.added, r.skipped_analyzed, r.missing, r.queued_total) == (1, 1, 1, 1)
    assert new.llm_queued_at == NOW and done.llm_queued_at is None
    r = llm_queue.add(session, [new.id, done.id], include_analyzed=True, now=NOW)
    assert (r.added, r.already, r.queued_total) == (1, 1, 2)
    assert llm_queue.queued_ids(session) == [new.id, done.id]
    r = llm_queue.remove(session, [done.id])
    assert r.removed == 1 and r.queued_total == 1
    assert llm_queue.remove(session).removed == 1 and llm_queue.queued_count(session) == 0


def test_queued_flag_and_all_results_ids(session, cfg):
    a, b, c = (add_property(session, i) for i in (1, 2, 3))
    c.district = "Wola"
    session.commit()
    llm_queue.add(session, [a.id], now=NOW)
    flags = {r.id: r.flags for r in load_rows(session, cfg, NOW)}
    assert "queued" in flags[a.id] and "queued" not in flags[b.id]
    ids = query_ids(session, cfg, Criteria(districts=["Mokotów"], page_size=1))
    assert sorted(ids) == sorted([a.id, b.id])  # wszystkie strony, nie tylko pierwsza


def test_queue_first_then_window_newest_first(session, cfg):
    old = add_property(session, 1)
    mid = add_property(session, 2)
    fresh = add_property(session, 3)
    queued_old = add_property(session, 4)
    published(session, old, NOW - timedelta(days=3))
    published(session, mid, NOW - timedelta(hours=20))
    published(session, fresh, NOW - timedelta(hours=1))
    published(session, queued_old, NOW - timedelta(days=30))
    session.commit()
    llm_queue.add(session, [queued_old.id], now=NOW)
    sel = Selection(since=NOW - timedelta(days=1))
    got = [p.id for p in select_targets(session, sel, 10)]
    assert got == [queued_old.id, fresh.id, mid.id]  # kolejka, potem okno od najnowszych
    assert [p.id for p in select_targets(session, sel, 2)] == [queued_old.id, fresh.id]
    only_queue = Selection(window=False)
    assert [p.id for p in select_targets(session, only_queue, 10)] == [queued_old.id]
    no_limit = Selection(queue=False, since=None)
    assert [p.id for p in select_targets(session, no_limit, 10)] == [
        fresh.id, mid.id, old.id, queued_old.id
    ]  # fmt: skip


def test_window_skips_analyzed_unless_included(session, cfg):
    p = add_property(session, 1, analysis_state=AnalysisState.DONE)
    published(session, p, NOW - timedelta(hours=2))
    session.commit()
    since = NOW - timedelta(days=1)
    assert select_targets(session, Selection(since=since), 10) == []
    assert select_targets(session, Selection(since=since, include_analyzed=True), 10) == [p]


def test_analyze_clears_queue_and_reanalyzes_queued_done(session, cfg):
    p = add_property(session, 1, analysis_state=AnalysisState.DONE)
    published(session, p, NOW - timedelta(days=60))
    session.commit()
    llm_queue.add(session, [p.id], include_analyzed=True, now=NOW)
    fp = FakeProvider(FACTS)
    r = analyze(session, cfg, [fp], now=NOW, selection=Selection(since=NOW - timedelta(days=1)))
    assert r.analyzed == 1 and len(fp.calls) == 1
    assert p.llm_queued_at is None and r.queued == 0


def test_queue_kept_without_provider(session, cfg):
    from realestate.llm import ProviderUnavailable

    p = add_property(session, 1)
    session.commit()
    llm_queue.add(session, [p.id], now=NOW)
    r = analyze(session, cfg, [FakeProvider(ProviderUnavailable("x"))], now=NOW)
    assert p.llm_queued_at is not None and r.queued == 1
