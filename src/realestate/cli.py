"""CLI (CLI-01). Tylko interfejs: wczytuje konfigurację i wywołuje warstwę usług (GEN-01).

Kody wyjścia: 0 OK, 1 błąd wykonania, 2 błędna konfiguracja, 3 komenda jeszcze niezaimplementowana.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, NoReturn

import typer

from realestate import __version__
from realestate.config import AppConfig, ConfigError, load_config, load_secrets
from realestate.logging_setup import setup_logging

if TYPE_CHECKING:
    from realestate.geo import Geocoder
    from realestate.llm import LlmProvider
    from realestate.services.scan import PageFetcher

EXIT_ERROR = 1
EXIT_CONFIG = 2
EXIT_NOT_IMPLEMENTED = 3

log = logging.getLogger("realestate.cli")

app = typer.Typer(
    help="RealEstate — wyszukiwanie ofert mieszkań i analiza opłacalności.",
    no_args_is_help=True,
    add_completion=False,
)
db_app = typer.Typer(help="Baza danych.", no_args_is_help=True)
config_app = typer.Typer(help="Konfiguracja.", no_args_is_help=True)
app.add_typer(db_app, name="db")
app.add_typer(config_app, name="config")


class _State:
    config_path: Path | None = None


state = _State()


def _version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    config: Annotated[
        Path | None,
        typer.Option(
            "--config",
            "-c",
            help="Plik konfiguracji (domyślnie REALESTATE_CONFIG lub ./config.yaml).",
        ),
    ] = None,
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Wersja.")
    ] = False,
) -> None:
    state.config_path = config


def _load() -> AppConfig:
    """Wczytaj konfigurację i skonfiguruj logi; błąd konfiguracji → kod 2."""
    try:
        cfg = load_config(state.config_path)
    except ConfigError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(EXIT_CONFIG) from e
    secrets = load_secrets(cfg.base_dir / ".env")
    setup_logging(cfg.log_dir, secrets.values())
    return cfg


def _fail(e: Exception) -> NoReturn:
    log.exception("command failed")
    typer.echo(f"Błąd: {e}", err=True)
    raise typer.Exit(EXIT_ERROR) from e


def make_fetcher(cfg: AppConfig) -> PageFetcher:
    """Pobieranie stron dla skanu (w testach podmieniane na atrapę)."""
    from realestate.fetch import Fetcher
    from realestate.fetch.browser import BrowserFetcher, profile_dir_for

    def browser(portal: str) -> BrowserFetcher:
        return BrowserFetcher(
            profile_dir_for(cfg.browser_profile_dir, portal), timeout_s=cfg.scan.timeout_s
        )

    return Fetcher(cfg.scan, browser_factory=browser)


def make_geocoder(cfg: AppConfig) -> Geocoder:
    """Geokoder Nominatim (w testach podmieniany na atrapę)."""
    from realestate.geo import Geocoder

    return Geocoder(cfg.geocode)


def make_llm_providers(cfg: AppConfig) -> list[LlmProvider]:
    """Dostawcy LLM: główny i zapasowy (w testach podmieniani na atrapy)."""
    from realestate.llm.registry import make_providers

    return make_providers(cfg, load_secrets(cfg.base_dir / ".env"))


def _close(*objs: object) -> None:
    for o in objs:
        close = getattr(o, "close", None)
        if close is not None:
            close()


def _not_implemented(command: str, stage: str) -> NoReturn:
    typer.echo(f"Komenda '{command}' nie jest jeszcze zaimplementowana — etap {stage}.", err=True)
    raise typer.Exit(EXIT_NOT_IMPLEMENTED)


# --- działające komendy -------------------------------------------------------


@config_app.command("check")
def config_check() -> None:
    """Sprawdź konfigurację i wypisz wartości efektywne (bez sekretów)."""
    cfg = _load()
    typer.echo(f"# plik bazowy: {cfg.base_dir}")
    typer.echo(cfg.model_dump_json(indent=2))
    typer.echo("Konfiguracja poprawna.")


@db_app.command("upgrade")
def db_upgrade() -> None:
    """Zastosuj migracje bazy (tworzy bazę, jeśli nie istnieje)."""
    cfg = _load()
    from realestate.services import db_admin

    try:
        cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
        db_admin.upgrade(cfg.db_url)
    except Exception as e:
        _fail(e)
    typer.echo(f"Baza aktualna: {cfg.db_path}")


@app.command()
def backup() -> None:
    """Kopia bazy z rotacją (OPS-03)."""
    cfg = _load()
    from realestate.services.backup import backup as do_backup

    try:
        res = do_backup(cfg.db_path, cfg.backup_dir, cfg.backup.keep_daily, cfg.backup.keep_monthly)
    except Exception as e:
        _fail(e)
    typer.echo(f"Kopia: {res.created} (usunięto starych: {len(res.removed)})")


@app.command()
def scan(
    profile: Annotated[str | None, typer.Option(help="Tylko ten profil.")] = None,
) -> None:
    """Skan ofert sprzedaży i najmu wg profili; lokalizacja ofert najmu."""
    cfg = _load()
    from realestate.db.session import engine_for, session_factory
    from realestate.services import db_admin
    from realestate.services.scan import UnknownProfile
    from realestate.services.scan import scan as do_scan

    fetcher = make_fetcher(cfg)
    geocoder = make_geocoder(cfg)
    engine = engine_for(cfg)
    try:
        db_admin.upgrade(cfg.db_url)
        with session_factory(engine)() as session:
            res = do_scan(session, cfg, fetcher, profile=profile, geocoder=geocoder)
    except UnknownProfile as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(EXIT_CONFIG) from e
    except Exception as e:
        _fail(e)
    finally:
        _close(fetcher, geocoder)
        engine.dispose()
    typer.echo(
        f"Strony wyników: {res.pages}\n"
        f"Nowe ogłoszenia: {res.new}\n"
        f"Zaktualizowane: {res.updated}\n"
        f"Zmiany cen: {res.price_changes}\n"
        f"Odrzucone przez filtr: {res.filtered_out}\n"
        f"Dezaktywowane: {res.deactivated}\n"
        f"Szczegóły pobrane: {res.details_fetched} (w kolejce: {res.details_pending})"
    )
    if res.rent_scanned:
        typer.echo(
            f"Najem — nowe: {res.rentals_new}, zaktualizowane: {res.rentals_updated}, "
            f"zmiany cen: {res.rentals_price_changes}, dezaktywowane: {res.rentals_deactivated}\n"
            f"Najem — zlokalizowane: {res.rentals_located} "
            f"(strony ofert: {res.rentals_map_fetched}, zapytania Nominatim: "
            f"{res.geocode_requests}, w kolejce: {res.rentals_locate_pending})"
        )
    for s in res.skipped_profiles:
        typer.echo(f"Pominięto: {s}")
    if res.errors:
        typer.echo(f"Błędy ({len(res.errors)}):", err=True)
        for e in res.errors:
            typer.echo(f"  {e}", err=True)
        raise typer.Exit(EXIT_ERROR)


@app.command("browser-login")
def browser_login(
    portal: Annotated[str, typer.Option(help="Portal.")] = "otodom",
) -> None:
    """Widoczna przeglądarka z trwałym profilem — ręczne przejście testu (SCAN-09).

    Okno otwiera stronę portalu; po przejściu testu lub akceptacji cookies zamknij okno.
    """
    cfg = _load()
    from realestate.fetch.browser import PORTAL_HOME, profile_dir_for
    from realestate.fetch.browser import browser_login as do_login

    if portal not in PORTAL_HOME:
        typer.echo(f"Nieznany portal: {portal} (znane: {', '.join(PORTAL_HOME)})", err=True)
        raise typer.Exit(EXIT_CONFIG)
    profile_dir = profile_dir_for(cfg.browser_profile_dir, portal)
    typer.echo(f"Otwieram przeglądarkę (profil: {profile_dir}). Zamknij okno, gdy skończysz.")
    try:
        do_login(profile_dir, portal)
    except Exception as e:
        _fail(e)
    typer.echo("Zamknięto przeglądarkę — profil zapisany.")


# --- komendy kolejnych etapów -------------------------------------------------


@app.command()
def analyze(
    property: Annotated[int | None, typer.Option("--property", help="ID nieruchomości.")] = None,
    force: Annotated[bool, typer.Option(help="Wymuś ponowną analizę (z --property).")] = False,
) -> None:
    """Analiza ogłoszeń przez LLM i geokodowanie nieruchomości."""
    cfg = _load()
    if force and property is None:
        typer.echo("--force wymaga --property ID", err=True)
        raise typer.Exit(EXIT_CONFIG)
    from realestate.db.session import engine_for, session_factory
    from realestate.llm.claude_cli import token_expiry_warning
    from realestate.services import db_admin
    from realestate.services.analyze import NotPending, UnknownProperty
    from realestate.services.analyze import analyze as do_analyze

    warning = token_expiry_warning(
        load_secrets(cfg.base_dir / ".env").claude_token_created, _today()
    )
    if warning:
        typer.echo(f"Uwaga: {warning}", err=True)
    providers = make_llm_providers(cfg)
    geocoder = make_geocoder(cfg)
    engine = engine_for(cfg)
    try:
        db_admin.upgrade(cfg.db_url)
        with session_factory(engine)() as session:
            res = do_analyze(session, cfg, providers, geocoder, property_id=property, force=force)
    except (UnknownProperty, NotPending) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(EXIT_CONFIG) from e
    except Exception as e:
        _fail(e)
    finally:
        _close(geocoder)
        engine.dispose()
    typer.echo(
        f"Przeanalizowane: {res.analyzed}\n"
        f"Odpowiedź niepoprawna (do ręcznego uzupełnienia): {res.failed}\n"
        f"W kolejce: {res.pending} (czekają na szczegóły ze skanu: {res.waiting_for_details})\n"
        f"Zlokalizowane: {res.geocoded} (zapytania Nominatim: {res.geocode_requests}, "
        f"bez lokalizacji: {res.no_location})"
    )
    for sw in res.provider_switches:
        typer.echo(f"Przełączono dostawcę LLM: {sw}")
    if res.errors:
        typer.echo(f"Błędy ({len(res.errors)}):", err=True)
        for e in res.errors:
            typer.echo(f"  {e}", err=True)
        raise typer.Exit(EXIT_ERROR)


def _today():
    from datetime import date

    return date.today()


@app.command()
def recalc(
    property: Annotated[int | None, typer.Option("--property", help="ID nieruchomości.")] = None,
    all_: Annotated[bool, typer.Option("--all", help="Wszystkie nieruchomości.")] = False,
) -> None:
    """Przeliczenie opłacalności."""
    _not_implemented("recalc", "E1.5")


@app.command("rcn-sync")
def rcn_sync(
    file: Annotated[Path | None, typer.Option(help="Import z pliku GeoPackage/GeoParquet.")] = None,
) -> None:
    """Synchronizacja Rejestru Cen Nieruchomości."""
    _not_implemented("rcn-sync", "E2")


@app.command()
def report(
    criteria: Annotated[list[Path] | None, typer.Option(help="Pliki kryteriów.")] = None,
    dry_run: Annotated[bool, typer.Option(help="Zapisz HTML zamiast wysyłać.")] = False,
) -> None:
    """Raport e-mail."""
    _not_implemented("report", "E2")


@app.command()
def run() -> None:
    """Całość: scan → analyze → recalc → report."""
    _not_implemented("run", "E1.5/E2")


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Adres nasłuchu.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port.")] = 8000,
) -> None:
    """Strona WWW i REST API."""
    _not_implemented("serve", "E1.6")


if __name__ == "__main__":
    app()
