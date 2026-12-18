"""Kredyt: parametry per oferta i domyślne z WWW, prowizja banku, kredyt po podziale
(CALC-04, CALC-13, WEB-22) — bez sieci."""

from __future__ import annotations

from dataclasses import replace

import pytest
from sqlalchemy import select

from realestate.config import load_config
from realestate.db.models import Analysis
from realestate.services import loan_settings
from realestate.services.calc import compute, compute_split, loan_payment
from realestate.services.edit import EditError, apply_edits
from realestate.services.explain import formulas
from realestate.services.properties import has_override
from realestate.services.recalc import recalc

from .test_calc import reference
from .test_matching import NOW, make_rental
from .test_recalc import sale
from .test_web_detail import Launcher, client, launcher, prop  # noqa: F401 — fikstury


def current(session, p) -> Analysis:
    session.expire_all()
    return session.scalar(select(Analysis).where(Analysis.property_id == p.id))


# --- CALC-04 / CALC-13: obliczenia ----------------------------------------------------------


def test_default_commission_keeps_reference(cfg):
    r = compute(reference(), cfg)
    assert cfg.loan.commission_pct == 0 and r.loan_commission == 0
    assert r.own_funds == pytest.approx(r.total_investment - r.loan_amount)


def test_terms_override_and_commission(cfg):
    base = compute(reference(), cfg)
    i = replace(reference(), loan_down_payment_pct=30, loan_interest_pct=6, loan_years=20,
                loan_commission_pct=2)  # fmt: skip
    r = compute(i, cfg)
    assert r.loan_amount == pytest.approx(420_000)
    assert r.loan_monthly_payment == pytest.approx(loan_payment(420_000, 6, 20))
    assert r.loan_commission == pytest.approx(8_400)
    assert r.own_funds == pytest.approx(r.total_investment - 420_000 + 8_400)
    assert r.cash_on_cash_pct == pytest.approx(r.annual_cash_flow / r.own_funds * 100)
    assert r.roi_pct == pytest.approx(base.roi_pct)  # ROI bez kredytu


def test_split_loan(cfg):
    i = replace(reference(), loan_commission_pct=1)
    base = compute(i, cfg)
    sp = compute_split(i, 2400, cfg)
    assert sp.own_funds == pytest.approx(
        sp.total_investment - base.loan_amount + base.loan_commission
    )
    assert sp.annual_cash_flow == pytest.approx(sp.annual_rent_net - 12 * base.loan_monthly_payment)
    assert sp.cash_on_cash_pct == pytest.approx(sp.annual_cash_flow / sp.own_funds * 100)


def test_recalc_split_loan_columns_and_formulas(session, cfg):
    p = sale(session, 1, area=50, rooms=2)
    make_rental(session, 1, area=50, rent=3500)
    for n, rent in enumerate([2300, 2400, 2500], start=2):
        make_rental(session, n, area=25, rent=rent)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.split_own_funds == pytest.approx(a.split_total_investment - a.loan_amount)
    assert a.split_annual_cash_flow == pytest.approx(
        a.split_annual_rent_net - 12 * a.loan_monthly_payment
    )
    assert a.own_funds == pytest.approx(a.total_investment - a.loan_amount)
    fx = formulas(a)
    assert "adaptacja" in fx["split_own_funds"] and "środki" in fx["split_cash_on_cash_pct"]
    assert "ręcznie" not in fx["loan_amount"]


def test_small_flat_has_no_split_loan(session, cfg):
    p = sale(session, 1, area=44)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.split_own_funds is None and a.split_cash_on_cash_pct is None


# --- WEB-22: nadpisanie per oferta ----------------------------------------------------------


def test_override_terms_recalculates_and_default_clears(session, cfg):
    p = sale(session, 1)
    session.commit()
    recalc(session, cfg, now=NOW)
    price = current(session, p).price
    apply_edits(session, cfg, p, {"loan_down_payment_pct": "30", "loan_commission_pct": "1,5"})
    a = current(session, p)
    assert a.loan_amount == pytest.approx(price * 0.7)
    assert a.loan_commission == pytest.approx(price * 0.7 * 0.015)
    assert "− 30)" in formulas(a)["loan_amount"] and "ręcznie" in formulas(a)["loan_amount"]
    # wartość równa domyślnej z konfiguracji — wraca konfiguracja
    res = apply_edits(session, cfg, p, {"loan_down_payment_pct": "20"})
    assert res.changed == ["loan_down_payment_pct"]
    assert not has_override(p, "loan_down_payment_pct")
    assert current(session, p).loan_amount == pytest.approx(price * 0.8)
    # domyślna bez nadpisania — bez zmian
    assert apply_edits(session, cfg, p, {"loan_years": "25"}).changed == []


@pytest.mark.parametrize(
    "name,value",
    [("loan_down_payment_pct", "101"), ("loan_interest_pct", "31"), ("loan_years", "0"),
     ("loan_years", "2.5"), ("loan_commission_pct", "11")],
)  # fmt: skip
def test_override_limits(session, cfg, name, value):
    p = sale(session, 1)
    session.commit()
    with pytest.raises(EditError):
        apply_edits(session, cfg, p, {name: value})


