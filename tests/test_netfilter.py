"""Dostęp z sieci lokalnej (WEB-19) — bez sieci."""

from __future__ import annotations

import subprocess

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from realestate.cli import EXIT_CONFIG, app
from realestate.config import DEFAULT_ALLOWED_NETWORKS, AppConfig
from realestate.db.session import engine_for, session_factory
from realestate.web import create_app, netfilter

from .conftest import write_config

NETS = netfilter.parse_networks(DEFAULT_ALLOWED_NETWORKS)


@pytest.mark.parametrize(
    ("host", "ok"),
    [
        ("192.168.1.10", True),
        ("10.1.2.3", True),
        ("172.20.0.5", True),
        ("127.0.0.1", True),
        ("::1", True),
        ("fe80::1%12", True),
        ("::ffff:192.168.1.10", True),
        ("8.8.8.8", False),
        ("172.32.0.1", False),
        ("2001:4860::8888", False),
        ("testclient", True),
        (None, True),
    ],
)
def test_client_allowed(host, ok):
    assert netfilter.client_allowed(host, NETS) is ok


def _client(cfg, ip):
    app_ = create_app(cfg, session_factory(engine_for(cfg)))
    return TestClient(app_, client=(ip, 50000))


def test_middleware_blocks_outside(session, cfg):
    with _client(cfg, "8.8.8.8") as c:
        r = c.get("/api/v1/properties")
        assert r.status_code == 403
        assert "sieci lokalnej" in r.json()["detail"]
    with _client(cfg, "192.168.1.10") as c:
        assert c.get("/api/v1/properties").status_code == 200
    with _client(cfg, "::1") as c:
        assert c.get("/api/v1/properties").status_code == 200


def test_middleware_custom_networks(session, cfg):
    web = cfg.web.model_copy(update={"allowed_networks": ["127.0.0.1/32"]})
    cfg = cfg.model_copy(update={"web": web})
    with _client(cfg, "192.168.1.10") as c:
        assert c.get("/properties").status_code == 403


def test_bad_network_in_config():
    with pytest.raises(ValueError, match="niepoprawna sieć"):
        AppConfig.model_validate({"web": {"allowed_networks": ["192.168.1.0/33"]}})


def test_lan_address_picks_private():
    addrs = ["127.0.0.1", "169.254.3.3", "100.70.1.1", "10.5.0.2", "192.168.1.7"]
    assert netfilter.lan_address(lambda: addrs) == "192.168.1.7"
    assert netfilter.lan_address(lambda: ["10.5.0.2", "8.8.8.8"]) == "10.5.0.2"
    assert netfilter.lan_address(lambda: ["127.0.0.1", "fe80::1"]) is None


def test_windows_public_profile(monkeypatch):
    monkeypatch.setattr(netfilter.sys, "platform", "win32")
    ok = lambda out: lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out)  # noqa: E731
    assert netfilter.windows_network_is_public(ok("Public\n")) is True
    assert netfilter.windows_network_is_public(ok("Private,DomainAuthenticated\n")) is False

    def boom(*a, **k):
        raise OSError("brak powershell")

    assert netfilter.windows_network_is_public(boom) is False
    monkeypatch.setattr(netfilter.sys, "platform", "linux")
    assert netfilter.windows_network_is_public(ok("Public")) is False


runner = CliRunner()


def test_serve_lan(config_file, monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app_, host, port, **kw: calls.append((host, port)))
    monkeypatch.setattr(netfilter, "lan_address", lambda *a: "192.168.1.7")
    monkeypatch.setattr(netfilter, "windows_network_is_public", lambda *a: True)
    r = runner.invoke(app, ["--config", str(config_file), "serve", "--lan"])
    assert r.exit_code == 0, r.output
    assert calls == [("192.168.1.7", 8000)]
    assert "http://192.168.1.7:8000/" in r.output
    assert "Publiczna" in r.output
    r.output.encode("cp1250")  # komunikaty tylko ze znakami cp1250

    monkeypatch.setattr(netfilter, "lan_address", lambda *a: None)
    r = runner.invoke(app, ["--config", str(config_file), "serve", "--lan"])
    assert r.exit_code == EXIT_CONFIG


def test_config_host_lan(tmp_path, monkeypatch):
    import uvicorn

    path = write_config(tmp_path, {"web.host": "lan"})
    r = runner.invoke(app, ["--config", str(path), "config", "check"])
    assert r.exit_code == 0, r.output
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app_, host, port, **kw: calls.append(host))
    monkeypatch.setattr(netfilter, "lan_address", lambda *a: "10.0.0.5")
    monkeypatch.setattr(netfilter, "windows_network_is_public", lambda *a: False)
    r = runner.invoke(app, ["--config", str(path), "serve"])
    assert r.exit_code == 0, r.output
    assert calls == ["10.0.0.5"]
