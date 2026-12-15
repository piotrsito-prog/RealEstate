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


# --- kroki przebiegu (wspólne dla komend i `run`) --------------------------------


def _session(cfg: AppConfig):
    """Silnik i fabryka sesji po migracjach."""
    from realestate.db.session import engine_for, session_factory
    from realestate.services import db_admin

    engine = engine_for(cfg)
    db_admin.upgrade(cfg.db_url)
    return engine, session_factory(engine)


def _print_errors(errors: list[str]) -> None:
    if errors:
        typer.echo(f"Błędy ({len(errors)}):", err=True)
        for e in errors:
            typer.echo(f"  {e}", err=True)


def _scan_step(session, cfg: AppConfig, profile: str | None):
    from realestate.services.scan import scan as do_scan

    fetcher = make_fetcher(cfg)
    geocoder = make_geocoder(cfg)
    try:
        res = do_scan(session, cfg, fetcher, profile=profile, geocoder=geocoder)
    finally:
        _close(fetcher, geocoder)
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
    _print_errors(res.errors)
    return res


def _analyze_step(session, cfg: AppConfig, property_id: int | None = None, force: bool = False):
    from realestate.llm.claude_cli import token_expiry_warning
    from realestate.services.analyze import analyze as do_analyze

    created = load_secrets(cfg.base_dir / ".env").claude_token_created
    warning = token_expiry_warning(created, _today())
    if warning:
        typer.echo(f"Uwaga: {warning}", err=True)
    providers = make_llm_providers(cfg)
    geocoder = make_geocoder(cfg)
    try:
        res = do_analyze(session, cfg, providers, geocoder, property_id=property_id, force=force)
    finally:
        _close(geocoder)
    typer.echo(
        f"Przeanalizowane: {res.analyzed}\n"
        f"Odpowiedź niepoprawna (do ręcznego uzupełnienia): {res.failed}\n"
        f"W kolejce: {res.pending} (czekają na szczegóły ze skanu: {res.waiting_for_details})\n"
        f"Zlokalizowane: {res.geocoded} (zapytania Nominatim: {res.geocode_requests}, "
        f"bez lokalizacji: {res.no_location})"
    )
    for sw in res.provider_switches:
        typer.echo(f"Przełączono dostawcę LLM: {sw}")
    _print_errors(res.errors)
    return res


def _recalc_step(session, cfg: AppConfig, ids=None, *, any_state: bool = False):
    from realestate.services.recalc import recalc as do_recalc

    res = do_recalc(session, cfg, ids, any_state=any_state)
    typer.echo(
        f"Przeliczone: {res.computed} (bez ceny/metrażu: {res.skipped}), "
        f"okazje: {res.opportunities}, dopasowania najmu: +{res.links_added}/-{res.links_removed}"
    )
    _print_errors(res.errors)
    return res


def _ids_after_scan(res) -> list[int] | None:
    """CALC-08: zmiana ofert najmu → wszystkie; zmiana cen → te nieruchomości."""
    return None if res.rentals_changed else sorted(res.changed_property_ids)


def _today():
    from datetime import date

    return date.today()


@app.command()
def scan(
    profile: Annotated[str | None, typer.Option(help="Tylko ten profil.")] = None,
) -> None:
    """Skan ofert sprzedaży i najmu wg profili, lokalizacja najmu, przeliczenie zmienionych."""
    cfg = _load()
    from realestate.services.scan import UnknownProfile

    ok = True
    engine = None
    try:
        engine, factory = _session(cfg)
        with factory() as session:
            res = _scan_step(session, cfg, profile)
            rec = _recalc_step(session, cfg, _ids_after_scan(res))
            ok = res.ok and not rec.errors
    except UnknownProfile as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(EXIT_CONFIG) from e
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if not ok:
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
    """Analiza ogłoszeń przez LLM, geokodowanie i przeliczenie przeanalizowanych."""
    cfg = _load()
    if force and property is None:
        typer.echo("--force wymaga --property ID", err=True)
        raise typer.Exit(EXIT_CONFIG)
    from realestate.services.analyze import NotPending, UnknownProperty

    engine = None
    try:
        engine, factory = _session(cfg)
        with factory() as session:
            res = _analyze_step(session, cfg, property, force)
            rec = _recalc_step(session, cfg, sorted(res.analyzed_ids))
    except (UnknownProperty, NotPending) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(EXIT_CONFIG) from e
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if res.errors or rec.errors:
        raise typer.Exit(EXIT_ERROR)


@app.command()
def recalc(
    property: Annotated[int | None, typer.Option("--property", help="ID nieruchomości.")] = None,
    all_: Annotated[bool, typer.Option("--all", help="Wszystkie (domyślnie).")] = False,
) -> None:
    """Przeliczenie opłacalności: dopasowanie najmu, ROI, kredyt, rabat, okazje."""
    cfg = _load()
    if property is not None and all_:
        typer.echo("Podaj --property albo --all", err=True)
        raise typer.Exit(EXIT_CONFIG)
    from realestate.db.models import Property

    engine = None
    missing = False
    try:
        engine, factory = _session(cfg)
        with factory() as session:
            if property is not None and session.get(Property, property) is None:
                missing = True
            elif property is not None:
                res = _recalc_step(session, cfg, [property], any_state=True)
            else:
                res = _recalc_step(session, cfg, None)
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if missing:
        typer.echo(f"Brak nieruchomości {property}", err=True)
        raise typer.Exit(EXIT_CONFIG)
    if res.errors:
        raise typer.Exit(EXIT_ERROR)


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
    """Całość: scan, analyze, recalc --all (raport — E2). Kroki wykonują się mimo błędów."""
    cfg = _load()
    ok = True
    engine = None
    try:
        engine, factory = _session(cfg)
        with factory() as session:
            steps = [
                ("scan", lambda: _scan_step(session, cfg, None)),
                ("analyze", lambda: _analyze_step(session, cfg)),
                ("recalc", lambda: _recalc_step(session, cfg, None)),
            ]
            for title, step in steps:
                typer.echo(f"== {title} ==")
                try:
                    res = step()
                except Exception as e:
                    log.exception("krok %s", title)
                    typer.echo(f"Błąd kroku {title}: {e}", err=True)
                    session.rollback()
                    ok = False
                    continue
                ok = ok and not res.errors
            typer.echo("== report == pominięty — etap E2")
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if not ok:
        raise typer.Exit(EXIT_ERROR)


@app.command()
def serve(
    host: Annotated[str | None, typer.Option(help="Adres nasłuchu (domyślnie web.host).")] = None,
    port: Annotated[int | None, typer.Option(help="Port (domyślnie web.port).")] = None,
) -> None:
    """Strona WWW i REST API (/api/v1, dokumentacja /docs)."""
    cfg = _load()
    import uvicorn

    from realestate.web import create_app

    h, p = host or cfg.web.host, port or cfg.web.port
    try:
        app_ = create_app(cfg)
    except Exception as e:
        _fail(e)
    typer.echo(f"Strona: http://{h}:{p}/  (Ctrl+C - koniec)")
    uvicorn.run(app_, host=h, port=p, log_level="warning")


if __name__ == "__main__":
    app()
