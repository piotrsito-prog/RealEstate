---
type: decision
id: "0002"
title: Python + SQLite + FastAPI, wdrożenie Docker Compose
date: 2026-12-14
status: accepted
---

# 0002 — Stos technologiczny

**Decyzja.** Python 3.14 (pierwotnie 3.12; zmienione przy planowaniu E1.1, bo 3.14 jest zainstalowany i stabilny), uv jako menedżer środowiska, SQLite przez SQLAlchemy + Alembic, httpx, Playwright tylko przy blokadzie, FastAPI (WWW z szablonami + REST `/api/v1`), Nominatim. Rozwój na Windows 11; po testach wdrożenie Docker Compose na serwer Linux w LAN, z Claude Code w kontenerze (token `CLAUDE_CODE_OAUTH_TOKEN`).

**Uzasadnienie i alternatywy.** [knowledge/tech-stack.md](../knowledge/tech-stack.md).

**Konsekwencje.** Kod niezależny od systemu (GEN-02); przejście na PostgreSQL możliwe zmianą konfiguracji.
