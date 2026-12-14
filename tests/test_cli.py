from typer.testing import CliRunner

from realestate.cli import EXIT_CONFIG, EXIT_NOT_IMPLEMENTED, app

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
    r = runner.invoke(app, ["scan"])
    assert r.exit_code == EXIT_NOT_IMPLEMENTED
    assert "E1.2" in r.output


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
