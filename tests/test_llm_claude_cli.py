"""Dostawca claude_cli na nagranych wynikach `claude -p` i test kontraktowy (LLM-01, LLM-02)."""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest

from realestate.config import Llm, Secrets
from realestate.llm import (
    InvalidResponse,
    ListingFacts,
    ProviderAuthError,
    ProviderUnavailable,
    extract_facts,
    facts_json_schema,
)
from realestate.llm.claude_cli import ClaudeCliProvider, token_expiry_warning
from realestate.llm.prompt import MAX_DESCRIPTION_CHARS, SYSTEM_PROMPT, build_text
from realestate.llm.registry import make_providers

FIX = Path(__file__).parent / "fixtures" / "llm"
OK_FIXTURE = "claude_ok.json" if (FIX / "claude_ok.json").exists() else "claude_envelope_probe.json"


def recorded(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class FakeRun:
    def __init__(self, *outputs, returncode=0, exc=None):
        self.outputs = list(outputs)
        self.returncode = returncode
        self.exc = exc
        self.calls: list[tuple[list[str], dict]] = []

    def __call__(self, args, **kw):
        self.calls.append((args, kw))
        if self.exc is not None:
            raise self.exc
        out = self.outputs.pop(0) if len(self.outputs) > 1 else self.outputs[0]
        return subprocess.CompletedProcess(args, self.returncode, stdout=out, stderr="")


def provider(run, **cfg) -> ClaudeCliProvider:
    return ClaudeCliProvider(Llm(**cfg), Secrets(), run=run)


class FakeProvider:
    """Atrapa do testów usług; ten sam kontrakt co dostawcy prawdziwi."""

    name = "fake"
    model = "fake-1"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[str] = []

    def extract(self, listing_text, known_fields):
        self.calls.append(listing_text)
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, Exception):
            raise r
        return r


# --- test kontraktowy (LLM-01): każda implementacja na nagranej odpowiedzi -----------------


def _contract(p):
    res = extract_facts(p, "Mieszkanie po remoncie, 2 pokoje.", {"area_m2": 42})
    assert res.valid and isinstance(res.facts, ListingFacts)
    assert res.facts.renovation in {"full", "partial", "ready", "developer", None}
    assert res.raw is not None and res.attempts == 1 and res.provider == p.name


def test_contract_fake():
    raw = json.loads(recorded(OK_FIXTURE))["structured_output"]
    _contract(FakeProvider(raw))


def test_contract_claude_cli():
    _contract(provider(FakeRun(recorded(OK_FIXTURE))))


# --- claude_cli ------------------------------------------------------------------------


def test_command_and_environment(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    run = FakeRun(recorded(OK_FIXTURE))
    p = ClaudeCliProvider(
        Llm(model="haiku", timeout_s=42),
        Secrets(claude_code_oauth_token="tok-123"),
        run=run,
    )
    raw = p.extract("TEKST OGŁOSZENIA", {})
    args, kw = run.calls[0]
    assert args[1:3] == ["-p", "--output-format"] and "json" in args
    assert args[args.index("--model") + 1] == "haiku"
    assert args[args.index("--tools") + 1] == ""
    assert "--no-session-persistence" in args and "--bare" not in args
    assert args[args.index("--system-prompt") + 1] == SYSTEM_PROMPT
    assert json.loads(args[args.index("--json-schema") + 1]) == facts_json_schema()
    assert kw["input"] == "TEKST OGŁOSZENIA" and kw["timeout"] == 42
    assert "ANTHROPIC_API_KEY" not in kw["env"]
    assert kw["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "tok-123"
    assert raw["renovation"] in {"full", "partial", "ready", "developer", None}
    assert p.model and p.model.startswith("claude-")


def test_schema_requires_all_fields():
    s = facts_json_schema()
    assert set(s["required"]) == set(ListingFacts.model_fields)
    assert s["additionalProperties"] is False


def test_invalid_answer_retried_once_then_invalid():
    run = FakeRun(recorded("claude_invalid.json"))
    res = extract_facts(provider(run), "x", {})
    assert not res.valid and res.attempts == 2 and len(run.calls) == 2
    assert res.raw == {"renovation": "luxury", "furnished": "tak"}
    assert all(e.startswith("schemat:") for e in res.errors)


def test_invalid_then_valid():
    run = FakeRun(recorded("claude_invalid.json"), recorded(OK_FIXTURE))
    res = extract_facts(provider(run), "x", {})
    assert res.valid and res.attempts == 2


def test_auth_error():
    with pytest.raises(ProviderAuthError):
        provider(FakeRun(recorded("claude_auth_error.json"), returncode=1)).extract("x", {})


def test_not_logged_in_plain_text():
    run = FakeRun("Invalid API key · Please run /login", returncode=1)
    with pytest.raises(ProviderAuthError):
        provider(run).extract("x", {})


def test_missing_program_and_timeout():
    with pytest.raises(ProviderUnavailable):
        provider(FakeRun(exc=FileNotFoundError("claude"))).extract("x", {})
    with pytest.raises(ProviderUnavailable):
        provider(FakeRun(exc=subprocess.TimeoutExpired("claude", 1))).extract("x", {})


def test_other_cli_error_is_unavailable():
    with pytest.raises(ProviderUnavailable):
        provider(FakeRun("internal error", returncode=2)).extract("x", {})


def test_result_text_fallback_and_garbage():
    env = json.loads(recorded(OK_FIXTURE))
    del env["structured_output"]
    assert provider(FakeRun(json.dumps(env))).extract("x", {})["renovation"]
    env["result"] = "To nie jest JSON"
    with pytest.raises(InvalidResponse):
        provider(FakeRun(json.dumps(env))).extract("x", {})


# --- pozostałe ---------------------------------------------------------------------------


def test_build_text_truncates_and_lists_known():
    t = build_text("Tytuł", "a" * (MAX_DESCRIPTION_CHARS + 100), {"price": 700000, "floor": None})
    assert "- cena [zł]: 700000" in t and "piętro" not in t
    assert t.endswith(" […]") and "Tytuł: Tytuł" in t


def test_token_expiry_warning():
    assert token_expiry_warning(None, date(2026, 12, 14)) is None
    assert token_expiry_warning("2026-06-01", date(2026, 12, 14)) is None
    w = token_expiry_warning("2026-01-10", date(2026, 12, 14))
    assert w is not None and "2027-01-10" in w and "za 27 dni" in w
    assert "wygasł" in token_expiry_warning("2025-01-01", date(2026, 12, 14))
    assert "format" in token_expiry_warning("14.12.2026", date(2026, 12, 14))


def test_make_providers(cfg):
    cfg.llm.fallback_provider = "anthropic_api"
    main, fallback = make_providers(cfg)
    assert main.name == "claude_cli" and fallback.name == "anthropic_api"
    with pytest.raises(ProviderUnavailable, match="E4"):
        fallback.extract("x", {})
