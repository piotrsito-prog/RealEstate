"""Konfiguracja aplikacji (CFG-01, CFG-02, CFG-03).

`config.yaml` → `AppConfig` (walidacja pydantic), sekrety z `.env`/środowiska → `Secrets`.
Względne ścieżki w konfiguracji są liczone względem katalogu pliku konfiguracji.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

CONFIG_ENV_VAR = "REALESTATE_CONFIG"
PLACEHOLDERS = frozenset({"", "????"})
DEFAULT_CONFIG_FILE = "config.yaml"

NonNeg = Annotated[float, Field(ge=0)]
Pct = Annotated[float, Field(ge=0, le=100)]
PosInt = Annotated[int, Field(gt=0)]


class ConfigError(Exception):
    """Błąd wczytania lub walidacji konfiguracji — komunikat wskazuje pole."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Paths(_Strict):
    db_path: Path = Path("data/realestate.db")
    log_dir: Path = Path("logs")
    browser_profile_dir: Path = Path("browser-profile")
    criteria_dir: Path = Path("criteria")
    snapshot_dir: Path = Path("data/snapshots")


class SearchProfile(_Strict):
    name: str = Field(min_length=1)
    portals: list[Literal["otodom", "olx", "adresowo", "oferty_net"]] = Field(
        default_factory=lambda: ["otodom"]
    )
    transaction: Literal["sale", "rent"]
    city: str = "Warszawa"
    districts: list[str] = Field(default_factory=list)
    price_min: NonNeg | None = None
    price_max: NonNeg | None = None
    price_m2_min: NonNeg | None = None
    price_m2_max: NonNeg | None = None
    area_min: NonNeg | None = None
    area_max: NonNeg | None = None
    rooms_min: PosInt | None = None
    rooms_max: PosInt | None = None
    max_age_days: PosInt | None = None
    max_pages: PosInt = 5
    #: pomijani ogłoszeniodawcy (SCAN-13): w adresie, gdy portal ma filtr (Oferty.net), i lokalnie,
    #: gdy portal podaje typ ogłoszeniodawcy w wynikach
    exclude_owner: list[Literal["private", "agency", "developer", "municipality"]] = Field(
        default_factory=list
    )
    enabled: bool = True

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        for lo, hi in [
            ("price_min", "price_max"),
            ("price_m2_min", "price_m2_max"),
            ("area_min", "area_max"),
            ("rooms_min", "rooms_max"),
        ]:
            a, b = getattr(self, lo), getattr(self, hi)
            if a is not None and b is not None and a > b:
                raise ValueError(f"{lo} > {hi}")
        return self


class RenovationRates(_Strict):
    full: NonNeg = 3000
    partial: NonNeg = 1200
    ready: NonNeg = 0
    developer: NonNeg = 2500


class Furnishing(_Strict):
    fixed: NonNeg = 30000
    per_m2: NonNeg = 300


class Costs(_Strict):
    renovation_per_m2: RenovationRates = Field(default_factory=RenovationRates)
    furnishing: Furnishing = Field(default_factory=Furnishing)
    broker_fee_default_pct: Pct = 1.5
    broker_fee_vat_pct: Pct = 23
    pcc_pct: Pct = 2
    notary_pct: Pct = 1.5


class Income(_Strict):
    vacancy_weeks: Annotated[float, Field(ge=0, le=52)] = 1
    rental_tax_pct: Pct = 8.5
    # CALC-02, RENT-04: czynsz administracyjny — stawka zapasowa (zł/m²) do szacunku, gdy oferta
    # go nie podaje, i górna granica zł/m², powyżej której podana wartość jest uznana za błędną
    admin_fee_per_m2_default: Annotated[float, Field(ge=0, le=200)] = 18
    admin_fee_max_per_m2: Annotated[float, Field(gt=0, le=500)] = 60


class Loan(_Strict):
    down_payment_pct: Pct = 20
    interest_pct: Pct = 7.0
    years: Annotated[int, Field(gt=0, le=50)] = 25
    commission_pct: Annotated[float, Field(ge=0, le=10)] = 0  # prowizja banku (% kredytu)


