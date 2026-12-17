"""Ocena rzutu mieszkania przez model z widzeniem (LLM-08).

`claude -p` z jedynym narzędziem `Read`, w katalogu tymczasowym z kopią obrazka (`plan.<ext>`),
bez sesji; wynik przez `--json-schema` (`structured_output`). Kryterium podziału na dwa lokale:
łazienka/WC naprzeciw wejścia, mniej więcej na osi mieszkania — z przedpokoju można
poprowadzić ścianę dzielącą tak, by każda część miała dostęp do wejścia i do pionu wodno-
kanalizacyjnego (knowledge/claude-headless.md, plan E1.12).
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from realestate.config import Llm, Secrets

from .base import InvalidResponse, ProviderUnavailable
from .claude_cli import ClaudeCliProvider, Runner

log = logging.getLogger(__name__)

Tri = Literal["yes", "no", "uncertain"]


class FloorplanAssessment(BaseModel):
    """Wynik oceny rzutu (LLM-08)."""

    model_config = ConfigDict(extra="forbid")

    is_floorplan: bool = Field(description="czy obraz to rzut mieszkania (nie zdjęcie, nie 3D)")
    entrance_position: str | None = Field(
        default=None, description="gdzie jest wejście do mieszkania (ściana, część rzutu)"
    )
    bathroom_position: str | None = Field(default=None, description="gdzie jest łazienka")
    wc_position: str | None = Field(default=None, description="gdzie jest osobne WC, jeśli jest")
    bathroom_opposite_entrance_central: Tri = Field(
        description="czy łazienka/WC leży naprzeciw wejścia, mniej więcej centralnie"
    )
    split_potential: Tri = Field(description="czy rzut daje się podzielić na dwa lokale")
    reason: str = Field(max_length=1500, description="krótkie uzasadnienie po polsku")
    confidence: float = Field(ge=0, le=1, description="pewność oceny 0–1")


def assessment_schema() -> dict[str, Any]:
    schema = FloorplanAssessment.model_json_schema()
    schema["required"] = list(schema["properties"])
    schema["additionalProperties"] = False
    return schema


FLOORPLAN_PROMPT = """Jesteś ekspertem od rzutów mieszkań i podziału lokali w Polsce.
Otrzymasz plik z obrazkiem rzutu mieszkania. Przeczytaj go narzędziem Read i oceń, czy mieszkanie
da się podzielić na dwa samodzielne lokale (dwie kawalerki / mikro-mieszkania).
Kluczowa przesłanka: łazienka lub WC leży naprzeciw wejścia do mieszkania, mniej więcej
centralnie (na osi mieszkania) — wtedy od przedpokoju można poprowadzić ścianę dzielącą, a obie
części mają dostęp do wejścia (wspólny mały korytarz) i do pionu wodno-kanalizacyjnego
(drugą łazienkę i aneks kuchenny da się podłączyć do tego samego pionu).
Zasady:
- Nie zgaduj: gdy obraz nie jest rzutem (zdjęcie, wizualizacja 3D, plansza bez układu pomieszczeń)
  albo jest nieczytelny — is_floorplan=false lub odpowiedzi "uncertain".
- split_potential: "yes" — łazienka/WC naprzeciw wejścia, centralnie, a pokoje rozkładają się po
  obu stronach osi; "no" — łazienka przy jednym końcu/boku, układ amfiladowy lub nie da się
  wydzielić dwóch części z oknami; "uncertain" — pozostałe przypadki.
- Opisy położenia krótkie (np. "ściana północna, środek", "lewy dolny róg").
- reason: 1–3 zdania po polsku.
Zwróć wyłącznie obiekt JSON zgodny ze schematem."""


class FloorplanAssessor:
    """`claude -p --tools Read` na obrazku rzutu (LLM-08)."""

    name = "claude_cli"

    def __init__(self, cfg: Llm, model: str, secrets: Secrets | None = None,
                 run: Runner = subprocess.run):  # fmt: skip
        self.cfg = cfg
        self.model_alias = model
        self._cli = ClaudeCliProvider(cfg, secrets, run)  # env() i parse() wspólne z analizą
        self._run = run
        self.model: str | None = model

    def command(self) -> list[str]:
        exe = shutil.which(self.cfg.command) or self.cfg.command
        return [
            exe, "-p", "--output-format", "json", "--model", self.model_alias,
            "--tools", "Read", "--allowedTools", "Read", "--no-session-persistence",
            "--system-prompt", FLOORPLAN_PROMPT,
            "--json-schema", json.dumps(assessment_schema(), ensure_ascii=False),
        ]  # fmt: skip

    def assess_raw(self, image: bytes, suffix: str, context: str) -> dict[str, Any]:
        """Jedno wywołanie modelu; wynik = słownik (jeszcze bez walidacji)."""
        with tempfile.TemporaryDirectory(prefix="realestate-plan-") as cwd:
            name = "plan" + (suffix if suffix.startswith(".") else f".{suffix}")
            Path(cwd, name).write_bytes(image)
            prompt = f"Przeczytaj plik {name} (rzut mieszkania) i oceń go.\n{context}".strip()
            try:
                proc = self._run(
                    self.command(), input=prompt, capture_output=True, text=True,
                    encoding="utf-8", timeout=self.cfg.timeout_s, env=self._cli.env(), cwd=cwd,
                )  # fmt: skip
            except FileNotFoundError as e:
                raise ProviderUnavailable(f"brak programu {self.cfg.command!r}") from e
            except subprocess.TimeoutExpired as e:
                raise ProviderUnavailable(f"przekroczony czas {self.cfg.timeout_s} s") from e
        data = self._cli.parse(proc.returncode, proc.stdout or "", proc.stderr or "")
        self.model = self._cli.model or self.model_alias
        return data


AssessOutcome = tuple[FloorplanAssessment | None, dict | None, int, list[str]]


def assess(
    assessor, image: bytes, suffix: str, context: str = "", max_attempts: int = 2
) -> AssessOutcome:
    """Ocena z walidacją i jednym ponowieniem (jak `extract_facts`).

    Zwraca (wynik lub None, surowy JSON ostatniej próby, liczba prób, błędy)."""
    errors: list[str] = []
    raw: dict | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            raw = assessor.assess_raw(image, suffix, context)
            return FloorplanAssessment.model_validate(raw), raw, attempt, errors
        except (ValidationError, InvalidResponse) as e:
            errors.append(f"próba {attempt}: {str(e)[:300]}")
            log.warning("rzut: niepoprawna odpowiedź (próba %s)", attempt)
    return None, raw, max_attempts, errors
