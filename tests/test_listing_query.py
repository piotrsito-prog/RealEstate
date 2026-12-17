"""Lista: wiersze, flagi, filtry, sortowanie, kryteria w plikach (WEB-01, WEB-02, DATA-05/06)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from realestate.db.models import AnalysisState, PriceHistory, PropertyStatus
from realestate.services import criteria as crit
from realestate.services.listing_query import Criteria, load_rows, query, sort_rows
from realestate.services.properties import set_override, set_status
from realestate.services.recalc import recalc

from .test_matching import NOW, make_rental
from .test_recalc import sale


@pytest.fixture
def data(session, cfg):
    """Mokotów: 4 × 12 000 zł/m² i jedna okazja 10 000 zł/m²; Wola; oczekująca; odrzucona."""
    props = {}
    for i in range(4):
        props[f"m{i}"] = sale(session, i, price=600_000 + i * 1000)
    props["cheap"] = sale(session, 9, price=500_000)
    props["wola"] = sale(session, 10, price=700_000, district="Wola", area=60, rooms=3)
    props["pending"] = sale(session, 11, state=AnalysisState.PENDING, district="Ochota")
    props["rejected"] = sale(session, 12)
    set_status(session, props["rejected"], PropertyStatus.REJECTED)
    for i, rent in enumerate([3000, 3400, 3500, 9000]):
        make_rental(session, i, rent=rent)
    session.commit()
    recalc(session, cfg, now=NOW)
    return props


def ids(page, props):
    back = {p.id: k for k, p in props.items()}
    return [back[r.id] for r in page.rows]


def test_default_hides_rejected_and_sorts_by_roi(session, cfg, data):
    page = query(session, cfg, Criteria(), now=NOW)
    names = ids(page, data)
    assert "rejected" not in names and page.total == 7
    assert names[0] == "cheap"  # najwyższy ROI (najtańsza)
    assert names[-1] == "pending"  # bez ROI — na końcu


def test_row_columns(session, cfg, data):
    [row] = query(session, cfg, Criteria(districts=["Wola"]), now=NOW).rows
    assert row.address == "Okęcka" or row.district == "Wola"
    assert row.url == "https://s/10" and row.portal == "otodom"
    assert row.price == 700_000 and row.price_m2 == pytest.approx(700_000 / 60)
    assert row.total_investment and row.final_price_m2 == pytest.approx(row.total_investment / 60)
    assert row.renovation_cost == 72_000 and row.pcc_cost == 14_000
    assert row.status == "new" and row.analysis_state == "done"


def test_flags(session, cfg, data):
    rows = {r.id: r for r in load_rows(session, cfg, NOW)}
    cheap = rows[data["cheap"].id]
    assert {"new", "opportunity"} <= set(cheap.flags) and cheap.discount_source == "offers"
    assert "pending" in rows[data["pending"].id].flags
    # plakietka „nowa” znika po ui.new_badge_days (3)
    later = {r.id: r for r in load_rows(session, cfg, NOW + timedelta(days=4))}
    assert "new" not in later[data["cheap"].id].flags


def test_price_drop_flag(session, cfg, data):
    lst = data["m0"].listings[0]
    lst.price_history.append(PriceHistory(observed_at=NOW - timedelta(days=30), price=650_000))
    lst.price_history.append(PriceHistory(observed_at=NOW - timedelta(days=2), price=600_000))
    session.commit()
    row = next(r for r in load_rows(session, cfg, NOW) if r.id == data["m0"].id)
    assert "price_drop" in row.flags
    row = next(
        r for r in load_rows(session, cfg, NOW + timedelta(days=20)) if r.id == data["m0"].id
    )
    assert "price_drop" not in row.flags  # starsza niż ui.price_drop_days


@pytest.mark.parametrize(
    ("crit_kw", "expected"),
    [
        ({"districts": ["mokotow"]}, {"m0", "m1", "m2", "m3", "cheap"}),
        ({"price_max": 550_000}, {"cheap"}),
        ({"price_m2_min": 11_000, "price_m2_max": 12_000}, {"m0", "wola", "pending"}),
        ({"area_min": 55}, {"wola"}),
        ({"rooms_min": 3}, {"wola"}),
        ({"roi_min": 5.5}, {"cheap"}),
        ({"discount_min": 10}, {"cheap"}),
        ({"flags": ["opportunity"]}, {"cheap"}),
        ({"flags": ["pending"]}, {"pending"}),
        ({"statuses": ["rejected"]}, {"rejected"}),
    ],
)
def test_filters(session, cfg, data, crit_kw, expected):
    page = query(session, cfg, Criteria(**crit_kw), now=NOW)
    assert set(ids(page, data)) == expected


def test_profile_filter(session, cfg, data):
    cfg.search_profiles[0].price_max = 650_000
    cfg.search_profiles[0].districts = ["Mokotów"]
    page = query(session, cfg, Criteria(profile=cfg.search_profiles[0].name), now=NOW)
    assert set(ids(page, data)) == {"m0", "m1", "m2", "m3", "cheap"}


def test_first_seen_and_active(session, cfg, data):
    data["wola"].first_seen_at = NOW - timedelta(days=10)
    data["m0"].active = False
    session.commit()
    c = Criteria(first_seen_from=(NOW - timedelta(days=1)).date())
    assert "wola" not in ids(query(session, cfg, c, now=NOW), data)
    assert "m0" not in ids(query(session, cfg, Criteria(), now=NOW), data)
    assert "m0" in ids(query(session, cfg, Criteria(active=None), now=NOW), data)


def test_effective_values_used(session, cfg, data):
    set_override(session, data["wola"], "district", "Mokotów")
    session.commit()
    assert "wola" in ids(query(session, cfg, Criteria(districts=["Mokotów"]), now=NOW), data)


def test_sort_none_last_both_orders(session, cfg, data):
    rows = load_rows(session, cfg, NOW)
    for order in ("asc", "desc"):
        out = sort_rows(rows, "roi_pct", order)
        assert out[-1].roi_pct is None
        vals = [r.roi_pct for r in out if r.roi_pct is not None]
        assert vals == sorted(vals, reverse=order == "desc")
    assert [r.address for r in sort_rows(rows, "address", "asc")]  # tekst — bez błędu


def test_pagination(session, cfg, data):
    p1 = query(session, cfg, Criteria(page_size=3), now=NOW)
    p3 = query(session, cfg, Criteria(page_size=3, page=3), now=NOW)
    assert (len(p1.rows), p1.pages, len(p3.rows)) == (3, 3, 1)


def test_empty_form_values():
    c = Criteria.model_validate({"price_min": "", "districts": ["", "Wola"], "statuses": "",
                                 "active": ""})  # fmt: skip
    assert c.price_min is None and c.districts == ["Wola"] and c.active is None
    assert [s.value for s in c.statuses] == ["new", "watched", "contact"]


# --- WEB-02: pliki kryteriów ---------------------------------------------------------------


def test_saved_criteria_give_same_list(session, cfg, data):
    """Akceptacja WEB-02: zapisany plik kryteriów wczytany ponownie daje tę samą listę."""
    c = Criteria(districts=["Mokotów"], price_max=650_000, sort="price", order="asc",
                 first_seen_from=date(2026, 1, 1), flags=["new"])  # fmt: skip
    slug = crit.save(cfg, "Mokotów tanie", c)
    assert slug == "mokotow-tanie" and crit.list_names(cfg) == ["mokotow-tanie"]
    text = (cfg.criteria_dir / "mokotow-tanie.yaml").read_text(encoding="utf-8")
    assert "name: Mokotów tanie" in text and "sort: price" in text
    again = crit.load(cfg, "mokotow-tanie")
    a = [r.id for r in query(session, cfg, c, now=NOW).rows]
    b = [r.id for r in query(session, cfg, again, now=NOW).rows]
    assert a == b and a
    assert crit.delete(cfg, "mokotow-tanie") and crit.list_names(cfg) == []


def test_last_criteria(cfg):
    assert crit.load_last(cfg) is None
    crit.save_last(cfg, Criteria(roi_min=5))
    assert crit.load_last(cfg).roi_min == 5
    assert crit.list_names(cfg) == []  # plik ukryty


@pytest.mark.parametrize("name", ["", "..", "///", "a" * 100])
def test_bad_names(cfg, name):
    with pytest.raises(crit.CriteriaError):
        crit.save(cfg, name, Criteria())


def test_path_in_name_stays_in_criteria_dir(cfg):
    assert crit.save(cfg, "../x", Criteria()) == "x"
    assert (cfg.criteria_dir / "x.yaml").is_file()


def test_bad_file(cfg):
    cfg.criteria_dir.mkdir(parents=True, exist_ok=True)
    (cfg.criteria_dir / "zly.yaml").write_text("filters: {nieznane: 1}\n", encoding="utf-8")
    with pytest.raises(crit.CriteriaError):
        crit.load(cfg, "zly")


def test_market_unknown_row(session, cfg):
    p = sale(session, 50, market=None)
    session.commit()
    [row] = load_rows(session, cfg, NOW, ids=[p.id])
    assert row.roi_pct is None and "no_location" not in row.flags


def test_market_filter_unknown_is_secondary(session, cfg):
    """WEB-02: filtr rynku; nieznany rynek liczony jako wtórny (jak w CALC-01)."""
    from realestate.db.models import Market
    from realestate.services.listing_query import Criteria, query

    from .test_recalc import sale

    prim = sale(session, 1, market=Market.PRIMARY)
    sec = sale(session, 2, market=Market.SECONDARY)
    unknown = sale(session, 3, market=None)
    session.commit()

    def ids(**kw):
        return {r.id for r in query(session, cfg, Criteria(statuses=[], **kw)).rows}

    assert ids(markets=["primary"]) == {prim.id}
    assert ids(markets=["secondary"]) == {sec.id, unknown.id}
    assert ids(markets=["primary", "secondary"]) == ids() == {prim.id, sec.id, unknown.id}


def test_share_and_auction_flags_and_filters(session, cfg):
    """WEB-02, DATA-10, DATA-11: flagi i filtry udziału i licytacji; cena/m² całości."""
    from realestate.services.listing_query import Criteria, query

    from .test_recalc import sale

    whole = sale(session, 1)
    half = sale(session, 2, share_pct=50)
    auc = sale(session, 3, auction=True)
    session.commit()

    def rows(**kw):
        return {r.id: r for r in query(session, cfg, Criteria(statuses=[], **kw)).rows}

    r = rows()
    assert "share" in r[half.id].flags and r[half.id].share_pct == 50
    assert r[half.id].price_m2 == 600_000 / 25  # całość: 50 m² × 50 %
    assert "auction" in r[auc.id].flags and "share" not in r[whole.id].flags
    assert set(rows(share="whole")) == {whole.id, auc.id}
    assert set(rows(share="partial")) == {half.id}
    assert set(rows(auction=True)) == {auc.id}
    assert set(rows(auction=False)) == {whole.id, half.id}


def _key(r, k, o):
    """Klucz porównania jednego poziomu: puste na końcu, kierunek przez negację."""
    v = getattr(r, k)
    if v is None:
        return (1, 0)
    if isinstance(v, str):
        v = v.casefold()
        return (0, v) if o == "asc" else (0, tuple(-ord(ch) for ch in v))
    return (0, v if o == "asc" else -v)


def test_sort_multilevel(session, cfg, data):
    """WEB-02: drugi i trzeci poziom rozstrzygają remisy poprzedniego."""
    rows = load_rows(session, cfg, NOW)
    levels = [("district", "asc"), ("price_m2", "desc"), ("price", "asc")]
    out = sort_rows(rows, *levels[0], then=levels[1:])
    keys = [tuple(_key(r, k, o) for k, o in levels) for r in out]
    assert keys == sorted(keys)
    # remisy na pierwszym poziomie są i drugi poziom je porządkuje
    assert len({r.district for r in out}) < len(out)


def test_sort_levels_from_criteria(session, cfg, data):
    c = Criteria(sort="district", order="asc", sort2="price", order2="desc", active=None)
    out = query(session, cfg, c, now=NOW).rows
    keys = [(_key(r, "district", "asc"), _key(r, "price", "desc")) for r in out]
    assert keys == sorted(keys)
    assert c.then_sort() == [("price", "desc")]


def test_sort_repeated_key_ignored(session, cfg, data):
    rows = load_rows(session, cfg, NOW)
    a = sort_rows(rows, "price", "asc", then=[("price", "desc"), ("", "asc")])
    assert [r.id for r in a] == [r.id for r in sort_rows(rows, "price", "asc")]