class RentalMatch(_Strict):
    radius_m: PosInt = 1000  # promień maksymalny (ostatni krok)
    # kroki promienia (RENT-03): bierzemy najmniejszy, w którym jest step_min_samples ofert;
    # kroki >= radius_m są pomijane, radius_m jest zawsze ostatnim krokiem
    radius_steps_m: list[PosInt] = Field(default_factory=lambda: [500])
    step_min_samples: PosInt = 10
    area_tolerance_pct: Pct = 20
    rooms_tolerance: Annotated[int, Field(ge=0)] = 1
    min_samples: PosInt = 3
    map_radius_m: PosInt = 4000  # mapa ofert najmu na szczegółach (WEB-12)


class Rental(_Strict):
    inactive_after_days: PosInt = 7
    history_days: PosInt = 90


class Opportunity(_Strict):
    discount_threshold_pct: Pct = 10
    min_offer_samples: PosInt = 5  # min. ofert w dzielnicy do rabatu vs oferty (CALC-06)


# Warszawa + powiaty ościenne (zweryfikowane rekordami ms:lokale 2026-12-16, knowledge/rcn.md)
DEFAULT_RCN_TERYT = ("1465", "1405", "1408", "1412", "1414", "1417", "1418", "1421", "1432", "1434")


class Rcn(_Strict):
    """Rejestr Cen Nieruchomości (RCN-01..05)."""

    # powiaty (TERYT): Warszawa + ościenne — nazwy w config.example.yaml
    teryt: list[Annotated[str, Field(pattern=r"^\d{4}$")]] = Field(
        default_factory=lambda: list(DEFAULT_RCN_TERYT), min_length=1
    )
    radius_steps_m: list[PosInt] = Field(default_factory=lambda: [500, 1000, 2000], min_length=1)
    months: PosInt = 24  # okno transakcji w porównaniu (RCN-03)
    sync_months: PosInt = 24  # okno aktów pobieranych przez rcn-sync (RCN-01)
    area_tolerance_pct: Pct = 30
    min_samples: PosInt = 5
    transaction_types: list[str] = Field(default_factory=lambda: ["wolnyRynek"])
    outlier_pct: Annotated[float, Field(ge=0, lt=50)] = 1  # odstające: poza 1.–99. percentylem
    wfs_url: str = "https://mapy.geoportal.gov.pl/wss/service/rcn"
    page_size: Annotated[int, Field(gt=0, le=5000)] = 1000
    max_geocode_per_run: Annotated[int, Field(ge=0)] = 300  # LOK_ADRES bez punktu → Nominatim

    @field_validator("radius_steps_m")
    @classmethod
    def _ascending(cls, v: list[int]) -> list[int]:
        if v != sorted(set(v)):
            raise ValueError("radius_steps_m: kroki rosnące, bez powtórzeń")
        return v

    @model_validator(mode="after")
    def _sync_window(self) -> Self:
        if self.sync_months < self.months:
            raise ValueError("sync_months < months — porównanie nie miałoby danych")
        return self


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class Scan(_Strict):
    delay_s: tuple[NonNeg, NonNeg] = (2, 5)
    fetch_phones: bool = True  # „pokaż numer” portalu, gdy wtyczka to umie (SCAN-06)
    phones_from_description: bool = True  # numer komórkowy z opisu ogłoszenia (SCAN-06)
    max_details_per_run: Annotated[int, Field(ge=0)] = 150
    max_rental_details_per_run: Annotated[int, Field(ge=0)] = 100
    timeout_s: Annotated[float, Field(gt=0)] = 30
    max_retries: Annotated[int, Field(ge=0, le=10)] = 3
    user_agent: str = DEFAULT_USER_AGENT

    @model_validator(mode="after")
    def _delay(self) -> Self:
        if self.delay_s[0] > self.delay_s[1]:
            raise ValueError("delay_s: min > max")
        return self


class ScanStats(_Strict):
    """Wnioski ze statystyk skanów (SCAN-11, WEB-20) — progi reguł."""

    lookback_runs: PosInt = 5  # ostatnie skany pary (portal, profil) brane do wniosków
    known_share_high_pct: Pct = 90  # D/(N-F) — okno za długie
    filtered_share_high_pct: Pct = 90  # F/N — filtr portalu nieskuteczny
    cross_share_high_pct: Pct = 90  # S/(S+W) — portal powiela inne
    no_new_runs: PosInt = 5  # skany sprzedaży bez nowych — portal nic nie wnosi
    no_price_change_runs: PosInt = 10  # skany bez zmian cen — możliwa regresja parsera
    min_known_for_price_check: PosInt = 100  # D1 łącznie, od którego brak P jest podejrzany


