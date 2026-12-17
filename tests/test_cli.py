from typer.testing import CliRunner

from realestate.cli import EXIT_CONFIG, EXIT_ERROR, EXIT_NOT_IMPLEMENTED, app

from .conftest import write_config

runner = CliRunner()

ALL_COMMANDS = [
    "scan", "analyze", "recalc", "rcn-sync", "report", "run",
    "serve", "browser-login", "backup", "db", "config",
]  # fmt: skip


def test_help_lists_all_commands():
    out = runner.invoke(app, ["--help"]).output
    for c in ALL_COMMANDS:
        assert c in out


def test_not_implemented_exit_code():
    r = runner.invoke(app, ["report"])
    assert r.exit_code == EXIT_NOT_IMPLEMENTED
    assert "E4" in r.output


def test_serve_uses_config(config_file, monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app_, host, port, **kw: calls.append((host, port)))
    r = runner.invoke(app, ["--config", str(config_file), "serve"])
    assert r.exit_code == 0, r.output
    assert calls == [("127.0.0.1", 8000)]
    runner.invoke(app, ["--config", str(config_file), "serve", "--host", "0.0.0.0", "--port", "9"])
    assert calls[-1] == ("0.0.0.0", 9)


def test_config_check_bad_file(tmp_path):
    path = write_config(tmp_path, {"loan.years": 0})
    r = runner.invoke(app, ["--config", str(path), "config", "check"])
    assert r.exit_code == EXIT_CONFIG
    assert "loan.years" in r.output


def test_config_check_ok_has_no_secrets(config_file, monkeypatch):
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "very-secret")
    r = runner.invoke(app, ["--config", str(config_file), "config", "check"])
    assert r.exit_code == 0, r.output
    assert "Konfiguracja poprawna" in r.output
    assert "very-secret" not in r.output


def test_db_upgrade_and_backup(config_file):
    r = runner.invoke(app, ["--config", str(config_file), "db", "upgrade"])
    assert r.exit_code == 0, r.output
    assert (config_file.parent / "data" / "realestate.db").exists()
    r = runner.invoke(app, ["--config", str(config_file), "backup"])
    assert r.exit_code == 0, r.output
    assert list((config_file.parent / "backups").glob("realestate-*.db"))


def _scan_config(tmp_path):
    from .test_scan_rent import RENT
    from .test_scan_service import PROFILE

    # oferty testowe są „sprzed” bieżącej daty — szerokie okno analizy w run; oferty testowe
    # są identyczne (to samo biuro, cena, metraż) — bez scalania automatycznego (DATA-12)
    return write_config(
        tmp_path,
        {"search_profiles": [PROFILE, RENT], "llm.auto_since_hours": 8760, "merge.auto": False},
    )


def test_scan_command(tmp_path, monkeypatch):
    from realestate import cli

    from .test_scan_rent import FakeFetcher, FakeGeocoder, rent_item
    from .test_scan_service import item

    fake = FakeFetcher([rent_item(100), rent_item(101, street=None)], sales=[item(1), item(2)])
    monkeypatch.setattr(cli, "make_fetcher", lambda cfg: fake)
    monkeypatch.setattr(cli, "make_geocoder", lambda cfg: FakeGeocoder())
    path = _scan_config(tmp_path)
    r = runner.invoke(app, ["--config", str(path), "scan"])
    assert r.exit_code == 0, r.output
    assert "Nowe ogłoszenia: 2" in r.output
    assert "Szczegóły pobrane: 2 (w kolejce: 0)" in r.output
    assert "Najem — nowe: 2" in r.output
    assert "Najem — zlokalizowane: 2 (strony ofert: 1" in r.output
    r = runner.invoke(app, ["--config", str(path), "scan", "--profile", "sale"])
    assert r.exit_code == 0 and "Nowe ogłoszenia: 0" in r.output
    assert "Najem" not in r.output


