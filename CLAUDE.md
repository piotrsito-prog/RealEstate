# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

RealEstate — aplikacja (Python) cyklicznie skanująca portale z ofertami sprzedaży mieszkań (Warszawa), licząca opłacalność zakupu pod wynajem i raportująca okazje. Dla jednego użytkownika; CLI + lokalna strona WWW + REST API.

## Status

Faza: specyfikacja gotowa, brak kodu. Następny krok: **E1.1** (szkielet). Stan etapów: [docs/index.md](docs/index.md).

## Dokumentacja — czytaj przed pracą

- [docs/index.md](docs/index.md) — spis, etapy i ich stan.
- `docs/spec/` — wymagania z ID (np. `SCAN-04`) — **jedyne źródło prawdy o tym, co aplikacja robi**. Czytaj pliki obszarów dotyczących bieżącego kroku.
- `docs/plans/E?.?.md` — plan bieżącego kroku.
- `docs/knowledge/` — wiki: architektura, stos technologiczny, portale, RCN, podatki, Claude bez okna.
- `docs/decisions/` — decyzje (ADR). Nie łam ich bez nowej decyzji.

## Sposób pracy (szczegóły: docs/knowledge/dev-workflow.md)

1. Każdy krok (E1.1 … E5) na osobnej gałęzi, np. `e1.2-otodom-sale`.
2. Plan kroku w trybie planowania → zapisz jako `docs/plans/E?.?.md` wg `docs/plans/_template.md`.
3. Implementacja z testami; testy bez sieci (fixtures w `tests/fixtures/`).
4. Commity małe, z ID wymagań w opisie.
5. Wymaganie okazało się złe → popraw `docs/spec/`, nie tylko kod.
6. **Na koniec każdego kroku (obowiązkowo):** statusy wymagań w `docs/spec/`, aktualizacja `docs/knowledge/architecture.md` i `docs/knowledge/tech-stack.md`, stron tematycznych o nowe ustalenia (z datą i źródłem), surowe materiały do `docs/sources/`, nowe decyzje do `docs/decisions/`, wpis w `docs/log.md`, stan w `docs/index.md`.

Każdy plik w `docs/` ma nagłówek YAML z polem `type` (Open Knowledge Format).

## Konwencje

- Dokumentacja po polsku; identyfikatory w kodzie, bazie, CLI i API po angielsku.
- Scraping wg [decyzji 0005](docs/decisions/0005-zasady-scrapingu.md): bez automatycznego rozwiązywania CAPTCHA i technik ukrywania automatu.
- Sekrety tylko w `.env` (poza repo), nigdy w logach.

## Commands

Brak — do uzupełnienia w E1.1 (instalacja, testy, lint, uruchomienie).

## Environment notes

- Windows 11; shell is PowerShell 5.1 (Git Bash also available). Docelowo serwer Linux (Docker Compose).
- `README.md` is currently encoded as UTF-16 LE (created via PowerShell `>` redirection), so git treats it as binary. Write text files as UTF-8 (e.g. `Set-Content -Encoding utf8`, or the Write tool) to keep diffs readable.
