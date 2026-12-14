---
type: index
title: RealEstate — spis dokumentacji
updated: 2026-12-14
---

# RealEstate — dokumentacja

Aplikacja cyklicznie wyszukuje oferty sprzedaży mieszkań (głównie Warszawa), liczy opłacalność zakupu pod wynajem i raportuje najlepsze okazje.

Dokumentacja jest w układzie [Open Knowledge Format](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing) (Markdown + nagłówek YAML z polem `type`) i prowadzona według wzorca **LLM wiki**: Claude Code utrzymuje ją na bieżąco na koniec każdego kroku (zasady w [CLAUDE.md](../CLAUDE.md)).

## Struktura

| Katalog | `type` | Zawartość |
|---|---|---|
| [spec/](spec/) | `spec` | Wymagania z identyfikatorami, kryteriami akceptacji i statusem — **jedyne źródło prawdy o tym, co aplikacja robi** |
| [plans/](plans/) | `plan` | Plan każdego kroku realizacji (tworzony w trybie planowania Claude Code) |
| [decisions/](decisions/) | `decision` | Krótkie zapisy decyzji (ADR) |
| [knowledge/](knowledge/) | `concept` | Wiedza: architektura, technologie, portale, RCN, podatki |
| [sources/](sources/) | `source` | Surowe materiały źródłowe, z których powstaje wiedza |
| [log.md](log.md) | `log` | Dziennik zmian dokumentacji |

## Specyfikacja

- [overview.md](spec/overview.md) — cel, zakres, słownik, konwencje wymagań
- [data-model.md](spec/data-model.md) — model danych (DATA)
- [config.md](spec/config.md) — konfiguracja i wartości domyślne (CFG)
- [scan.md](spec/scan.md) — skanowanie portali (SCAN)
- [rental.md](spec/rental.md) — oferty najmu i dopasowanie (RENT)
- [llm.md](spec/llm.md) — analiza ogłoszeń przez LLM i geokodowanie (LLM, GEO)
- [analysis.md](spec/analysis.md) — opłacalność, kredyt, okazje (CALC)
- [rcn.md](spec/rcn.md) — Rejestr Cen Nieruchomości (RCN)
- [web-api.md](spec/web-api.md) — CLI, strona WWW, REST API, zadania w tle (CLI, WEB, API, JOB)
- [report.md](spec/report.md) — raport e-mail (REP)
- [operations.md](spec/operations.md) — wdrożenie, harmonogram, kopie, jakość (OPS, DEV)

## Etapy i stan

| Etap | Zakres | Status |
|---|---|---|
| E1.1 | Szkielet: projekt, konfiguracja, modele + migracje, szkielet CLI, kopie bazy | **done** — [plan](plans/E1.1.md) |
| E1.2 | Skan sprzedaży Otodom: profile, zapis, historia cen, cookies/Playwright | **done** — [plan](plans/E1.2.md) |
| E1.3 | Skan najmu Otodom, geokodowanie Nominatim, reguły aktywności | planned |
| E1.4 | Analiza ogłoszeń przez LLM (`claude -p`, interfejs dostawców) | planned |
| E1.5 | Dopasowanie najmu, ROI, scenariusz kredytowy, rabat vs mediana ofert, okazje | planned |
| E1.6 | WWW: lista, filtry, sortowanie, zapisane kryteria, statusy | planned |
| E1.7 | WWW: szczegóły, edycja, wykluczenia, przeliczanie, uruchamianie zadań | planned |
| E2 | Raport e-mail, Rejestr Cen Nieruchomości | planned |
| E3 | OLX, telefony, kandydaci do scalenia | planned |
| E4 | Wdrożenie Docker na serwer Linux, Claude z tokenem | planned |
| E5 | Rozbudowa logiki kredytowej, kompletne API pod Androida | planned |

## Do zmiany (przypomnienia)

- **`scan.max_details_per_run` = 10** — wartość tymczasowa na czas sprawdzania E1.2 (decyzja użytkownika 2026-12-14). Skan próbny 2026-12-14 działał poprawnie (2 przebiegi, 0 blokad). Po potwierdzeniu przez użytkownika zwiększyć (rekomendacja: 150) w `config.py`, `config.example.yaml` i `spec/config.md`. Przypomniano przy zamknięciu E1.2; przypomnieć przy planowaniu E1.3.

## Wiedza

- [architecture.md](knowledge/architecture.md) — architektura i przepływ danych
- [tech-stack.md](knowledge/tech-stack.md) — wybrane technologie z uzasadnieniem
- [otodom.md](knowledge/otodom.md), [olx.md](knowledge/olx.md) — portale (Otodom: zweryfikowane ścieżki JSON i parametry URL)
- [rcn.md](knowledge/rcn.md) — Rejestr Cen Nieruchomości
- [costs-and-taxes.md](knowledge/costs-and-taxes.md) — koszty zakupu i podatki
- [claude-headless.md](knowledge/claude-headless.md) — Claude Code bez okna na serwerze
- [dev-workflow.md](knowledge/dev-workflow.md) — sposób pracy
- [dev-environment.md](knowledge/dev-environment.md) — środowisko deweloperskie, pułapki Windows