class Merge(_Strict):
    """Kandydaci do scalenia (DATA-07)."""

    enabled: bool = True
    require_contact: bool = True  # wspólny telefon lub biuro/agent
    area_tolerance_m2: NonNeg = 0.5
    price_tolerance_pct: Pct = 3
    max_distance_m: NonNeg = 150
    auto: bool = True  # DATA-12: scalanie automatyczne pewnych duplikatów
    auto_area_tolerance_m2: NonNeg = 0.01


LlmProvider = Literal["claude_cli", "anthropic_api", "google"]


class Llm(_Strict):
    provider: LlmProvider = "claude_cli"
    fallback_provider: LlmProvider | None = None
    max_per_run: PosInt = 100
    model: str = Field(default="haiku", min_length=1)  # claude_cli: alias lub pełna nazwa
    timeout_s: Annotated[float, Field(gt=0)] = 180
    command: str = Field(default="claude", min_length=1)  # program Claude Code
    floorplan_model: str = Field(default="sonnet", min_length=1)  # ocena rzutu (LLM-08)
    # automat (run/cron, analyze bez opcji): kolejka + oferty z ostatnich N godzin (LLM-06)
    auto_since_hours: Annotated[int, Field(ge=1, le=24 * 365)] = 24


class Split(_Strict):
    """Potencjał podziału z rzutu (LLM-08, CALC-11)."""

    area_min_m2: NonNeg = 45
    area_max_m2: NonNeg = 80
    floorplan_in_analyze: bool = True  # analyze ocenia też rzuty przeanalizowanych (CLI, zadania)
    # RENT-06, CALC-12: przychód po podziale na dwa lokale
    rent_min_area_m2: NonNeg = 45  # wariant liczony dla metrażu powyżej progu
    adaptation_cost: Furnishing = Field(
        default_factory=lambda: Furnishing(fixed=40000, per_m2=0)
    )  # kwota stała + zł/m² (nadpisywana dla nieruchomości)

    @model_validator(mode="after")
    def _range(self) -> Self:
        if self.area_min_m2 > self.area_max_m2:
            raise ValueError("area_min_m2 > area_max_m2")
        return self


class Geocode(_Strict):
    min_interval_s: Annotated[float, Field(ge=1)] = 1
    user_agent: str = Field(default="realestate-personal-tool", min_length=1)
    base_url: str = "https://nominatim.openstreetmap.org"
    timeout_s: Annotated[float, Field(gt=0)] = 20
    max_requests_per_run: Annotated[int, Field(ge=0)] = 1000
    portal_max_radius_m: NonNeg = 500


class Ui(_Strict):
    new_badge_days: PosInt = 3
    price_drop_days: PosInt = 14  # flaga „obniżka” na liście (WEB-01)
    page_size: Annotated[int, Field(gt=0, le=500)] = 50


class MapCfg(_Strict):
    poi_radius_m: PosInt = 1000  # punkty okolicy z Overpass na mapach (WEB-14)


DEFAULT_ALLOWED_NETWORKS = (
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "::1/128",
    "fe80::/10",
)


class Web(_Strict):
    host: str = "127.0.0.1"  # 0.0.0.0 lub "lan" = dostęp z LAN (decyzja 0008, WEB-19)
    port: Annotated[int, Field(gt=0, lt=65536)] = 8000
    allowed_networks: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWED_NETWORKS))

    @field_validator("allowed_networks")
    @classmethod
    def _networks(cls, v: list[str]) -> list[str]:
        import ipaddress

        for s in v:
            try:
                ipaddress.ip_network(s.strip(), strict=False)
            except ValueError as e:
                raise ValueError(f"niepoprawna sieć {s!r}: {e}") from None
        return v


class Report(_Strict):
    top_n: PosInt = 10
    recipients: list[str] = Field(default_factory=list)
    criteria_files: list[Path] = Field(default_factory=list)
    send_empty: bool = True


class Jobs(_Strict):
    lock_timeout_h: Annotated[float, Field(gt=0)] = 6  # blokada starsza = osierocona (JOB-02)


class Backup(_Strict):
    dir: Path = Path("backups")
    keep_daily: Annotated[int, Field(ge=0)] = 14
    keep_monthly: Annotated[int, Field(ge=0)] = 6


