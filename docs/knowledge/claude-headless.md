---
type: concept
title: Claude Code bez okna (claude -p) na serwerze
updated: 2026-12-14
sources: [../sources/research-2026-12-14.md]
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
- Przypomnienie o odnowieniu tokena: zapisz datę wygenerowania w `.env` (`CLAUDE_TOKEN_CREATED=YYYY-MM-DD`) — system ostrzega 30 dni przed upływem roku.
