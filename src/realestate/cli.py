"""CLI (CLI-01). Tylko interfejs: wczytuje konfigurację i wywołuje warstwę usług (GEN-01).

Kody wyjścia: 0 OK, 1 błąd wykonania, 2 błędna konfiguracja, 3 komenda jeszcze niezaimplementowana.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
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
merge_app = typer.Typer(help="Kandydaci do scalenia (DATA-07).", no_args_is_help=True)
app.add_typer(merge_app, name="merge")


class _State:
    config_path: Path | None = None
    trigger: str = "cli"
    job_id: int | None = None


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
    trigger: Annotated[
        str, typer.Option(help="Wyzwalacz przebiegu w historii: cli, cron, web.")
    ] = "cli",
    job_id: Annotated[
        int | None, typer.Option(help="Przejmij przebieg założony przez stronę WWW.", hidden=True)
    ] = None,
) -> None:
    if trigger not in ("cli", "cron", "web"):
        raise typer.BadParameter("--trigger: cli, cron albo web")
    state.config_path = config
    state.trigger = trigger
    state.job_id = job_id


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


def make_floorplan_assessor(cfg: AppConfig):
    """Ocena rzutów modelem z widzeniem (LLM-08; w testach podmieniana na atrapę)."""
    from realestate.services.floorplan import make_assessor

    return make_assessor(cfg, load_secrets(cfg.base_dir / ".env"))


def make_image_fetcher(cfg: AppConfig):
    """Pobieranie obrazków rzutów (w testach podmieniane na atrapę)."""
    from realestate.services.floorplan import ImageFetcher

    return ImageFetcher(cfg)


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


@db_app.command("refresh-details")
def db_refresh_details() -> None:
    """Uzupełnij ogrzewanie i stan wykończenia z zapisanych migawek ogłoszeń, przelicz.

    Bez sieci i bez LLM; dla danych zebranych przed E1.8 (DATA-09, SCAN-05).
    """
    cfg = _load()
    from realestate.services.scan import refresh_from_snapshots

    engine = None
    try:
        engine, factory = _session(cfg)
        with _job(cfg, factory, "recalc", ["db", "refresh-details"]) as t, factory() as session:
            ref = refresh_from_snapshots(session, cfg)
            t.add("refresh", ref)
            typer.echo(
                f"Migawki: {ref.listings}, uzupełnione nieruchomości: {ref.updated}, "
                f"brak pliku: {ref.missing}"
            )
            res = _recalc_step(session, cfg, None)
            t.add("recalc", res)
    except typer.Exit:
        raise
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    _print_errors(ref.errors)
    if ref.errors or res.errors:
        raise typer.Exit(EXIT_ERROR)


@app.command()
def backup() -> None:
    """Kopia bazy z rotacją (OPS-03)."""
    cfg = _load()
    from realestate.services.backup import backup as do_backup

    engine = None
    try:
        engine, factory = _session(cfg)
        with _job(cfg, factory, "backup", ["backup"]) as t:
            try:
                res = do_backup(
                    cfg.db_path, cfg.backup_dir, cfg.backup.keep_daily, cfg.backup.keep_monthly
                )
            except Exception as e:
                t.errors.append(f"kopia: {e}")
                _fail(e)
            t.summary["backup"] = {"created": str(res.created), "removed": len(res.removed)}
    finally:
        if engine is not None:
            engine.dispose()
    typer.echo(f"Kopia: {res.created} (usunięto starych: {len(res.removed)})")


# --- przebiegi zadań (JOB-01, JOB-02) -------------------------------------------------


class _Tracker:
    """Błędy, wynik i postęp bieżącego przebiegu."""

    def __init__(self, factory, run) -> None:
        self.factory = factory
        self.run_id = run.id
        self.errors: list[str] = []
        self.summary: dict = {}

    def add(self, name: str, res) -> None:
        self.errors.extend(getattr(res, "errors", []) or [])
        self.summary[name] = _summary(res)

    def progress(self, value: float) -> None:
        from realestate.db.models import JobRun
        from realestate.services import jobs

        with self.factory() as s:
            run = s.get(JobRun, self.run_id)
            if run is not None:
                jobs.set_progress(s, run, value)


def _summary(res) -> dict:
    import dataclasses

    if not dataclasses.is_dataclass(res):
        return {}
    out = {}
    for f in dataclasses.fields(res):
        if f.metadata.get("summary") is False:
            continue  # np. statystyka per portal — osobna tabela `scan_stat` (SCAN-11)
        v = getattr(res, f.name)
        out[f.name] = sorted(v) if isinstance(v, set) else v
    return out


@contextmanager
def _job(cfg: AppConfig, factory, kind: str, args: list[str]):
    """Przebieg z blokadą i zapisem w `job_run`; zajęta blokada → kod 1."""
    from realestate.db.models import JobKind, JobRun, JobTrigger
    from realestate.services import jobs

    with factory() as s:
        try:
            if state.job_id is not None:
                run = jobs.adopt(s, state.job_id)
            else:
                run = jobs.start(s, cfg, JobKind(kind), JobTrigger(state.trigger), args=args)
        except jobs.JobBusy as e:
            typer.echo(f"{e} (zadanie już trwa)", err=True)
            raise typer.Exit(EXIT_ERROR) from e
        except ValueError as e:
            typer.echo(str(e), err=True)
            raise typer.Exit(EXIT_ERROR) from e
    tracker = _Tracker(factory, run)
    secrets = load_secrets(cfg.base_dir / ".env").values()
    failed: str | None = None
    cancelled = False
    try:
        with jobs.job_logging(factory, run, secrets), jobs.cancellation(factory, run.id):
            yield tracker
    except jobs.JobCancelled:
        cancelled = True  # JOB-03: zatrzymanie na żądanie
    except typer.Exit as e:
        if e.exit_code and not tracker.errors:
            failed = f"kod wyjścia {e.exit_code}"
        raise
    except BaseException as e:
        failed = f"{type(e).__name__}: {e}"
        raise
    finally:
        with factory() as s:
            r = s.get(JobRun, tracker.run_id)
            if r is not None and cancelled:
                r.errors = [*(r.errors or []), *tracker.errors]
                r.summary = tracker.summary
                jobs.finish_cancelled(s, cfg, r)
            elif r is not None and not jobs.finish(
                s, r, errors=tracker.errors + ([failed] if failed else []),
                summary=tracker.summary, failed=failed is not None,
            ):  # fmt: skip
                # zatrzymanie zgłoszone po ostatnim punkcie kontrolnym — honorujemy je
                r.errors = [*(r.errors or []), *tracker.errors]
                r.summary = tracker.summary
                jobs.finish_cancelled(s, cfg, r)
                cancelled = True
    if cancelled:
        typer.echo("Przebieg zatrzymany na żądanie.", err=True)
        raise typer.Exit(EXIT_ERROR)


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


def _scan_step(session, cfg: AppConfig, profile: str | None, run_id: int | None = None):
    from realestate.services.scan import scan as do_scan

    fetcher = make_fetcher(cfg)
    geocoder = make_geocoder(cfg)
    try:
        res = do_scan(session, cfg, fetcher, profile=profile, geocoder=geocoder, run_id=run_id)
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
    if res.copies_linked or res.copies_skipped or res.rentals_copies_skipped:
        typer.echo(
            f"Kopie ogłoszeń Otodom na OLX — dołączone: {res.copies_linked}, "
            f"pominięte: {res.copies_skipped}, najem pominięty: {res.rentals_copies_skipped}"
        )
    typer.echo(
        f"Telefony — z opisu: {res.phones_from_description}, z portalu: {res.phones_fetched}; "
        f"kandydaci do scalenia: {res.merge_candidates}, scalone automatycznie: {res.auto_merged}"
    )
    for s in res.skipped_profiles:
        typer.echo(f"Pominięto: {s}")
    _print_errors(res.errors)
    return res


def _parse_local(text: str):
    """„RRRR-MM-DD GG[:MM]” (czas lokalny) → naiwny UTC; błąd → BadParameter."""
    from datetime import UTC, datetime

    t = text.strip().replace(" ", "T")
    if len(t) == 13:  # RRRR-MM-DDTGG
        t += ":00"
    try:
        local = datetime.fromisoformat(t)
    except ValueError as e:
        raise typer.BadParameter(f"--since: oczekiwano RRRR-MM-DD GG:MM, jest {text!r}") from e
    if local.tzinfo is None:
        local = local.astimezone()  # czas lokalny komputera
    return local.astimezone(UTC).replace(tzinfo=None)


def _selection(cfg: AppConfig, *, since: str | None = None, since_hours: int | None = None,
               queue_only: bool = False, include_analyzed: bool = False,
               all_pending: bool = False):  # fmt: skip
    """Wybór ofert do analizy (LLM-06); domyślnie kolejka + ostatnie llm.auto_since_hours."""
    from datetime import timedelta

    from realestate.db.base import utcnow
    from realestate.services.analyze import Selection

    if queue_only:
        return Selection(window=False)
    if all_pending:
        start = None
    elif since is not None:
        start = _parse_local(since)
    else:
        hours = since_hours if since_hours is not None else cfg.llm.auto_since_hours
        start = utcnow() - timedelta(hours=hours)
    return Selection(since=start, include_analyzed=include_analyzed)


def _describe(sel) -> str:
    from datetime import UTC

    if not sel.window:
        return "tylko kolejka"
    what = "także przeanalizowane" if sel.include_analyzed else "nieprzeanalizowane"
    if sel.since is None:
        return f"kolejka + wszystkie {what}"
    local = sel.since.replace(tzinfo=UTC).astimezone().strftime("%Y-%m-%d %H:%M")
    return f"kolejka + {what} opublikowane od {local}"


def _floorplan_step(session, cfg: AppConfig, ids=None, *, force: bool = False):
    """LLM-08: ocena rzutów wskazanych nieruchomości (None = wszystkie nieocenione)."""
    from realestate.services.floorplan import analyze_floorplans

    assessor, fetcher = make_floorplan_assessor(cfg), make_image_fetcher(cfg)
    try:
        res = analyze_floorplans(session, cfg, assessor, fetcher, ids, force=force)
    finally:
        _close(fetcher)
    typer.echo(
        f"Rzuty (potencjał podziału) - ocenione: {res.checked}, bez rzutu: {res.no_plan}, "
        f"metraż poza zakresem: {res.skipped_area}, błędy: {res.failed}"
    )
    _print_errors(res.errors)
    return res


def _details_before_analyze(session, cfg: AppConfig, property_id: int | None,
                            force: bool) -> list[str]:  # fmt: skip
    """LLM-03: analiza jednej nieruchomości, której ogłoszenia nie mają jeszcze szczegółów
    (opisu) — pobranie strony ogłoszenia (sieć), zamiast czekać na kolejny skan."""
    from realestate.db.models import AnalysisState, Property
    from realestate.services.scan import fetch_property_details

    if property_id is None:
        return []
    prop = session.get(Property, property_id)
    if prop is None or (prop.analysis_state is not AnalysisState.PENDING and not force):
        return []  # błąd zgłosi analiza
    if any(x.description for x in prop.listings):
        return []
    typer.echo("Pobieranie szczegółów ogłoszenia (brak opisu)...")
    fetcher = make_fetcher(cfg)
    try:
        return fetch_property_details(session, cfg, prop, fetcher)
    finally:
        _close(fetcher)


def _analyze_step(session, cfg: AppConfig, property_id: int | None = None, force: bool = False,
                  selection=None, floorplan: bool | None = None):  # fmt: skip
    from realestate.llm.claude_cli import token_expiry_warning
    from realestate.services.analyze import analyze as do_analyze

    created = load_secrets(cfg.base_dir / ".env").claude_token_created
    warning = token_expiry_warning(created, _today())
    if warning:
        typer.echo(f"Uwaga: {warning}", err=True)
    providers = make_llm_providers(cfg)
    geocoder = make_geocoder(cfg)
    try:
        if property_id is None and selection is None:
            selection = _selection(cfg)
        if property_id is None:
            typer.echo(f"Zakres: {_describe(selection)}")
        fetch_errors = _details_before_analyze(session, cfg, property_id, force)
        res = do_analyze(session, cfg, providers, geocoder, property_id=property_id, force=force,
                         selection=selection)  # fmt: skip
    finally:
        _close(geocoder)
    res.errors = fetch_errors + res.errors
    typer.echo(
        f"Przeanalizowane: {res.analyzed}\n"
        f"W kolejce LLM pozostało: {res.queued}\n"
        f"Odpowiedź niepoprawna (do ręcznego uzupełnienia): {res.failed}\n"
        f"Nieprzeanalizowane z opisem: {res.pending} "
        f"(czekają na szczegóły ze skanu: {res.waiting_for_details})\n"
        f"Zlokalizowane: {res.geocoded} (zapytania Nominatim: {res.geocode_requests}, "
        f"bez lokalizacji: {res.no_location})"
    )
    if res.auto_merged:
        typer.echo(f"Scalone automatycznie: {res.auto_merged}")
    # LLM-08: rzut — domyślnie z konfiguracji; jedna nieruchomość — tylko na żądanie
    if floorplan is None:
        floorplan = property_id is None and cfg.split.floorplan_in_analyze
    if floorplan and res.analyzed_ids:
        fp = _floorplan_step(session, cfg, sorted(res.analyzed_ids), force=property_id is not None)
        res.floorplans_checked = fp.checked
        res.errors += fp.errors
    for sw in res.provider_switches:
        typer.echo(f"Przełączono dostawcę LLM: {sw}")
    _print_errors(res.errors)
    return res


def _recalc_step(session, cfg: AppConfig, ids=None, *, any_state: bool = False):
    from realestate.services.recalc import recalc as do_recalc

    res = do_recalc(session, cfg, ids, any_state=any_state)
    typer.echo(
        f"Przeliczone: {res.computed} (bez ceny/metrażu: {res.skipped}), "
        f"okazje: {res.opportunities} (oferty {res.opportunities_offers}, "
        f"RCN {res.opportunities_rcn}), dopasowania najmu: +{res.links_added}/-{res.links_removed}"
        f", próba RCN: +{res.rcn_links_added}/-{res.rcn_links_removed}"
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
        args = ["scan"] + (["--profile", profile] if profile else [])
        with _job(cfg, factory, "scan", args) as t, factory() as session:
            res = _scan_step(session, cfg, profile, t.run_id)
            t.add("scan", res)
            t.progress(0.8)
            rec = _recalc_step(session, cfg, _ids_after_scan(res))
            t.add("recalc", rec)
            ok = res.ok and not rec.errors
    except UnknownProfile as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(EXIT_CONFIG) from e
    except typer.Exit:
        raise
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if not ok:
        raise typer.Exit(EXIT_ERROR)


@merge_app.command("find")
def merge_find() -> None:
    """Wyszukaj kandydatów do scalenia (bez skanu); scalenie — na stronie lub przez API."""
    cfg = _load()
    from realestate.services.merge import find_candidates

    engine = None
    try:
        engine, factory = _session(cfg)
        with factory() as session:
            r = find_candidates(session, cfg)
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    typer.echo(
        f"Kandydaci do scalenia: {r.open} (nowi: {r.added}, usunięci: {r.removed}, "
        f"grupy: {r.groups})"
    )


@merge_app.command("auto")
def merge_auto() -> None:
    """Scal automatycznie pewne duplikaty (DATA-12) bez skanu; rozdzielenie — na stronie."""
    cfg = _load()
    from realestate.services.merge import auto_merge

    engine = None
    try:
        engine, factory = _session(cfg)
        with factory() as session:
            r = auto_merge(session, cfg)
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    typer.echo(f"Scalone automatycznie: {r.merged}")
    for src, dst in r.pairs:
        typer.echo(f"  #{src} -> #{dst}")
    _print_errors(r.errors)
    if not (cfg.merge.enabled and cfg.merge.auto):
        typer.echo("Scalanie automatyczne wyłączone (merge.enabled / merge.auto).")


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
    since: Annotated[
        str | None, typer.Option(help="Oferty opublikowane od (czas lokalny, RRRR-MM-DD GG:MM).")
    ] = None,
    since_hours: Annotated[
        int | None,
        typer.Option(help="Oferty z ostatnich N godzin (domyślnie llm.auto_since_hours)."),
    ] = None,
    queue_only: Annotated[bool, typer.Option(help="Tylko kolejka zaznaczonych ofert.")] = False,
    include_analyzed: Annotated[
        bool, typer.Option(help="W oknie czasowym także już przeanalizowane.")
    ] = False,
    all_pending: Annotated[
        bool, typer.Option(help="Wszystkie nieprzeanalizowane, bez okna czasowego.")
    ] = False,
    floorplan: Annotated[
        bool | None,
        typer.Option(
            "--floorplan/--no-floorplan",
            help="Ocena rzutu przeanalizowanych (LLM-08); domyślnie split.floorplan_in_analyze, "
            "z --property - nie.",
        ),
    ] = None,
) -> None:
    """Analiza LLM (kolejka + okno czasowe, od najnowszych), geokodowanie, przeliczenie."""
    cfg = _load()
    if force and property is None:
        typer.echo("--force wymaga --property ID", err=True)
        raise typer.Exit(EXIT_CONFIG)
    if sum([since is not None, since_hours is not None, queue_only, all_pending]) > 1:
        typer.echo("Podaj najwyżej jedno z: --since, --since-hours, --queue-only, --all-pending",
                   err=True)  # fmt: skip
        raise typer.Exit(EXIT_CONFIG)
    from realestate.services.analyze import NotPending, UnknownProperty

    selection = None
    if property is None:
        try:
            selection = _selection(cfg, since=since, since_hours=since_hours,
                                   queue_only=queue_only, include_analyzed=include_analyzed,
                                   all_pending=all_pending)  # fmt: skip
        except typer.BadParameter as e:
            typer.echo(str(e), err=True)
            raise typer.Exit(EXIT_CONFIG) from e

    engine = None
    try:
        engine, factory = _session(cfg)
        args = ["analyze"] + (["--property", str(property)] if property else [])
        args += ["--force"] if force else []
        args += ["--since", since] if since else []
        args += ["--since-hours", str(since_hours)] if since_hours is not None else []
        args += [f for f, on in (("--queue-only", queue_only), ("--all-pending", all_pending),
                                 ("--include-analyzed", include_analyzed)) if on]  # fmt: skip
        args += [] if floorplan is None else ["--floorplan" if floorplan else "--no-floorplan"]
        with _job(cfg, factory, "analyze", args) as t, factory() as session:
            res = _analyze_step(session, cfg, property, force, selection, floorplan)
            t.add("analyze", res)
            t.progress(0.9)
            rec = _recalc_step(session, cfg, sorted(res.analyzed_ids))
            t.add("recalc", rec)
    except (UnknownProperty, NotPending) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(EXIT_CONFIG) from e
    except typer.Exit:
        raise
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if res.errors or rec.errors:
        raise typer.Exit(EXIT_ERROR)


@app.command("analyze-floorplan")
def analyze_floorplan(
    property: Annotated[int | None, typer.Option("--property", help="ID nieruchomości.")] = None,
    force: Annotated[bool, typer.Option(help="Oceń ponownie (już ocenione).")] = False,
    all_pending: Annotated[
        bool, typer.Option(help="Wszystkie nieocenione aktywne (limit llm.max_per_run).")
    ] = False,
) -> None:
    """Potencjał podziału z rzutu mieszkania (LLM-08) bez analizy treści ogłoszenia."""
    cfg = _load()
    if (property is None) == (not all_pending):
        typer.echo("Podaj --property ID albo --all-pending", err=True)
        raise typer.Exit(EXIT_CONFIG)
    engine = None
    try:
        engine, factory = _session(cfg)
        args = ["analyze-floorplan"] + (["--property", str(property)] if property else [])
        args += (["--force"] if force else []) + (["--all-pending"] if all_pending else [])
        with _job(cfg, factory, "analyze", args) as t, factory() as session:
            res = _floorplan_step(session, cfg, [property] if property else None, force=force)
            t.add("floorplan", res)
    except typer.Exit:
        raise
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if res.errors:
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
    try:
        engine, factory = _session(cfg)
        with factory() as session:
            if property is not None and session.get(Property, property) is None:
                typer.echo(f"Brak nieruchomości {property}", err=True)
                raise typer.Exit(EXIT_CONFIG)
        args = ["recalc"] + (["--property", str(property)] if property is not None else ["--all"])
        with _job(cfg, factory, "recalc", args) as t, factory() as session:
            if property is not None:
                res = _recalc_step(session, cfg, [property], any_state=True)
            else:
                res = _recalc_step(session, cfg, None)
            t.add("recalc", res)
    except typer.Exit:
        raise
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if res.errors:
        raise typer.Exit(EXIT_ERROR)


@app.command("rcn-sync")
def rcn_sync(
    file: Annotated[
        Path | None, typer.Option(help="Import z pliku GeoPackage (paczka z geoportalu).")
    ] = None,
    teryt: Annotated[
        list[str] | None, typer.Option(help="Tylko te powiaty (TERYT), domyślnie rcn.teryt.")
    ] = None,
    geocode: Annotated[
        bool, typer.Option(help="Geokodowanie adresów transakcji bez punktu (Nominatim).")
    ] = True,
) -> None:
    """Synchronizacja Rejestru Cen Nieruchomości (WFS lub plik) i przeliczenie wszystkich."""
    cfg = _load()
    from realestate.services import rcn as rcn_svc

    if file is not None and not file.is_file():
        typer.echo(f"Brak pliku: {file}", err=True)
        raise typer.Exit(EXIT_CONFIG)
    unknown = [t for t in teryt or [] if not (t.isdigit() and len(t) == 4)]
    if unknown:
        typer.echo(f"Niepoprawny kod TERYT powiatu: {', '.join(unknown)}", err=True)
        raise typer.Exit(EXIT_CONFIG)
    engine = None
    res = rec = None
    try:
        engine, factory = _session(cfg)
        args = ["rcn-sync"] + (["--file", str(file)] if file else [])
        args += [x for t in teryt or [] for x in ("--teryt", t)]
        args += [] if geocode else ["--no-geocode"]
        with _job(cfg, factory, "rcn-sync", args) as t, factory() as session:
            geocoder = None
            if geocode:
                gcfg = cfg.geocode.model_copy(
                    update={"max_requests_per_run": cfg.rcn.max_geocode_per_run}
                )
                from realestate.geo import Geocoder

                geocoder = Geocoder(gcfg)
            client = None
            try:
                if file is not None:
                    res = rcn_svc.import_file(session, cfg, file, geocoder=geocoder, teryt=teryt)
                else:
                    client = rcn_svc.WfsClient(cfg)
                    res = rcn_svc.sync(session, cfg, client, geocoder=geocoder, teryt=teryt,
                                       progress=lambda v: t.progress(0.8 * v))  # fmt: skip
            finally:
                _close(client, geocoder)
            t.add("rcn", res)
            typer.echo(
                f"RCN ({res.source}): powiaty {', '.join(res.teryt)}; rekordy {res.fetched} "
                f"(nowe {res.added}, zaktualizowane {res.updated}, pominięte {res.skipped}); "
                f"bez ceny/m2 {res.without_price_m2}, bez punktu {res.without_location} "
                f"(zlokalizowane adresem {res.geocoded}, nieznalezione {res.geocode_not_found}, "
                f"zapytania Nominatim {res.geocode_requests}); zapytania WFS {res.requests}"
            )
            _print_errors(res.errors)
            t.progress(0.85)
            rec = _recalc_step(session, cfg, None)  # CALC-08: po synchronizacji RCN — wszystkie
            t.add("recalc", rec)
    except rcn_svc.RcnError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(EXIT_ERROR) from e
    except typer.Exit:
        raise
    except Exception as e:
        _fail(e)
    finally:
        if engine is not None:
            engine.dispose()
    if res is None or res.errors or (rec is not None and rec.errors):
        raise typer.Exit(EXIT_ERROR)


@app.command()
def report(
    criteria: Annotated[list[Path] | None, typer.Option(help="Pliki kryteriów.")] = None,
    dry_run: Annotated[bool, typer.Option(help="Zapisz HTML zamiast wysyłać.")] = False,
) -> None:
    """Raport e-mail."""
    _not_implemented("report", "E4")


@app.command()
def run() -> None:
    """Całość: scan, analyze, recalc --all (raport — E4). Kroki wykonują się mimo błędów."""
    cfg = _load()
    ok = True
    engine = None
    try:
        engine, factory = _session(cfg)
        with _job(cfg, factory, "run", ["run"]) as t, factory() as session:
            steps = [
                ("scan", lambda: _scan_step(session, cfg, None, t.run_id)),
                ("analyze", lambda: _analyze_step(session, cfg)),
                ("recalc", lambda: _recalc_step(session, cfg, None)),
            ]
            for i, (title, step) in enumerate(steps):
                typer.echo(f"== {title} ==")
                try:
                    res = step()
                except Exception as e:
                    log.exception("krok %s", title)
                    typer.echo(f"Błąd kroku {title}: {e}", err=True)
                    t.errors.append(f"{title}: {e}")
                    session.rollback()
                    ok = False
                else:
                    t.add(title, res)
                    ok = ok and not res.errors
                t.progress((i + 1) / (len(steps) + 1))
            typer.echo("== report == pominięty — etap E4")
    except typer.Exit:
        raise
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
    lan: Annotated[
        bool, typer.Option("--lan", help="Nasłuch na adresie IP sieci lokalnej (WEB-19).")
    ] = False,
) -> None:
    """Strona WWW i REST API (/api/v1, dokumentacja /docs)."""
    cfg = _load()
    import uvicorn

    from realestate.web import create_app, netfilter

    h, p = host or cfg.web.host, port or cfg.web.port
    lan_mode = lan or h == "lan"
    if lan_mode:
        h = host if host and host != "lan" else netfilter.lan_address()
        if not h:
            typer.echo("Nie znaleziono adresu sieci lokalnej - podaj --host jawnie.", err=True)
            raise typer.Exit(EXIT_CONFIG)
    try:
        app_ = create_app(cfg)
    except Exception as e:
        _fail(e)
    if lan_mode or h in ("0.0.0.0", "::"):
        shown = h if lan_mode else (netfilter.lan_address() or h)
        typer.echo(f"Strona w sieci lokalnej: http://{shown}:{p}/  (Ctrl+C - koniec)")
        typer.echo(f"Dozwolone sieci klientów: {', '.join(cfg.web.allowed_networks)}")
        if netfilter.windows_network_is_public():
            typer.echo(
                "UWAGA: profil sieci Windows to 'Publiczna' - zapora zablokuje inne urządzenia. "
                "Zob. scripts/windows/allow-lan.ps1 i docs/knowledge/dev-environment.md.",
                err=True,
            )
    else:
        typer.echo(f"Strona: http://{h}:{p}/  (Ctrl+C - koniec)")
    uvicorn.run(app_, host=h, port=p, log_level="warning")


if __name__ == "__main__":
    app()
