"""Wspólny interfejs dostawców LLM i schemat wyniku (LLM-01, LLM-02).

Dostawca zwraca surowy obiekt JSON (`extract`); walidację schematu i jedno ponowienie
robi wspólna funkcja `extract_facts`, więc każdy dostawca jest sprawdzany tak samo.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

log = logging.getLogger(__name__)


class ProviderError(Exception):
    """Błąd dostawcy (bazowy)."""


class ProviderAuthError(ProviderError):
    """Błąd uwierzytelnienia (np. 401, wygasły token) — przełącz na zapasowego (LLM-04)."""


class ProviderUnavailable(ProviderError):
    """Dostawca niedostępny (brak programu, przekroczony czas, błąd usługi) — LLM-04."""


class InvalidResponse(ProviderError):
    """Odpowiedź niezgodna ze schematem lub nie-JSON — ponowienie (LLM-02)."""


class Confidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    renovation: float | None = Field(default=None, ge=0, le=1)
    furnished: float | None = Field(default=None, ge=0, le=1)
    broker: float | None = Field(default=None, ge=0, le=1)
    building_no: float | None = Field(default=None, ge=0, le=1)


class ListingFacts(BaseModel):
    """Informacje wyciągane z ogłoszenia (tabela LLM-02)."""

    model_config = ConfigDict(extra="forbid")

    renovation: Literal["full", "partial", "ready", "developer"] | None = Field(
        default=None,
        description="full = do generalnego remontu, partial = do odświeżenia/częściowego "
        "remontu, ready = do zamieszkania, developer = stan deweloperski",
    )
    furnished: bool | None = Field(default=None, description="czy mieszkanie jest umeblowane")
    share_pct: float | None = Field(
        default=None,
        gt=0,
        le=100,
        description="udział we współwłasności w %, gdy sprzedawany jest tylko udział "
        "(np. 1/2 → 50); sprzedaż całości → 100",
    )
    auction: bool | None = Field(
        default=None,
        description="true = licytacja (komornicza, syndyk, przetarg), false = zwykła sprzedaż",
    )
    heating: (
        Literal["urban", "gas", "electric", "boiler_room", "tiled_stove", "heat_pump", "other"]
        | None
    ) = Field(
        default=None,
        description="ogrzewanie: urban = miejskie/sieciowe, gas = gazowe, electric = "
        "elektryczne, boiler_room = kotłownia (osiedlowa/budynkowa), tiled_stove = piece "
        "kaflowe, heat_pump = pompa ciepła, other = inne",
    )
    street: str | None = Field(default=None, description="ulica bez prefiksu „ul.”")
    building_no: str | None = Field(default=None, description="numer budynku (bez lokalu)")
    district: str | None = Field(default=None, description="dzielnica Warszawy")
    broker: bool | None = Field(
        default=None, description="true = sprzedaż przez pośrednika/biuro, false = bezpośrednio"
    )
    broker_fee_pct: float | None = Field(
        default=None, ge=0, le=10, description="prowizja kupującego w %, jeśli podana"
    )
    monthly_admin_fee: float | None = Field(
        default=None, ge=0, description="czynsz administracyjny zł/mies., jeśli opisany"
    )
    key_money: float | None = Field(default=None, ge=0, description="odstępne w zł, jeśli podane")
    utilities: str | None = Field(default=None, description="opis/kwota opłat za media")
    floor: int | None = Field(default=None, ge=-1, le=100, description="piętro (parter = 0)")
    rooms: int | None = Field(default=None, ge=1, le=20)
    market: Literal["primary", "secondary"] | None = Field(default=None)
    advertiser_name: str | None = Field(
        default=None,
        max_length=200,
        description="nazwa biura nieruchomości lub osoby ogłaszającej (z treści/podpisu)",
    )
    agent_name: str | None = Field(
        default=None, max_length=200, description="imię i nazwisko osoby kontaktowej (agenta)"
    )
    confidence: Confidence = Field(
        default_factory=Confidence, description="pewność 0–1 dla pól kluczowych"
    )


def facts_json_schema() -> dict[str, Any]:
    """Schemat JSON dla dostawcy: wszystkie pola wymagane (null zamiast pominięcia)."""
    schema = ListingFacts.model_json_schema()
    schema["required"] = list(schema["properties"])
    schema["additionalProperties"] = False
    conf = schema.get("$defs", {}).get("Confidence")
    if conf:
        conf["required"] = list(conf["properties"])
        conf["additionalProperties"] = False
    return schema


class LlmProvider(Protocol):
    name: str
    model: str | None

    def extract(self, listing_text: str, known_fields: dict[str, Any]) -> dict[str, Any]:
        """Surowy obiekt JSON odpowiedzi. Rzuca ProviderAuthError / ProviderUnavailable /
        InvalidResponse."""
        ...


@dataclass
class ExtractResult:
    provider: str
    model: str | None
    raw: dict[str, Any] | None = None
    facts: ListingFacts | None = None
    attempts: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return self.facts is not None


def extract_facts(
    provider: LlmProvider, listing_text: str, known_fields: dict[str, Any], *, retries: int = 1
) -> ExtractResult:
    """Wywołanie z walidacją schematu; odpowiedź niezgodna → jedno ponowienie (LLM-02).

    ProviderAuthError / ProviderUnavailable są przepuszczane (przełączanie — LLM-04).
    """
    res = ExtractResult(provider=provider.name, model=provider.model)
    for _ in range(retries + 1):
        res.attempts += 1
        try:
            raw = provider.extract(listing_text, known_fields)
        except InvalidResponse as e:
            res.errors.append(str(e))
            log.warning("%s: odpowiedź niepoprawna: %s", provider.name, e)
            continue
        res.raw = raw
        res.model = provider.model
        try:
            res.facts = ListingFacts.model_validate(raw)
            return res
        except ValidationError as e:
            msg = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
            res.errors.append(f"schemat: {msg}")
            log.warning("%s: odpowiedź niezgodna ze schematem: %s", provider.name, msg)
    return res