def test_scan_errors_exit_1(tmp_path, monkeypatch):
    from realestate import cli
    from realestate.fetch import PortalBlocked

    from .test_scan_rent import FakeGeocoder
    from .test_scan_service import FakeFetcher

    fake = FakeFetcher()
    fake.errors["/pl/wyniki/"] = PortalBlocked("otodom", "captcha")
    monkeypatch.setattr(cli, "make_fetcher", lambda cfg: fake)
    monkeypatch.setattr(cli, "make_geocoder", lambda cfg: FakeGeocoder())
    r = runner.invoke(app, ["--config", str(_scan_config(tmp_path)), "scan"])
    assert r.exit_code == EXIT_ERROR
    assert "captcha" in r.output


def test_scan_unknown_profile(tmp_path, monkeypatch):
    from realestate import cli

    from .test_scan_service import FakeFetcher

    monkeypatch.setattr(cli, "make_fetcher", lambda cfg: FakeFetcher())
    r = runner.invoke(app, ["--config", str(_scan_config(tmp_path)), "scan", "--profile", "x"])
    assert r.exit_code == EXIT_CONFIG


def test_browser_login_unknown_portal(config_file):
    r = runner.invoke(app, ["--config", str(config_file), "browser-login", "--portal", "x"])
    assert r.exit_code == EXIT_CONFIG


def _analyze_setup(tmp_path, monkeypatch, provider):
    from realestate import cli
    from realestate.config import load_config
    from realestate.db.session import engine_for, session_factory
    from realestate.services import db_admin

    from .test_analyze import add_property
    from .test_scan_rent import FakeGeocoder

    path = write_config(tmp_path)
    cfg = load_config(path)
    engine = engine_for(cfg)
    db_admin.upgrade(cfg.db_url)
    from realestate.db import utcnow

    with session_factory(engine)() as s:
        add_property(s, 1, seen=utcnow())  # okno domyślne CLI: 24 h od bieżącego czasu
        s.commit()
    engine.dispose()
    monkeypatch.setattr(cli, "make_llm_providers", lambda cfg: [provider])
    monkeypatch.setattr(cli, "make_geocoder", lambda cfg: FakeGeocoder())
    return path


def test_analyze_command(tmp_path, monkeypatch):
    from .test_analyze import FACTS
    from .test_llm_claude_cli import FakeProvider

    path = _analyze_setup(tmp_path, monkeypatch, FakeProvider(FACTS))
    r = runner.invoke(app, ["--config", str(path), "analyze"])
    assert r.exit_code == 0, r.output
    assert "Przeanalizowane: 1" in r.output and "W kolejce LLM pozostało: 0" in r.output
    assert "Zakres: kolejka + nieprzeanalizowane opublikowane od" in r.output
    r = runner.invoke(app, ["--config", str(path), "analyze", "--property", "1"])
    assert r.exit_code == EXIT_CONFIG and "--force" in r.output
    r = runner.invoke(app, ["--config", str(path), "analyze", "--property", "1", "--force"])
    assert r.exit_code == 0 and "Przeanalizowane: 1" in r.output
    r = runner.invoke(app, ["--config", str(path), "analyze", "--force"])
    assert r.exit_code == EXIT_CONFIG


def test_analyze_property_fetches_missing_details(tmp_path, monkeypatch):
    """LLM-03: analiza jednej nieruchomości bez opisu pobiera najpierw stronę ogłoszenia."""
    from realestate import cli
    from realestate.config import load_config
    from realestate.db.models import Listing
    from realestate.db.session import engine_for, session_factory

    from .test_analyze import FACTS, add_property
    from .test_llm_claude_cli import FakeProvider
    from .test_scan_service import FakeFetcher

    path = _analyze_setup(tmp_path, monkeypatch, FakeProvider(FACTS))
    engine = engine_for(load_config(path))
    with session_factory(engine)() as s:
        p = add_property(s, 2, description=None)
        p.listings[0].url = "https://www.otodom.pl/pl/oferta/m3-ID2"
        s.commit()
        pid = p.id
    fake = FakeFetcher()
    monkeypatch.setattr(cli, "make_fetcher", lambda cfg: fake)
    r = runner.invoke(app, ["--config", str(path), "analyze", "--property", str(pid)])
    assert r.exit_code == 0, r.output
    assert "Przeanalizowane: 1" in r.output
    assert fake.detail_calls() == ["https://www.otodom.pl/pl/oferta/m3-ID2"]
    with session_factory(engine)() as s:
        lst = s.query(Listing).filter_by(property_id=pid).one()
        assert lst.description and lst.details_fetched_at is not None
    engine.dispose()


