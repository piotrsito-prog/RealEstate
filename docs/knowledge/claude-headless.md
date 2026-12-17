---
type: concept
title: Claude Code bez okna (claude -p) na serwerze
updated: 2026-12-16
sources: [../sources/research-2026-12-14.md, ../sources/claude-cli-analyze-2026-12-14.md]
---

# Claude Code w trybie bez okna

- `claude -p "<prompt>" --output-format json` — jednorazowe wywołanie, wynik JSON; używa subskrypcji Claude (Pro/Max/…).
- **Uwierzytelnienie na serwerze / w Dockerze** (oficjalnie udokumentowane, https://code.claude.com/docs/en/authentication):
  1. Na komputerze z przeglądarką: `claude setup-token` → token OAuth ważny **1 rok** (nie jest nigdzie zapisywany — skopiuj go do `.env`).
  2. W kontenerze: `CLAUDE_CODE_OAUTH_TOKEN=<token>`.
- **Kolejność poświadczeń**: zmienne dostawców chmurowych → `ANTHROPIC_AUTH_TOKEN` → `ANTHROPIC_API_KEY` (w `-p` zawsze wygrywa, jeśli ustawiony) → `apiKeyHelper` → `CLAUDE_CODE_OAUTH_TOKEN` → profile → login. **Nie ustawiaj `ANTHROPIC_API_KEY` w kontenerze**, jeśli ma być używana subskrypcja.
- Tryb `--bare` **nie czyta** `CLAUDE_CODE_OAUTH_TOKEN` — nie używać `--bare` z tokenem.
- Alternatywa: `claude auth login` i zamontowanie `~/.claude/.credentials.json` (0600) lub `CLAUDE_CONFIG_DIR`; ten login wygasa, `claude auth status --text` pokazuje kiedy.
- Ryzyko: zgłoszenia użytkowników o `401 Invalid bearer token` dla tokenów z `setup-token` (github.com/anthropics/claude-code/issues/8938) — stąd dostawca zapasowy (LLM-04).
- **Zweryfikowane 2026-12-14 (CLI 2.1.346)**: `--json-schema <schemat>` daje ustrukturyzowane wyjście w polu `structured_output` wyniku `--output-format json` (pole `result` zawiera ten sam JSON jako tekst); `modelUsage` ma pełną nazwę modelu. `--tools ""` wyłącza narzędzia, `--no-session-persistence` — zapis sesji. Treść można podać przez stdin (bez limitu długości wiersza poleceń Windows). Model `haiku`: ~3 s na krótkie wywołanie, ~10 s na ogłoszenie z uruchomieniem procesu.
- W aplikacji (`llm/claude_cli.py`) proces potomny działa w pustym katalogu tymczasowym (bez CLAUDE.md projektu), bez `ANTHROPIC_API_KEY`; `CLAUDE_CODE_OAUTH_TOKEN` z `.env` jest przekazywany.
- Przypomnienie o odnowieniu tokena: zapisz datę wygenerowania w `.env` (`CLAUDE_TOKEN_CREATED=YYYY-MM-DD`) — system ostrzega 30 dni przed upływem roku.

## Obrazki (E1.12, 2026-12-16)
- Model czyta obraz narzędziem `Read`: `--tools Read --allowedTools Read`, katalog roboczy = katalog tymczasowy z jedynym plikiem (`plan.jpg`), polecenie przez stdin („Przeczytaj plik plan.jpg …”). W `-p` bez dodatkowych uprawnień; `structured_output` jak przy `--tools ""`. Sonnet: ok. 13 s, 3 tury, ok. 0,05 USD wg cennika na rzut ([źródło](../sources/floorplan-trial-2026-12-16.md)).