# --- WEB-22: domyślne w pliku konfiguracji --------------------------------------------------

CONFIG = """\
# nagłówek
costs:
  pcc_pct: 2

loan:
  down_payment_pct: 20     # wkład
  interest_pct: 7.0
  years: 25

income:
  vacancy_weeks: 1
"""


def test_set_loan_block_keeps_comments_and_adds_missing():
    out = loan_settings.set_loan_block(CONFIG, {"down_payment_pct": 30.0, "commission_pct": 1.5})
    assert "  down_payment_pct: 30     # wkład\n" in out
    assert "  years: 25\n  commission_pct: 1.5\n\nincome:" in out
    assert out.startswith("# nagłówek\ncosts:\n  pcc_pct: 2\n")


def test_set_loan_block_crlf_and_missing_block():
    crlf = CONFIG.replace("\n", "\r\n")
    out = loan_settings.set_loan_block(crlf, {"years": 30})
    assert "  years: 30\r\n" in out and "\n" not in out.replace("\r\n", "")
    out = loan_settings.set_loan_block("costs:\n  pcc_pct: 2", {"years": 30})
    assert out == "costs:\n  pcc_pct: 2\n\nloan:\n  years: 30\n"


def test_save_loan_defaults_writes_file_and_memory(cfg):
    loan = loan_settings.save_loan_defaults(cfg, {"interest_pct": "6,5".replace(",", ".")})
    assert loan.interest_pct == 6.5 and cfg.loan.interest_pct == 6.5
    assert load_config(cfg.config_file).loan.interest_pct == 6.5


def test_save_loan_defaults_invalid_keeps_file(cfg):
    before = cfg.config_file.read_text(encoding="utf-8")
    with pytest.raises(loan_settings.LoanSettingsError):
        loan_settings.save_loan_defaults(cfg, {"years": 0})
    with pytest.raises(loan_settings.LoanSettingsError):
        loan_settings.save_loan_defaults(cfg, {"nieznane": 1})
    assert cfg.config_file.read_text(encoding="utf-8") == before


# --- WWW / API --------------------------------------------------------------------------------


def test_detail_page_loan_section(client, prop):  # noqa: F811
    html = client.get(f"/properties/{prop.id}").text
    parts = [
        "Prowizja banku",
        "Parametry kredytu tej oferty",
        "loan_down_payment_pct",
        "Domyślne parametry kredytu dla wszystkich ofert",
        'action="/settings/loan"',
    ]
    for part in parts:
        assert part in html, part


def test_detail_page_override_and_restore(client, session, prop):  # noqa: F811
    form = {"loan_down_payment_pct": "30", "loan_interest_pct": "7", "loan_years": "25",
            "loan_commission_pct": "0"}  # fmt: skip
    r = client.post(f"/properties/{prop.id}/edit", data=form, follow_redirects=False)
    assert r.status_code == 303
    assert "loan_down_payment_pct" in client.get(r.headers["location"]).text
    html = client.get(f"/properties/{prop.id}").text
    assert "domyślnie 20" in html and "Przywróć domyślne" in html
    empty = {k: "" for k in form}
    client.post(f"/properties/{prop.id}/edit", data=empty)
    session.expire_all()
    assert not has_override(prop, "loan_down_payment_pct")


def test_settings_page_saves_and_starts_recalc(client, cfg, launcher):  # noqa: F811
    data = {"down_payment_pct": "25", "interest_pct": "6,5", "years": "30",
            "commission_pct": "1", "back": "/properties/1#loan"}  # fmt: skip
    r = client.post("/settings/loan", data=data, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/jobs/")
    assert launcher.calls == [("recalc", None)]
    loan = load_config(cfg.config_file).loan
    assert (loan.down_payment_pct, loan.interest_pct, loan.years, loan.commission_pct) == (
        25,
        6.5,
        30,
        1,
    )
    # zajęte zadanie — zapis zostaje, komunikat zamiast przebiegu
    r = client.post("/settings/loan", data={"years": "20", "back": "/jobs"},
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and "nie wystartowało" in client.get(r.headers["location"]).text
    assert load_config(cfg.config_file).loan.years == 20
    r = client.post("/settings/loan", data={"years": "0", "back": "//evil"},
                    follow_redirects=False)  # fmt: skip
    assert (
        r.headers["location"].startswith("/jobs?") and load_config(cfg.config_file).loan.years == 20
    )


def test_api_loan_settings(client, cfg, launcher):  # noqa: F811
    assert client.get("/api/v1/settings/loan").json()["commission_pct"] == 0
    r = client.put("/api/v1/settings/loan", json={"commission_pct": 1.5})
    body = r.json()
    assert r.status_code == 200 and body["loan"]["commission_pct"] == 1.5
    assert body["job"]["kind"] == "recalc" and body["recalc_not_started"] is None
    assert client.put("/api/v1/settings/loan", json={"years": 0}).status_code == 422
    assert client.put("/api/v1/settings/loan", json={"x": 1}).status_code == 422