def test_analyze_provider_down_exit_1(tmp_path, monkeypatch):
    from realestate.llm import ProviderAuthError

    from .test_llm_claude_cli import FakeProvider

    path = _analyze_setup(tmp_path, monkeypatch, FakeProvider(ProviderAuthError("401")))
    r = runner.invoke(app, ["--config", str(path), "analyze"])
    assert r.exit_code == EXIT_ERROR and "401" in r.output


def test_analyze_token_warning(tmp_path, monkeypatch):
    from realestate import cli

    from .test_analyze import FACTS
    from .test_llm_claude_cli import FakeProvider

    path = _analyze_setup(tmp_path, monkeypatch, FakeProvider(FACTS))
    monkeypatch.setenv("CLAUDE_TOKEN_CREATED", "2026-01-10")
    from datetime import date

    monkeypatch.setattr(cli, "_today", lambda: date(2026, 12, 14))
    r = runner.invoke(app, ["--config", str(path), "analyze"])
    assert r.exit_code == 0 and "wygasa 2027-01-10" in r.output


def _seed_for_recalc(tmp_path):
    from realestate.config import load_config
    from realestate.db.session import engine_for, session_factory
    from realestate.services import db_admin

    from .test_matching import make_rental
    from .test_recalc import sale

    path = write_config(tmp_path)
    cfg = load_config(path)
    engine = engine_for(cfg)
    db_admin.upgrade(cfg.db_url)
    with session_factory(engine)() as s:
        sale(s, 1)
        for i, rent in enumerate([3000, 3400, 3500, 9000]):
            make_rental(s, i, rent=rent)
        s.commit()
    engine.dispose()
    return path


def test_recalc_command(tmp_path):
    path = _seed_for_recalc(tmp_path)
    r = runner.invoke(app, ["--config", str(path), "recalc"])
    assert r.exit_code == 0, r.output
    assert "Przeliczone: 1" in r.output and "dopasowania najmu: +4/-0" in r.output
    r = runner.invoke(app, ["--config", str(path), "recalc", "--property", "1"])
    assert r.exit_code == 0 and "Przeliczone: 1" in r.output
    r = runner.invoke(app, ["--config", str(path), "recalc", "--property", "99"])
    assert r.exit_code == EXIT_CONFIG
    r = runner.invoke(app, ["--config", str(path), "recalc", "--all", "--property", "1"])
    assert r.exit_code == EXIT_CONFIG


def test_analyze_then_recalc(tmp_path, monkeypatch):
    from .test_analyze import FACTS
    from .test_llm_claude_cli import FakeProvider

    path = _analyze_setup(tmp_path, monkeypatch, FakeProvider(FACTS))
    r = runner.invoke(app, ["--config", str(path), "analyze"])
    assert r.exit_code == 0 and "Przeliczone: 1" in r.output


def test_run_command(tmp_path, monkeypatch):
    from realestate import cli

    from .test_analyze import FACTS
    from .test_llm_claude_cli import FakeProvider
    from .test_scan_rent import FakeFetcher, FakeGeocoder, rent_item
    from .test_scan_service import item

    fake = FakeFetcher([rent_item(100)], sales=[item(1), item(2)])
    monkeypatch.setattr(cli, "make_fetcher", lambda cfg: fake)
    monkeypatch.setattr(cli, "make_geocoder", lambda cfg: FakeGeocoder())
    monkeypatch.setattr(cli, "make_llm_providers", lambda cfg: [FakeProvider(FACTS)])
    r = runner.invoke(app, ["--config", str(_scan_config(tmp_path)), "run"])
    assert r.exit_code == 0, r.output
    for part in ["== scan ==", "Nowe ogłoszenia: 2", "== analyze ==", "Przeanalizowane: 2",
                 "== recalc ==", "Przeliczone: 2", "report == pominięty"]:  # fmt: skip
        assert part in r.output


