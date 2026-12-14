---
type: concept
title: Sposób pracy (lekkie SDD + LLM wiki)
updated: 2026-12-14
---

# Sposób pracy

Jedna osoba + Claude Code. Lekkie spec-driven development, bez ciężkich frameworków ([decyzja 0001](../decisions/0001-lekkie-sdd-okf-llm-wiki.md)).

## Cykl kroku (np. E1.2)

1. **Gałąź**: `git switch -c e1.2-otodom-sale`.
2. **Plan**: tryb planowania w Claude Code → plan zapisany jako `docs/plans/E1.2.md` (`type: plan`) z listą realizowanych identyfikatorów wymagań. Wzór: [plans/_template.md](../plans/_template.md).
3. **Statusy**: wymagania kroku → `in-progress`.
4. **Implementacja z testami** (DEV-01); małe commity z ID wymagań w opisie, np. `SCAN-04: deduplikacja po portal_id`.
5. **Zmiana wymagań w trakcie** → poprawka w `docs/spec/` (nie tylko w kodzie) + wpis w `log.md`; istotna → `docs/decisions/`.
6. **Zamknięcie** (DEV-02, DEV-03):
   - kryteria akceptacji spełnione, testy przechodzą,
   - statusy → `done`,
   - aktualizacja wiki: `knowledge/architecture.md`, `knowledge/tech-stack.md`, strony tematyczne (np. `otodom.md`) o nowe ustalenia,
   - surowe materiały (przykładowe odpowiedzi, fragmenty dokumentacji) → `docs/sources/`,
   - wpis w `docs/log.md`, stan etapu w `docs/index.md`.
7. **Scalenie** do `main`.

## Zasady wiki (LLM wiki / OKF)

- Każdy plik ma nagłówek YAML z polem `type` (`spec`, `plan`, `decision`, `concept`, `source`, `log`, `index`).
- Jedna strona = jeden temat; linki względne między stronami.
- Wiedza ustalona empirycznie (zachowanie portali, pola API) ma datę i źródło.
- Strony wiedzy opisują stan faktyczny; gdy kod się zmienia, strona też.
