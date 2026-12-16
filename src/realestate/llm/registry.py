"""Tworzenie dostawców LLM wg konfiguracji (LLM-01)."""

from __future__ import annotations

from realestate.config import AppConfig, Secrets

from .base import LlmProvider, ProviderUnavailable
from .claude_cli import ClaudeCliProvider

IMPLEMENTED = {"claude_cli"}


class NotImplementedProvider:
    """Dostawca przewidziany w konfiguracji, ale jeszcze niezaimplementowany (E5)."""

    def __init__(self, name: str):
        self.name = name
        self.model: str | None = None

    def extract(self, listing_text, known_fields):
        raise ProviderUnavailable(f"dostawca {self.name} niezaimplementowany — etap E5")


def make_provider(name: str, cfg: AppConfig, secrets: Secrets | None = None) -> LlmProvider:
    if name == "claude_cli":
        return ClaudeCliProvider(cfg.llm, secrets)
    return NotImplementedProvider(name)


def make_providers(cfg: AppConfig, secrets: Secrets | None = None) -> list[LlmProvider]:
    """Główny i (opcjonalnie) zapasowy dostawca, w kolejności użycia."""
    names = [cfg.llm.provider]
    if cfg.llm.fallback_provider and cfg.llm.fallback_provider != cfg.llm.provider:
        names.append(cfg.llm.fallback_provider)
    return [make_provider(n, cfg, secrets) for n in names]