def test_run_continues_after_failed_step(tmp_path, monkeypatch):
    from realestate import cli
    from realestate.fetch import PortalBlocked
    from realestate.llm import ProviderUnavailable

    from .test_llm_claude_cli import FakeProvider
    from .test_scan_rent import FakeFetcher, FakeGeocoder

    fake = FakeFetcher()
    fake.errors["/pl/wyniki/"] = PortalBlocked("otodom", "captcha")
    monkeypatch.setattr(cli, "make_fetcher", lambda cfg: fake)
    monkeypatch.setattr(cli, "make_geocoder", lambda cfg: FakeGeocoder())
    monkeypatch.setattr(
        cli, "make_llm_providers", lambda cfg: [FakeProvider(ProviderUnavailable("x"))]
    )
    r = runner.invoke(app, ["--config", str(_scan_config(tmp_path)), "run"])
    assert r.exit_code == EXIT_ERROR and "== recalc ==" in r.output and "captcha" in r.output


def test_analyze_selection_options(tmp_path, monkeypatch):
    from .test_analyze import FACTS
    from .test_llm_claude_cli import FakeProvider

    path = _analyze_setup(tmp_path, monkeypatch, FakeProvider(FACTS))
    base = ["--config", str(path), "analyze"]
    r = runner.invoke(app, [*base, "--queue-only"])
    assert r.exit_code == 0 and "Zakres: tylko kolejka" in r.output
    assert "Przeanalizowane: 0" in r.output  # kolejka pusta
    r = runner.invoke(app, [*base, "--all-pending"])
    assert "Zakres: kolejka + wszystkie nieprzeanalizowane" in r.output
    assert "Przeanalizowane: 1" in r.output
    r = runner.invoke(app, [*base, "--since", "2026-12-14 10", "--include-analyzed"])
    assert r.exit_code == 0 and "także przeanalizowane opublikowane od 2026-12-14 10:00" in r.output
    assert "Przeanalizowane: 1" in r.output  # ponowna analiza już przeanalizowanej
    assert runner.invoke(app, [*base, "--since", "wczoraj"]).exit_code == EXIT_CONFIG
    assert runner.invoke(app, [*base, "--queue-only", "--all-pending"]).exit_code == EXIT_CONFIG


def test_db_refresh_details(config_file, tmp_path):
    """DATA-09 / SCAN-05: uzupełnienie z migawek bez sieci, przebieg w job_run."""
    import json

    from sqlalchemy import select

    from realestate.config import load_config
    from realestate.db.models import AnalysisState, JobRun, Listing, Property
    from realestate.db.session import engine_for, session_factory
    from realestate.services import db_admin

    cfg = load_config(config_file)
    engine = engine_for(cfg)  # tworzy katalog bazy
    db_admin.upgrade(cfg.db_url)
    snap = cfg.snapshot_dir / "otodom" / "1.json"
    snap.parent.mkdir(parents=True)
    snap.write_text(json.dumps({"id": 1, "characteristics": [
        {"key": "heating", "value": "gas"}]}), encoding="utf-8")  # fmt: skip
    with session_factory(engine)() as s:
        p = Property(title="x", analysis_state=AnalysisState.PENDING)
        s.add(Listing(property=p, portal="otodom", portal_id="1", url="https://x/1",
                      raw_snapshot_ref="otodom/1.json"))  # fmt: skip
        s.commit()
    r = runner.invoke(app, ["--config", str(config_file), "db", "refresh-details"])
    assert r.exit_code == 0, r.output
    assert "Migawki: 1, uzupełnione nieruchomości: 1" in r.output
    with session_factory(engine)() as s:
        assert s.scalar(select(Property.heating)) == "gas"
        assert s.scalar(select(JobRun.args)) == ["db", "refresh-details"]
    engine.dispose()
