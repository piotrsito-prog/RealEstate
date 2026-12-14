---
type: concept
title: Architektura
updated: 2026-12-14
status: E1.1 zrealizowany (szkielet); dalsze warstwy — projekt
---

# Architektura

> Strona utrzymywana przez Claude Code. Sekcja „Stan faktyczny” opisuje kod; „Docelowo” — projekt z planu.

## Stan faktyczny (po E1.1)

```
src/realestate/
  cli.py              Typer — tylko interfejs; kody wyjścia 0/1/2(konfiguracja)/3(niezaimplementowane)
  config.py           AppConfig (pydantic, extra=forbid) z config.yaml; Secrets (pydantic-settings) z .env/środowiska
  logging_setup.py    plik z rotacją + konsola (WARNING+), SecretMaskingFilter
  db/
    base.py           Base z konwencją nazw ograniczeń; utcnow() — naiwny UTC
    models.py         14 tabel z docs/spec/data-model.md; enumy jako tekst + CHECK
    session.py        engine (SQLite: foreign_keys=ON, WAL), sessionmaker
  migrations/         Alembic w pakiecie (script_location = realestate:migrations), render_as_batch
    versions/0001_initial.py
  services/
    db_admin.py       upgrade()/check() — Alembic programowo
    properties.py     effective_value / set_override / clear_override / current_price
    backup.py         kopia przez sqlite3 backup API + rotacja (dzienne/miesięczne)
scripts/windows/register-tasks.ps1   Harmonogram zadań: run i backup codziennie, rcn-sync miesięcznie
tests/                              pytest; baza tymczasowa na migracjach (conftest.write_config)
```

Zasady wprowadzone w E1.1:
- **Konfiguracja**: ścieżki względne liczone od katalogu pliku konfiguracji; nieznane klucze = błąd; wybór pliku `--config` > `REALESTATE_CONFIG` > `./config.yaml`.
- **Wartość efektywna** pola nieruchomości: `property_override` > kolumna `property` (dla `price`: najniższa cena aktywnego ogłoszenia). Dozwolone pola: `OVERRIDABLE_FIELDS` w `services/properties.py`.
- **Schemat** zmienia się wyłącznie migracjami; test `alembic check` pilnuje zgodności modeli z migracjami.
- **CLI** importuje usługi leniwie (szybki start, brak zależności dla komend niezaimplementowanych).

## Docelowo — warstwy

```
┌───────────┐  ┌────────────────────┐  ┌──────────────┐
│ CLI       │  │ WWW (szablony)     │  │ REST /api/v1 │   ← interfejsy, bez logiki
└─────┬─────┘  └─────────┬──────────┘  └──────┬───────┘
      └──────────────────┼────────────────────┘
                 ┌───────▼────────┐
                 │ usługi         │  scan, analyze, match, calc, rcn, report, jobs, backup
                 └───────┬────────┘
     ┌──────────┬────────┼─────────┬────────────┬───────────┐
┌────▼────┐ ┌───▼───┐ ┌──▼───┐ ┌───▼─────┐ ┌────▼────┐ ┌────▼────┐
│ portale │ │ LLM   │ │ geo  │ │ RCN WFS │ │ SMTP    │ │ baza    │
│ wtyczki │ │ dost. │ │Nomin.│ │         │ │ Gmail   │ │ SQLite  │
└─────────┘ └───────┘ └──────┘ └─────────┘ └─────────┘ └─────────┘
```

Zasada (GEN-01): CLI, WWW i API wywołują te same funkcje usług. Integracje zewnętrzne są za interfejsami (wtyczki portali, dostawcy LLM), co pozwala testować bez sieci.

## Docelowo — przepływ `run`

1. **scan** — profile sprzedaży → `listing`/`property` (nowe: `analysis_state = pending`), historia cen, aktywność; profile najmu → `rental`.
2. **analyze** — dla oczekujących (limit 100): szczegóły ogłoszenia → LLM → geokodowanie.
3. **match + recalc** — dopasowanie najmu → mediana najmu → inwestycja, ROI, kredyt → rabat (oferty/RCN) → okazja.
4. **report** — okazje na górze, sekcje z plików kryteriów, błędy.

`rcn-sync` działa niezależnie (co miesiąc), po nim `recalc --all`.

## Wdrożenie

- Rozwój: Windows 11, `uv run realestate …`, Harmonogram zadań.
- Docelowo: Docker Compose na serwerze Linux w LAN, bez logowania; cron; wolumeny: baza, kopie, profil przeglądarki, konfiguracja.
