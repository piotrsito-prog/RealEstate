"""Dostawca `claude_cli`: Claude Code w trybie `claude -p` (LLM-01, LLM-04).

Wywołanie bez narzędzi i bez zapisu sesji, treść przez stdin, wynik `--output-format json`
z ustrukturyzowanym wyjściem `--json-schema` (pole `structured_output`). Z otoczenia procesu
usuwany jest `ANTHROPIC_API_KEY` (w `-p` wygrywa nad subskrypcją — knowledge/claude-headless.md);
`CLAUDE_CODE_OAUTH_TOKEN` z `.env` jest przekazywany, jeśli ustawiony. Nie używamy `--bare`
(nie czyta tokena OAuth).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from realestate.config import Llm, Secrets

from .base import InvalidResponse, ProviderAuthError, ProviderUnavailable, facts_json_schema
from .prompt import SYSTEM_PROMPT

log = logging.getLogger(__name__)

TOKEN_VALIDITY_DAYS = 365
TOKEN_WARN_DAYS = 30

_AUTH_RE = re.compile(
    r"401|unauthori[sz]ed|invalid (api key|bearer|token)|authentication|/login|not logged in"
    r"|oauth token|credit balance|expired",
    re.I,
)

Runner = Callable[..., subprocess.CompletedProcess[str]]


class ClaudeCliProvider:
    name = "claude_cli"

    def __init__(self, cfg: Llm, secrets: Secrets | None = None, run: Runner = subprocess.run):
        self.cfg = cfg
        self.secrets = secrets
        self._run = run
        self.model: str | None = cfg.model

    def command(self) -> list[str]:
        exe = shutil.which(self.cfg.command) or self.cfg.command
        return [
            exe,
            "-p",
            "--output-format",
            "json",
            "--model",
            self.cfg.model,
            "--tools",
            "",
            "--no-session-persistence",
            "--system-prompt",
            SYSTEM_PROMPT,
            "--json-schema",
            json.dumps(facts_json_schema(), ensure_ascii=False),
        ]

    def env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        token = self.secrets.claude_code_oauth_token if self.secrets else None
        if token is not None and token.get_secret_value():
            env["CLAUDE_CODE_OAUTH_TOKEN"] = token.get_secret_value()
        return env

    def extract(self, listing_text: str, known_fields: dict[str, Any]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="realestate-llm-") as cwd:
            try:
                proc = self._run(
                    self.command(),
                    input=listing_text,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=self.cfg.timeout_s,
                    env=self.env(),
                    cwd=cwd,
                )
            except FileNotFoundError as e:
                raise ProviderUnavailable(f"brak programu {self.cfg.command!r}") from e
            except subprocess.TimeoutExpired as e:
                raise ProviderUnavailable(f"przekroczony czas {self.cfg.timeout_s} s") from e
        return self.parse(proc.returncode, proc.stdout or "", proc.stderr or "")

    def parse(self, returncode: int, stdout: str, stderr: str) -> dict[str, Any]:
        try:
            out = json.loads(stdout) if stdout.strip() else None
        except json.JSONDecodeError:
            out = None
        if not isinstance(out, dict):
            msg = (stderr or stdout).strip()[:500] or f"kod wyjścia {returncode}"
            if _AUTH_RE.search(msg):
                raise ProviderAuthError(f"claude: {msg}")
            if returncode != 0:
                raise ProviderUnavailable(f"claude: {msg}")
            raise InvalidResponse(f"claude: wynik nie jest JSON: {msg}")
        usage = out.get("modelUsage") or {}
        if usage:
            self.model = next(iter(usage))
        if out.get("is_error") or returncode != 0:
            msg = str(out.get("result") or out.get("subtype") or stderr or returncode)[:500]
            status = out.get("api_error_status")
            if status in (401, 403) or _AUTH_RE.search(msg):
                raise ProviderAuthError(f"claude: {msg}")
            if out.get("subtype") == "error_max_structured_output_retries":
                raise InvalidResponse(f"claude: {msg}")
            raise ProviderUnavailable(f"claude: {msg}")
        data = out.get("structured_output")
        if data is None:
            try:
                data = json.loads(out.get("result") or "")
            except json.JSONDecodeError as e:
                raise InvalidResponse("claude: brak structured_output i wynik nie jest JSON") from e
        if not isinstance(data, dict):
            raise InvalidResponse("claude: wynik nie jest obiektem JSON")
        return data


def token_expiry_warning(created: str | None, today: date | datetime) -> str | None:
    """Ostrzeżenie, gdy do upływu roku od `CLAUDE_TOKEN_CREATED` zostało ≤ 30 dni (LLM-04)."""
    if not created:
        return None
    try:
        start = date.fromisoformat(created.strip())
    except ValueError:
        return f"CLAUDE_TOKEN_CREATED ma zły format ({created!r}, oczekiwano RRRR-MM-DD)"
    if isinstance(today, datetime):
        today = today.date()
    expires = start + timedelta(days=TOKEN_VALIDITY_DAYS)
    left = (expires - today).days
    if left < 0:
        return f"Token Claude wygasł {expires.isoformat()} — wygeneruj nowy (claude setup-token)"
    if left <= TOKEN_WARN_DAYS:
        return f"Token Claude wygasa {expires.isoformat()} (za {left} dni) — odnów go"
    return None
