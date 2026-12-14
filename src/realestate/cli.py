"""CLI (CLI-01). Tylko interfejs: wczytuje konfigurację i wywołuje warstwę usług (GEN-01).

Kody wyjścia: 0 OK, 1 błąd wykonania, 2 błędna konfiguracja, 3 komenda jeszcze niezaimplementowana.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from realestate import __version__
from realestate.config import AppConfig, ConfigError, load_config, load_secrets
from realestate.logging_setup import setup_logging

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


# --- komendy kolejnych etapów -------------------------------------------------


@app.command()
def scan(
    profile: Annotated[str | None, typer.Option(help="Tylko ten profil.")] = None,
) -> None:
    """Skan ofert sprzedaży i najmu wg profili."""
    _not_implemented("scan", "E1.2/E1.3")


@app.command()
def analyze(
    property: Annotated[int | None, typer.Option("--property", help="ID nieruchomości.")] = None,
    force: Annotated[bool, typer.Option(help="Wymuś ponowną analizę.")] = False,
) -> None:
    """Analiza ogłoszeń przez LLM i geokodowanie."""
    _not_implemented("analyze", "E1.4")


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


@app.command("browser-login")
def browser_login(
    portal: Annotated[str, typer.Option(help="Portal.")] = "otodom",
) -> None:
    """Widoczna przeglądarka z trwałym profilem — ręczne przejście testu (SCAN-09)."""
    _not_implemented("browser-login", "E1.2")


if __name__ == "__main__":
    app()
