"""Obliczenia opłacalności — czyste funkcje bez bazy (CALC-01..05, CALC-07, CALC-10, RENT-04).

Wzory: docs/spec/analysis.md. Kwoty w zł bez zaokrągleń; wskaźniki w procentach.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from realestate.config import AppConfig, Costs

# założenia (flaga „założenie”)
A_RENOVATION = "renovation_unknown_partial"
A_RENOVATION_DEVELOPER = "renovation_unknown_developer"  # rynek pierwotny
A_FURNISHED = "furnished_unknown_unfurnished"
A_MARKET = "market_unknown_secondary"
A_BROKER = "broker_unknown_default_fee"
A_NO_LOCATION = "no_location"
A_NO_RENT = "no_rent_data"
A_SHARE = "share_partial"  # zakup udziału — koszty i najem proporcjonalnie (DATA-10)
A_ADMIN_FEE = "admin_fee_estimated"  # czynsz nieruchomości nieznany — szacowany z metrażu (CALC-02)

MIN_FEE_SAMPLES = 3  # ofert najmu ze znanym czynszem do stawki zł/m² z próby


@dataclass
class CalcInputs:
    price: float
    area_m2: float
    market: str | None = None  # primary / secondary
    renovation: str | None = None  # full / partial / ready / developer
    furnished: bool | None = None
    broker: bool | None = None
    broker_fee_pct: float | None = None
    monthly_rent: float | None = None
    share: float = 1.0  # udział w całości (DATA-10): 0,5 = 1/2; cena dotyczy udziału
    # CALC-10: kwoty wpisane ręcznie — zastępują wyliczenie ze stawek (bez mnożenia przez udział)
    renovation_cost_override: float | None = None
    furnishing_cost_override: float | None = None
    # CALC-04, WEB-22: parametry kredytu tej nieruchomości; None — `loan.*` z konfiguracji
    loan_down_payment_pct: float | None = None
    loan_interest_pct: float | None = None
    loan_years: int | None = None
    loan_commission_pct: float | None = None


@dataclass(frozen=True)
class LoanTerms:
    """Parametry kredytu użyte w obliczeniu (nadpisanie nieruchomości albo konfiguracja)."""

    down_payment_pct: float
    interest_pct: float
    years: int
    commission_pct: float


def loan_terms(inp: CalcInputs, cfg: AppConfig) -> LoanTerms:
    loan = cfg.loan

    def pick(v, default):
        return default if v is None else v

    return LoanTerms(
        down_payment_pct=float(pick(inp.loan_down_payment_pct, loan.down_payment_pct)),
        interest_pct=float(pick(inp.loan_interest_pct, loan.interest_pct)),
        years=int(pick(inp.loan_years, loan.years)),
        commission_pct=float(pick(inp.loan_commission_pct, loan.commission_pct)),
    )


@dataclass
class CalcResult:
    renovation_cost: float
    broker_cost: float
    pcc_cost: float
    notary_cost: float
    furnishing_cost: float
    total_investment: float
    loan_amount: float
    loan_monthly_payment: float
    own_funds: float  # inwestycja − kredyt + prowizja banku
    loan_commission: float = 0.0
    annual_rent_gross: float | None = None
    rental_tax: float | None = None
    annual_rent_net: float | None = None
    roi_pct: float | None = None
    annual_cash_flow: float | None = None
    cash_on_cash_pct: float | None = None
    assumptions: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def median(values: Iterable[float]) -> float | None:
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if vals else None


# --- czynsz administracyjny (CALC-02, RENT-04) -------------------------------------------


def known_fee(fee: float | None, area: float | None, cfg: AppConfig) -> float | None:
    """Czynsz podany w ofercie, o ile realny: > 0 i nie więcej niż `admin_fee_max_per_m2`."""
    if fee is None or fee <= 0:
        return None
    if area and fee / area > cfg.income.admin_fee_max_per_m2:
        return None
    return float(fee)


def admin_fee_rate(rows: Iterable[tuple[float | None, float | None]], cfg: AppConfig) -> float:
    """Stawka zł/m² do szacunku czynszu: mediana (czynsz / metraż) ofert ze znanym czynszem,
    gdy jest ich co najmniej MIN_FEE_SAMPLES; inaczej `income.admin_fee_per_m2_default`."""
    rates = [
        f / area for fee, area in rows if area and (f := known_fee(fee, area, cfg)) is not None
    ]
    if len(rates) >= MIN_FEE_SAMPLES:
        return float(statistics.median(rates))
    return cfg.income.admin_fee_per_m2_default


def fee_or_estimate(fee: float | None, area: float | None, rate: float,
                    cfg: AppConfig) -> tuple[float, bool]:  # fmt: skip
    """(czynsz, szacowany): podany i realny albo metraż × stawka (bez metrażu: 0)."""
    f = known_fee(fee, area, cfg)
    if f is not None:
        return f, False
    return (float(area) * rate if area else 0.0), True


def fee_rate(cfg: AppConfig, inputs: dict[str, Any] | None) -> float:
    """Stawka zł/m² szacunku czynszu z wejść bieżącej analizy albo z konfiguracji."""
    rate = (inputs or {}).get("admin_fee_rate_m2")
    return float(rate) if rate is not None else cfg.income.admin_fee_per_m2_default


def rental_fee_view(
    rent: float | None,
    fee: float | None,
    area: float | None,
    target_area: float | None,
    rate: float,
    cfg: AppConfig,
) -> dict[str, Any]:
    """Pola do tabel ofert najmu (RENT-04): czynsz użyty, czy szacowany, najem z czynszem."""
    used, est = fee_or_estimate(fee, area or target_area, rate, cfg)
    return {
        "admin_fee_used": used,
        "fee_estimated": est,
        "fee_rate_m2": rate,
        "rent_total": None if rent is None else rent + used,
    }


def loan_payment(principal: float, annual_pct: float, years: int) -> float:
    """Rata równa: kredyt × r / (1 − (1 + r)^−n), r = oprocentowanie/12, n = lata × 12."""
    n = years * 12
    r = annual_pct / 100 / 12
    if principal <= 0:
        return 0.0
    if r == 0:
        return principal / n
    return principal * r / (1 - (1 + r) ** -n)


def resolve_renovation(renovation: str | None, market: str | None) -> tuple[str, str | None]:
    """Stan do stawki remontu i ewentualne założenie (CALC-01)."""
    if renovation is not None:
        return renovation, None
    if market == "primary":
        return "developer", A_RENOVATION_DEVELOPER  # nowe mieszkania — stan deweloperski
    return "partial", A_RENOVATION


def broker_fee(broker: bool | None, fee_pct: float | None, c: Costs) -> tuple[float, str]:
    """Prowizja w % ceny i jej źródło: none / listing / default (CALC-01)."""
    if broker is False:
        return 0.0, "none"
    if fee_pct is not None:
        return fee_pct, "listing"  # z ogłoszenia — kwota końcowa
    return c.broker_fee_default_pct * (1 + c.broker_fee_vat_pct / 100), "default"


def compute(inp: CalcInputs, cfg: AppConfig) -> CalcResult:
    c, inc, loan = cfg.costs, cfg.income, loan_terms(inp, cfg)
    assumptions: list[str] = []

    if inp.renovation_cost_override is not None:
        renovation_cost = float(inp.renovation_cost_override)
    else:
        renovation, assumed = resolve_renovation(inp.renovation, inp.market)
        if assumed:
            assumptions.append(assumed)
        renovation_cost = inp.area_m2 * getattr(c.renovation_per_m2, renovation) * inp.share

    fee_pct, fee_source = broker_fee(inp.broker, inp.broker_fee_pct, c)
    if fee_source == "default" and inp.broker is None:
        assumptions.append(A_BROKER)
    broker_cost = inp.price * fee_pct / 100

    market = inp.market
    if market is None:
        market = "secondary"
        assumptions.append(A_MARKET)
    pcc_cost = inp.price * c.pcc_pct / 100 if market == "secondary" else 0.0
    notary_cost = inp.price * c.notary_pct / 100

    if inp.furnishing_cost_override is not None:
        furnishing_cost = float(inp.furnishing_cost_override)
    else:
        furnished = inp.furnished
        if furnished is None:
            furnished = False
            assumptions.append(A_FURNISHED)
        furnishing_cost = (
            0.0
            if furnished
            else (c.furnishing.fixed + c.furnishing.per_m2 * inp.area_m2) * inp.share
        )

    if inp.share < 1:
        assumptions.append(A_SHARE)
    total = inp.price + renovation_cost + broker_cost + pcc_cost + notary_cost + furnishing_cost
    loan_amount = inp.price * (1 - loan.down_payment_pct / 100)
    payment = loan_payment(loan_amount, loan.interest_pct, loan.years)
    commission = loan_amount * loan.commission_pct / 100  # płacona z góry ze środków własnych
    own_funds = total - loan_amount + commission

    res = CalcResult(
        renovation_cost=renovation_cost,
        broker_cost=broker_cost,
        pcc_cost=pcc_cost,
        notary_cost=notary_cost,
        furnishing_cost=furnishing_cost,
        total_investment=total,
        loan_amount=loan_amount,
        loan_monthly_payment=payment,
        own_funds=own_funds,
        loan_commission=commission,
        assumptions=assumptions,
    )
    if inp.monthly_rent is not None:
        gross = inp.monthly_rent * inp.share * 12 * (52 - inc.vacancy_weeks) / 52
        tax = gross * inc.rental_tax_pct / 100
        net = gross - tax
        res.annual_rent_gross = gross
        res.rental_tax = tax
        res.annual_rent_net = net
        res.roi_pct = net / total * 100 if total else None
        res.annual_cash_flow = net - 12 * payment
        res.cash_on_cash_pct = res.annual_cash_flow / own_funds * 100 if own_funds > 0 else None
    return res


@dataclass
class SplitResult:
    """CALC-12: wariant „po podziale na dwa lokale”."""

    monthly_rent: float  # przychód miesięczny = 2 × mediana z czynszem − czynsz mieszkania
    adaptation_cost: float
    total_investment: float  # inwestycja (CALC-01) + adaptacja
    annual_rent_gross: float
    annual_rent_net: float
    roi_pct: float | None
    # CALC-13: kredyt jak dla całego mieszkania (ta sama cena), środki własne z adaptacją
    own_funds: float = 0.0
    annual_cash_flow: float = 0.0
    cash_on_cash_pct: float | None = None


def adaptation_cost(area_m2: float, cfg: AppConfig, override: float | None = None) -> float:
    """Koszt adaptacji do podziału: nadpisanie albo `split.adaptation_cost` (stała + zł/m²)."""
    if override is not None:
        return float(override)
    a = cfg.split.adaptation_cost
    return a.fixed + a.per_m2 * area_m2


def compute_split(inp: CalcInputs, median_rent: float, cfg: AppConfig,
                  adaptation_override: float | None = None,
                  admin_fee: float = 0.0) -> SplitResult:  # fmt: skip
    """CALC-12: te same koszty zakupu co „całe”, przychód 2 × mediana najmu z czynszem − czynsz
    całego mieszkania (CALC-02), plus adaptacja."""
    from dataclasses import replace

    income = 2 * median_rent - admin_fee
    base = compute(replace(inp, monthly_rent=income), cfg)
    adapt = adaptation_cost(inp.area_m2, cfg, adaptation_override)
    total = base.total_investment + adapt
    net = base.annual_rent_net or 0.0
    own = total - base.loan_amount + base.loan_commission
    cash_flow = net - 12 * base.loan_monthly_payment
    return SplitResult(
        monthly_rent=income, adaptation_cost=adapt, total_investment=total,
        annual_rent_gross=base.annual_rent_gross or 0.0, annual_rent_net=net,
        roi_pct=net / total * 100 if total else None,
        own_funds=own, annual_cash_flow=cash_flow,
        cash_on_cash_pct=cash_flow / own * 100 if own > 0 else None,
    )  # fmt: skip


def discount_pct(price_m2: float | None, median_m2: float | None) -> float | None:
    """Rabat względem mediany (CALC-06): 1 − cena_m2 / mediana, w procentach."""
    if price_m2 is None or not median_m2:
        return None
    return (1 - price_m2 / median_m2) * 100


@dataclass(frozen=True)
class Opportunity:
    """CALC-07: dwa niezależne wskaźniki okazji — rabat vs oferty i rabat vs RCN."""

    offers: bool = False
    rcn: bool = False

    @property
    def any(self) -> bool:
        return self.offers or self.rcn

    @property
    def source(self) -> str | None:
        """`offers`, `rcn`, `offers+rcn` albo None (bez okazji)."""
        parts = [name for name, on in (("offers", self.offers), ("rcn", self.rcn)) if on]
        return "+".join(parts) or None


def opportunity(
    discount_vs_offers_pct: float | None,
    discount_vs_rcn_pct: float | None,
    rcn_sample_size: int | None,
    cfg: AppConfig,
    *,
    share: float = 1.0,
) -> Opportunity:
    """CALC-07: okazja z ofert i/lub z RCN (RCN tylko przy próbie ≥ rcn.min_samples).

    Udział (DATA-10) nigdy nie jest okazją."""
    if share < 1:
        return Opportunity()
    threshold = cfg.opportunity.discount_threshold_pct
    offers = discount_vs_offers_pct is not None and discount_vs_offers_pct >= threshold
    rcn = (
        discount_vs_rcn_pct is not None
        and (rcn_sample_size or 0) >= cfg.rcn.min_samples
        and discount_vs_rcn_pct >= threshold
    )
    return Opportunity(offers=offers, rcn=rcn)
