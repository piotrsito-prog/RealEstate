"""Wzory obliczeń z podstawionymi liczbami (WEB-13).

Napisy z `analysis.inputs` — wejść i migawki konfiguracji z chwili obliczenia — więc
zgadzają się z zapisanym wynikiem także po zmianie `config.yaml`. Klucze = pola `analysis`.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from realestate.config import Costs, Income, Loan
from realestate.db.models import Analysis
from realestate.labels import RENOVATION_LABELS
from realestate.numfmt import money, num

from .calc import broker_fee, resolve_renovation

M = "\u00a0×\u00a0"  # znak mnożenia z twardymi spacjami
MANUAL = "wpisano ręcznie"


def _pct(v: float, digits: int = 2) -> str:
    return f"{num(v, digits)}\u00a0%"


def _estimated(n: int | None) -> str:
    return f", w tym {n} z czynszem szacowanym" if n else ""


def formulas(a: Analysis | None) -> dict[str, str]:
    """Pole analizy → wzór, np. `renovation_cost` → „42 m² × 2 500 zł/m² (stan deweloperski)”."""
    if a is None or not a.inputs or "calc" not in a.inputs:
        return {}
    inputs: dict[str, Any] = a.inputs
    i = inputs["calc"]
    conf = inputs.get("config") or {}
    try:
        costs = Costs.model_validate(conf.get("costs") or {})
        income = Income.model_validate(conf.get("income") or {})
        loan = Loan.model_validate(conf.get("loan") or {})
    except ValidationError:
        return {}  # migawka z innej wersji konfiguracji — bez wzorów
    area = i["area_m2"]
    share = i.get("share", 1.0) or 1.0
    sh = f"{M}udział {_pct(share * 100, 2)}" if share < 1 else ""
    out: dict[str, str] = {}

    if i.get("renovation_cost_override") is not None:
        out["renovation_cost"] = MANUAL  # CALC-10
    else:
        renovation, assumed = resolve_renovation(i.get("renovation"), i.get("market"))
        rate = getattr(costs.renovation_per_m2, renovation)
        label = RENOVATION_LABELS.get(renovation, renovation) + (", przyjęty" if assumed else "")
        out["renovation_cost"] = f"{num(area)}\u00a0m²{M}{money(rate)}\u00a0zł/m²{sh} — {label}"

    fee, source = broker_fee(i.get("broker"), i.get("broker_fee_pct"), costs)
    out["broker_cost"] = {
        "none": "sprzedaż bezpośrednia — bez prowizji",
        "listing": f"cena{M}{_pct(fee, 3)} (prowizja z ogłoszenia)",
        "default": f"cena{M}{_pct(fee, 3)} = {_pct(costs.broker_fee_default_pct)} + "
        f"{_pct(costs.broker_fee_vat_pct, 0)} VAT",
    }[source]
    primary = (i.get("market") or "secondary") == "primary"
    out["pcc_cost"] = "rynek pierwotny — bez PCC" if primary else f"cena{M}{_pct(costs.pcc_pct)}"
    out["notary_cost"] = f"cena{M}{_pct(costs.notary_pct)}"
    if i.get("furnishing_cost_override") is not None:
        out["furnishing_cost"] = MANUAL
    elif i.get("furnished"):
        out["furnishing_cost"] = "umeblowane — bez kosztu"
    else:
        f = costs.furnishing
        out["furnishing_cost"] = (
            f"{money(f.fixed)} + {money(f.per_m2)}\u00a0zł/m²{M}{num(area)}\u00a0m²"
        )
        if sh:
            out["furnishing_cost"] = f"({out['furnishing_cost']}){sh}"
    out["total_investment"] = "cena + remont + pośrednik + PCC + notariusz + umeblowanie"
    out["final_price_m2"] = "inwestycja / metraż"

    fee = inputs.get("admin_fee")
    fee_txt = ""
    if fee is not None:  # CALC-02: najem z czynszem − czynsz nieruchomości
        fee_txt = f" − czynsz {money(fee)}\u00a0zł"
        if inputs.get("admin_fee_estimated"):
            area = i.get("area_m2") or 0
            fee_txt += (
                f" (brak w ofercie, szacowany: {num(area)}\u00a0m²{M}"
                f"{num(inputs.get('admin_fee_rate_m2') or 0, 1)}\u00a0zł/m²)"
            )
    if inputs.get("rent_override") is not None:
        manual = money(inputs["rent_override"])
        out["monthly_rent"] = f"wpisany ręcznie najem z czynszem {manual}\u00a0zł{fee_txt}"
    elif a.monthly_rent is not None:
        n = len(inputs.get("rent_sample") or [])
        out["monthly_rent"] = (
            f"mediana najmu z czynszem {money(inputs.get('rent_median') or 0)}\u00a0zł"
            f" z {n} ofert"
            + (f" w promieniu {inputs['rent_radius_m']} m" if inputs.get("rent_radius_m") else "")
            + _estimated(inputs.get("rent_sample_estimated"))
            + fee_txt
        )
    if a.monthly_rent is not None:
        vac = income.vacancy_weeks
        out["annual_rent_gross"] = f"{money(a.monthly_rent)}{sh}{M}12{M}(52 − {num(vac)}) / 52 tyg."
        out["annual_rent_net"] = f"brutto − {_pct(income.rental_tax_pct)} ryczałtu"
    if a.roi_pct is not None:
        out["roi_pct"] = (
            f"netto {money(a.annual_rent_net)} / inwestycja {money(a.total_investment)}"
        )

    median = inputs.get("offers_median_m2")
    if a.discount_vs_offers_pct is not None and median:
        out["discount_vs_offers_pct"] = f"1 − {money(a.price_m2)} / mediana {money(median)} zł/m²"
    if a.discount_vs_rcn_pct is not None and a.rcn_median_m2:
        out["discount_vs_rcn_pct"] = (
            f"1 − {money(a.price_m2)} / mediana transakcji {money(a.rcn_median_m2)} zł/m²"
            f", {num(a.rcn_radius_m or 0, 0)} m"
        )

    sp = inputs.get("split") or {}  # CALC-12
    if a.rent_split is not None and sp:
        n = len(sp.get("rent_sample") or [])
        out["rent_split"] = (
            f"2{M}mediana najmu z czynszem z {n} ofert ok. "
            f"{num(sp.get('target_area_m2') or 0)}\u00a0m²"
            + (f" w promieniu {sp['radius_m']} m" if sp.get("radius_m") else "")
            + _estimated(sp.get("rent_sample_estimated"))
            + (f" − czynsz {money(fee)}\u00a0zł" if fee is not None else "")
        )
    if a.split_adaptation_cost is not None:
        if sp.get("adaptation_override") is not None:
            out["split_adaptation_cost"] = MANUAL
        else:
            ac = ((conf.get("split") or {}).get("adaptation_cost")) or {}
            out["split_adaptation_cost"] = (
                f"{money(ac.get('fixed', 0))} + {money(ac.get('per_m2', 0))}\u00a0zł/m²"
                f"{M}{num(area)}\u00a0m²"
            )
    if a.roi_split is not None:
        out["roi_split"] = (
            f"netto {money(a.split_annual_rent_net)} / (inwestycja + adaptacja) "
            f"{money(a.split_total_investment)}"
        )

    # CALC-04, WEB-22: parametry użyte w obliczeniu — nadpisanie nieruchomości albo migawka
    def term(key: str) -> tuple[Any, str]:
        v = i.get(f"loan_{key}")
        return (getattr(loan, key), "") if v is None else (v, " (ręcznie)")

    down, down_m = term("down_payment_pct")
    rate, rate_m = term("interest_pct")
    years, years_m = term("years")
    comm, comm_m = term("commission_pct")
    out["loan_amount"] = f"cena{M}(100 − {num(down)}) %{down_m}"
    out["loan_monthly_payment"] = f"rata równa: {_pct(rate)} rocznie{rate_m}, {years} lat{years_m}"
    out["loan_commission"] = f"kredyt{M}{_pct(comm)}{comm_m}"
    out["own_funds"] = "inwestycja − kredyt + prowizja"
    own = a.own_funds
    if own is None:  # analiza sprzed kolumny `own_funds`
        own = (a.total_investment or 0) - (a.loan_amount or 0)
    if a.annual_cash_flow is not None:
        out["annual_cash_flow"] = f"netto − 12{M}{money(a.loan_monthly_payment)}"
    if a.cash_on_cash_pct is not None:
        out["cash_on_cash_pct"] = f"cash flow {money(a.annual_cash_flow)} / środki {money(own)}"
    if a.split_own_funds is not None:  # CALC-13
        out["split_own_funds"] = "(inwestycja + adaptacja) − kredyt + prowizja"
        out["split_annual_cash_flow"] = f"netto po podziale − 12{M}{money(a.loan_monthly_payment)}"
        if a.split_cash_on_cash_pct is not None:
            out["split_cash_on_cash_pct"] = (
                f"cash flow {money(a.split_annual_cash_flow)} / środki {money(a.split_own_funds)}"
            )
    return out