class AppConfig(_Strict):
    paths: Paths = Field(default_factory=Paths)
    search_profiles: list[SearchProfile] = Field(default_factory=list)
    costs: Costs = Field(default_factory=Costs)
    income: Income = Field(default_factory=Income)
    loan: Loan = Field(default_factory=Loan)
    rental_match: RentalMatch = Field(default_factory=RentalMatch)
    rental: Rental = Field(default_factory=Rental)
    listing_inactive_after_days: PosInt = 7
    opportunity: Opportunity = Field(default_factory=Opportunity)
    rcn: Rcn = Field(default_factory=Rcn)
    scan: Scan = Field(default_factory=Scan)
    scan_stats: ScanStats = Field(default_factory=ScanStats)
    merge: Merge = Field(default_factory=Merge)
    llm: Llm = Field(default_factory=Llm)
    split: Split = Field(default_factory=Split)
    geocode: Geocode = Field(default_factory=Geocode)
    ui: Ui = Field(default_factory=Ui)
    web: Web = Field(default_factory=Web)
    map: MapCfg = Field(default_factory=MapCfg)
    report: Report = Field(default_factory=Report)
    backup: Backup = Field(default_factory=Backup)
    jobs: Jobs = Field(default_factory=Jobs)

    # katalog bazowy dla ścieżek względnych (ustawiany przy wczytaniu)
    base_dir: Path = Field(default_factory=Path.cwd, exclude=True)
    # plik, z którego wczytano konfigurację (zadania w tle uruchamiane z WWW)
    config_file: Path | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def _unique_profiles(self) -> Self:
        names = [p.name for p in self.search_profiles]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"search_profiles: powtórzone nazwy {dupes}")
        return self

    def resolve(self, path: Path) -> Path:
        """Ścieżka z konfiguracji → ścieżka bezwzględna."""
        return path if path.is_absolute() else (self.base_dir / path)

    @property
    def db_path(self) -> Path:
        return self.resolve(self.paths.db_path)

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"

    @property
    def log_dir(self) -> Path:
        return self.resolve(self.paths.log_dir)

    @property
    def backup_dir(self) -> Path:
        return self.resolve(self.backup.dir)

    @property
    def snapshot_dir(self) -> Path:
        return self.resolve(self.paths.snapshot_dir)

    @property
    def criteria_dir(self) -> Path:
        return self.resolve(self.paths.criteria_dir)

    @property
    def browser_profile_dir(self) -> Path:
        return self.resolve(self.paths.browser_profile_dir)


class Secrets(BaseSettings):
    """Sekrety z `.env` lub środowiska (CFG-03). Nigdy nie logowane."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gmail_app_password: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None
    claude_code_oauth_token: SecretStr | None = None
    claude_token_created: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _placeholder_is_missing(cls, v: object) -> object:
        """Puste i zastępcze wartości (`????`) w .env oznaczają brak sekretu."""
        if isinstance(v, str) and v.strip() in PLACEHOLDERS:
            return None
        return v

    def values(self) -> list[str]:
        """Niepuste wartości sekretów — do maskowania w logach."""
        out = []
        for name in type(self).model_fields:
            v = getattr(self, name)
            if isinstance(v, SecretStr) and v.get_secret_value():
                out.append(v.get_secret_value())
        return out


def config_path(explicit: Path | None = None) -> Path:
    """`--config` > zmienna REALESTATE_CONFIG > ./config.yaml."""
    if explicit is not None:
        return explicit
    env = os.environ.get(CONFIG_ENV_VAR)
    return Path(env) if env else Path(DEFAULT_CONFIG_FILE)


def _format_errors(err: ValidationError) -> str:
    lines = []
    for e in err.errors():
        loc = ".".join(str(p) for p in e["loc"]) or "(całość)"
        lines.append(f"  {loc}: {e['msg']}")
    return "Błędna konfiguracja:\n" + "\n".join(lines)


def load_config(path: Path | None = None) -> AppConfig:
    p = config_path(path)
    if not p.is_file():
        raise ConfigError(f"Brak pliku konfiguracji: {p} (skopiuj config.example.yaml)")
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"Błąd składni YAML w {p}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{p}: oczekiwano mapy klucz-wartość na najwyższym poziomie")
    try:
        cfg = AppConfig.model_validate(data)
    except ValidationError as e:
        raise ConfigError(_format_errors(e)) from e
    cfg.base_dir = p.resolve().parent
    cfg.config_file = p.resolve()
    return cfg


def load_secrets(env_file: Path | None = None) -> Secrets:
    if env_file is not None:
        return Secrets(_env_file=env_file)  # type: ignore[call-arg]
    return Secrets()
