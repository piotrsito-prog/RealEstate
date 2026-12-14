from pathlib import Path

import pytest

from realestate.config import ConfigError, Secrets, load_config, load_secrets

from .conftest import EXAMPLE_CONFIG, write_config


def test_example_config_is_valid():
    cfg = load_config(EXAMPLE_CONFIG)
    assert cfg.costs.renovation_per_m2.partial == 1200
    assert cfg.income.vacancy_weeks == 1
    assert {p.transaction for p in cfg.search_profiles} == {"sale", "rent"}


def test_relative_paths_resolve_against_config_dir(cfg, config_file: Path):
    assert cfg.db_path == config_file.parent / "data" / "realestate.db"
    assert cfg.backup_dir == config_file.parent / "backups"


def test_negative_cost_points_to_field(tmp_path):
    path = write_config(tmp_path, {"costs.renovation_per_m2.full": -1})
    with pytest.raises(ConfigError) as e:
        load_config(path)
    assert "costs.renovation_per_m2.full" in str(e.value)


def test_unknown_key_rejected(tmp_path):
    path = write_config(tmp_path, {"costs.unknown_cost": 5})
    with pytest.raises(ConfigError) as e:
        load_config(path)
    assert "costs.unknown_cost" in str(e.value)


def test_delay_min_greater_than_max(tmp_path):
    path = write_config(tmp_path, {"scan.delay_s": [5, 2]})
    with pytest.raises(ConfigError, match="delay_s"):
        load_config(path)


def test_duplicate_profile_names(tmp_path):
    path = write_config(tmp_path)
    cfg_text = path.read_text(encoding="utf-8").replace(
        "warszawa-najem", "warszawa-sprzedaz-2-3-pokoje"
    )
    path.write_text(cfg_text, encoding="utf-8")
    with pytest.raises(ConfigError, match="powtórzone"):
        load_config(path)


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="Brak pliku"):
        load_config(tmp_path / "nope.yaml")


def test_env_var_selects_config(monkeypatch, config_file):
    monkeypatch.setenv("REALESTATE_CONFIG", str(config_file))
    assert load_config().base_dir == config_file.parent


def test_secrets_from_env_file(tmp_path, monkeypatch):
    for name in Secrets.model_fields:  # izolacja od zmiennych środowiska użytkownika
        monkeypatch.delenv(name.upper(), raising=False)
    env = tmp_path / ".env"
    env.write_text("GMAIL_APP_PASSWORD=abc123\nANTHROPIC_API_KEY=\n", encoding="utf-8")
    s = load_secrets(env)
    assert s.gmail_app_password.get_secret_value() == "abc123"
    assert s.values() == ["abc123"]
    assert "abc123" not in repr(s)


def test_placeholder_secrets_are_missing(tmp_path, monkeypatch):
    for name in Secrets.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=????\nCLAUDE_TOKEN_CREATED=????\n", encoding="utf-8")
    s = load_secrets(env)
    assert s.anthropic_api_key is None
    assert s.claude_token_created is None
    assert s.values() == []


def test_example_env_file_has_no_secrets(monkeypatch):
    for name in Secrets.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    from .conftest import ROOT

    assert load_secrets(ROOT / ".env.example").values() == []
