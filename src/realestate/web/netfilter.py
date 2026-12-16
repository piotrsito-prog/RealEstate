"""Dostęp z sieci lokalnej (WEB-19, decyzje 0004 i 0008).

- `NetworkFilter` — middleware ASGI: klient spoza `web.allowed_networks` dostaje 403.
- `lan_address()` — adres IPv4 interfejsu LAN dla `serve --lan` (bez wysyłania danych).
- `windows_network_is_public()` — profil sieci Windows „Publiczna” (zapora blokuje
  ruch przychodzący).
"""

from __future__ import annotations

import ipaddress
import json
import socket
import subprocess
import sys
from collections.abc import Callable, Iterable

from realestate.config import DEFAULT_ALLOWED_NETWORKS  # noqa: F401 — lista domyślna

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_networks(items: Iterable[str]) -> list[IPNetwork]:
    return [ipaddress.ip_network(s.strip(), strict=False) for s in items]


def client_allowed(host: str | None, networks: list[IPNetwork]) -> bool:
    """Czy adres klienta należy do dozwolonych sieci.

    Host, który nie jest adresem IP (gniazdo uniksowe, `testclient` w testach), jest dozwolony —
    uvicorn przy połączeniu TCP zawsze podaje adres IP.
    """
    if not host:
        return True
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip.version == n.version and ip in n for n in networks)


class NetworkFilter:
    """Middleware ASGI: żądania HTTP/WebSocket spoza dozwolonych sieci → 403."""

    def __init__(self, app, networks: list[IPNetwork]):
        self.app = app
        self.networks = networks

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            client = scope.get("client")
            host = client[0] if client else None
            if not client_allowed(host, self.networks):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                body = json.dumps(
                    {"detail": "Dostęp tylko z sieci lokalnej (web.allowed_networks)."},
                    ensure_ascii=False,
                ).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [
                            (b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


# --- adres LAN ----------------------------------------------------------------------


def _route_address(target: str = "192.168.0.1") -> str | None:
    """Adres lokalny trasy do adresu prywatnego (UDP `connect` niczego nie wysyła)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((target, 9))
            return s.getsockname()[0]
    except OSError:
        return None


def _host_addresses() -> list[str]:
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    return [i[4][0] for i in infos]


def default_candidates() -> list[str]:
    out = []
    for a in [_route_address(), *_host_addresses()]:
        if a and a not in out:
            out.append(a)
    return out


def is_lan_ipv4(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return (
        isinstance(ip, ipaddress.IPv4Address)
        and ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and ip not in ipaddress.ip_network("100.64.0.0/10")  # CGNAT / VPN (np. Tailscale)
    )


def lan_address(candidates: Callable[[], list[str]] = default_candidates) -> str | None:
    """Adres IPv4 z sieci prywatnej (bez loopback, link-local, CGNAT); preferuje 192.168.x."""
    addrs = [a for a in candidates() if is_lan_ipv4(a)]
    home = [a for a in addrs if a.startswith("192.168.")]
    return (home or addrs or [None])[0]


def windows_network_is_public(run=subprocess.run) -> bool:
    """Czy któryś aktywny profil sieci Windows to „Public”. Poza Windows / błąd → False."""
    if sys.platform != "win32":
        return False
    try:
        r = run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-NetConnectionProfile).NetworkCategory -join ','",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except OSError, subprocess.SubprocessError:
        return False
    return r.returncode == 0 and "Public" in (r.stdout or "")
