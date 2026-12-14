---
type: spec
title: Wdrożenie, harmonogram, kopie, jakość
area: OPS, DEV
updated: 2026-12-14
---

# Eksploatacja

### OPS-01 — Harmonogram
Program wykonuje jednorazowe przebiegi; cykliczność zapewnia system: Harmonogram zadań Windows (testy) lub cron na serwerze (E4). Domyślnie: `run` raz dziennie, `rcn-sync` raz w miesiącu, `backup` raz dziennie. Przykładowe wpisy harmonogramu są w repo.
- Etap: E1.1 (Windows), E4 (cron) · Status: in-progress (Windows: scripts/windows/register-tasks.ps1; cron: E4)

### OPS-02 — Docker Compose
Wdrożenie na serwer Linux w sieci lokalnej przez Docker Compose: kontener aplikacji (`serve`) i harmonogram (cron w kontenerze lub osobny serwis), wolumeny na bazę, kopie, profil przeglądarki i konfigurację. Obraz zawiera Playwright z przeglądarką i Claude Code CLI. Uwierzytelnienie Claude przez `CLAUDE_CODE_OAUTH_TOKEN` (z `claude setup-token`); `ANTHROPIC_API_KEY` nie może być ustawione w kontenerze, jeśli dostawcą jest `claude_cli` (ma pierwszeństwo).
- Akceptacja: `docker compose up` na czystym serwerze uruchamia stronę; `docker compose run app run` wykonuje pełny przebieg.
- Etap: E4 · Status: planned

### OPS-03 — Kopie zapasowe
Codzienna kopia bazy SQLite (spójna — przez API kopii SQLite, nie kopiowanie pliku w trakcie zapisu) do `backup.dir`, rotacja 14 dziennych i 6 miesięcznych. Nieudana kopia → ostrzeżenie w raporcie.
- Akceptacja: test rotacji na podstawionym czasie.
- Etap: E1.1 · Status: done

### OPS-04 — Logi
Logi strukturalne do pliku z rotacją oraz do `job_run.log`; bez sekretów (CFG-03).
- Etap: E1.1 · Status: done

# Jakość i sposób pracy

### DEV-01 — Testy bez sieci
Parsery portali, RCN, Nominatim i LLM testowane na zapisanych odpowiedziach (`tests/fixtures/`). Testy nie wykonują zapytań sieciowych. Obliczenia testowane na przykładach z [analysis.md](analysis.md).
- Etap: od E1.1 · Status: done (zasada obowiązuje w kolejnych krokach)

### DEV-02 — Kryteria akceptacji
Krok jest zakończony, gdy: kryteria akceptacji wymagań kroku są spełnione, testy przechodzą, statusy w `docs/spec/` są zaktualizowane, wiki zaktualizowana (DEV-03).
- Etap: każdy · Status: planned

### DEV-03 — Utrzymanie wiki
Na koniec każdego kroku: aktualizacja `docs/knowledge/` (w tym `architecture.md` i `tech-stack.md`), nowe decyzje w `docs/decisions/`, wpis w `docs/log.md`, stan etapów w `docs/index.md`. Szczegóły: [dev-workflow.md](../knowledge/dev-workflow.md).
- Etap: każdy · Status: planned
