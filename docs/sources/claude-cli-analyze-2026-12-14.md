---
type: source
title: claude -p — format wyniku i analiza 3 ogłoszeń (2026-12-14)
date: 2026-12-14
method: Claude Code CLI 2.1.346, `claude -p` z `--json-schema`; `realestate analyze` w osobnej konfiguracji (katalog tymczasowy), llm.max_per_run 3
---

# claude -p — weryfikacja (2026-12-14)

## Próba formatu (1 wywołanie, sztuczny tekst)
`claude -p --output-format json --model haiku --tools "" --no-session-persistence --system-prompt … --json-schema …`, treść przez stdin, bez `ANTHROPIC_API_KEY` w otoczeniu.
- Wynik: jeden obiekt JSON z polami `type: "result"`, `subtype: "success"`, `is_error`, `api_error_status`, `result` (tekst JSON), **`structured_output`** (obiekt zgodny ze schematem), `modelUsage` (klucz = pełna nazwa modelu: `claude-haiku-5-5`), `total_cost_usd`, `duration_ms` (~3 s), `num_turns: 2`.
- Koperta tej próby (bez szczegółów czasowych) jest podstawą fixtures `tests/fixtures/llm/*.json`; `claude_invalid.json` i `claude_auth_error.json` są **syntetyczne** (błędu uwierzytelnienia nie da się wywołać bezpiecznie na żywo — kształt wg pól `is_error`/`api_error_status`).

## Analiza na żywo (3 nieruchomości, Mokotów, skan sprzedaży: 1 strona, 3 strony ogłoszeń)
Czas: 33 s dla 3 analiz (~10 s na wywołanie z uruchomieniem procesu), wszystkie poprawne za pierwszym razem, 0 zapytań Nominatim (pinezki portalu, brak numerów budynków).

| Ogłoszenie | Opis (skrót) | LLM | Ocena |
|---|---|---|---|
| ID4Epep, 42 m² | „przeszło generalny remont… w pełni wyposażone… w cenie meble” | `ready`, umeblowane, pośrednik, czynsz 1100 | zgodne |
| ID4Ep9K, 48 m² | brak informacji o stanie; „czynsz ok. 800 zł” | `renovation: null`, `furnished: null`, czynsz 800 | zgodne (brak danych → null; w E1.5 założenie `partial`) |
| ID4Ep9m, 47 m² | „wymaga remontu, częściowo odświeżony (ściany, parkiet)” | `partial`, czynsz 1000, ogrzewanie miejskie w `utilities` | dyskusyjne `partial`/`full` — akceptowalne |

Pewność (`confidence`) dla pól bez danych: 0–0,1 — model nie zgaduje. `claude_ok.json` = koperta próby z `structured_output` z pierwszej analizy (bez opisu ogłoszenia — opisy zawierały imię i telefon agenta).
