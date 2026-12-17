# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

RealEstate — aplikacja (Python) cyklicznie skanująca portale z ofertami sprzedaży mieszkań (Warszawa), licząca opłacalność zakupu pod wynajem i raportująca okazje. Dla jednego użytkownika; CLI + lokalna strona WWW + REST API.

## Status

Zrobione: **E1.1** (szkielet), **E1.2** (skan sprzedaży Otodom), **E1.3** (skan najmu, geokodowanie Nominatim), **E1.4** (analiza LLM `claude -p`), **E1.5** (dopasowanie najmu, ROI, kredyt, okazje), **E1.6** (WWW: lista, filtry, kryteria, statusy; `/api/v1`), **E1.7** (szczegóły, edycja, najem, zadania w tle z blokadami), **E1.7.1** (zatrzymanie i wycofanie zadań), **E1.7.2** (statystyki bazy, ciemny motyw), **E1.7.3** (analiza LLM tylko dla wybranych ofert: kolejka, okno czasowe), **E1.8** (mapa OSM i oferty najmu z mapy, wzory, próba rabatu, ogrzewanie, stan deweloperski), **E1.9** (mapy okolicy i próby rabatu, udział, licytacja, edycja z wartościami bieżącymi), **E2** (RCN: synchronizacja WFS/GeoPackage, porównanie transakcyjne, dwa wskaźniki okazji, sekcja i mapa próby RCN), **E3.1** (OLX sprzedaż i najem, telefony z opisu i ręcznie, kandydaci do scalenia, scal/rozdziel), **E1.15** (dostęp z LAN), **E1.14** (koszty remontu/umeblowania), **E1.11** (lokalizacja z mapy), **E1.10** (automatyczne scalanie), **E1.12** (potencjał podziału z rzutu), **E1.13** (przychód po podziale), **E1.16** (statystyki skanów per portal, wnioski), **E3.2** (Adresowo.pl: listy dzielnic, filtr lokalny, data z ID, scalanie przy metrażu zaokrąglonym), **E3.3** (Oferty.net: filtry w adresie, wczesny koniec listy wg daty, klucz źródła `listing.source_ref` i scalanie po nim, `exclude_owner`, telefon ze strony ogłoszenia). Następny krok: **E3.4** (refaktoryzacja wtyczek) — [docs/plans/E3.md](docs/plans/E3.md); E4 (raport e-mail) później. Stan etapów: [docs/index.md](docs/index.md).

## Dokumentacja — czytaj przed pracą

- [docs/index.md](docs/index.md) — spis, etapy i ich stan.
- `docs/spec/` — wymagania z ID (np. `SCAN-04`) — **jedyne źródło prawdy o tym, co aplikacja robi**. Czytaj pliki obszarów dotyczących bieżącego kroku.
- `docs/plans/E?.?.md` — plan bieżącego kroku.
- `docs/knowledge/` — wiki: architektura, stos technologiczny, portale, RCN, podatki, Claude bez okna.
- `docs/decisions/` — decyzje (ADR). Nie łam ich bez nowej decyzji.

## Sposób pracy (szczegóły: docs/knowledge/dev-workflow.md)

1. Każdy krok (E1.1 … E6) na osobnej gałęzi, np. `e1.2-otodom-sale`.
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
- Kody wyjścia CLI: 0 OK, 1 błąd, 2 konfiguracja, 3 niezaimplementowane.
- Czas w bazie: naiwny UTC (`realestate.db.utcnow`).
- Teksty wypisywane w konsoli (CLI, logi WARNING+) tylko ze znakami z cp1250 — bez „−”, „→”, „≤”, „²” (inaczej `UnicodeEncodeError` na Windows).
- Pułapki środowiska Windows: [docs/knowledge/dev-environment.md](docs/knowledge/dev-environment.md).

## Commands

```
uv sync                                   # środowisko i zależności
uv run playwright install chromium        # przeglądarka dla Playwright
uv run pytest                             # testy (bez sieci)
uv run pytest tests/test_config.py::test_missing_file   # pojedynczy test
uv run ruff check . && uv run ruff format --check .     # lint i format
uv run realestate --help                  # CLI (konfiguracja: --config / REALESTATE_CONFIG / ./config.yaml)
uv run realestate config check
uv run realestate db upgrade              # migracje (SQLite: w transakcji)
uv run realestate db refresh-details      # ogrzewanie/stan wykończenia z migawek ogłoszeń (bez sieci)
uv run realestate scan [--profile NAME]   # skan sprzedaży i najmu (sieć!)
uv run realestate analyze [--since "RRRR-MM-DD GG:MM" | --since-hours N | --queue-only | --all-pending] [--include-analyzed]
                                          # analiza LLM: kolejka + okno czasowe (domyślnie 24 h), od najnowszych
uv run realestate analyze --property ID [--force] [--floorplan]   # jedna nieruchomość (rzut: LLM-08)
uv run realestate analyze-floorplan --property ID | --all-pending [--force]   # potencjał podziału z rzutu
uv run realestate recalc [--property ID | --all]      # dopasowanie najmu, ROI, okazje
uv run realestate rcn-sync [--teryt 1465] [--file PACZKA.gpkg] [--no-geocode]
                                          # RCN: transakcje z WFS (sieć!) lub pliku + recalc wszystkich
uv run realestate merge find              # kandydaci do scalenia (DATA-07) bez skanu
uv run realestate merge auto              # scalanie automatyczne pewnych duplikatów (DATA-12)
uv run realestate run                     # scan → analyze → recalc (raport: E4)
uv run realestate serve [--host H --port P]   # strona http://127.0.0.1:8000, API /api/v1, /docs
uv run realestate serve --lan             # nasłuch na IP w sieci lokalnej (zapora: scripts/windows/allow-lan.ps1)
uv run realestate --trigger cron run      # wyzwalacz w historii przebiegów (cli/cron/web)
uv run python scripts/capture_fixture.py URL NAZWA   # nowa fixture Otodom
uv run python scripts/capture_fixture.py --portal olx URL NAZWA [--ids 1,2]   # fixture OLX
uv run python scripts/capture_fixture.py --portal adresowo URL NAZWA [--ids 1,2] [--from-html PLIK]   # fixture Adresowo
uv run python scripts/capture_fixture.py --portal oferty_net URL NAZWA [--ids 1,2] [--from-html PLIK]   # fixture Oferty.net
```

Nowa migracja po zmianie modeli (`src/realestate/db/models.py`): wygeneruj autogenerate przez `realestate.services.db_admin.alembic_config(url)` + `alembic.command.revision(..., autogenerate=True)` na bazie po `upgrade`, przejrzyj plik w `src/realestate/migrations/versions/`; test `test_models_match_migrations` wykrywa brak migracji. Każdą nową migrację sprawdź też na kopii prawdziwej bazy (sqlite3 backup API do scratchpadu) — pusta baza testowa nie pokazuje błędów kluczy obcych przy przebudowie tabel.

## Environment notes

- Windows 11; shell is PowerShell 5.1 (Git Bash also available). Docelowo serwer Linux (Docker Compose).
- Pliki tekstowe zapisuj jako UTF-8 (PowerShell `>` tworzy UTF-16 — tak powstał pierwotny README, już przekonwertowany). Skrypty `.ps1` z polskimi znakami: UTF-8 z BOM.
