---
type: concept
title: Architektura
updated: 2026-12-14
status: projekt (przed implementacją)
---

# Architektura

> Strona utrzymywana przez Claude Code. Opisuje stan **docelowy z planu** do czasu implementacji; po każdym kroku aktualizowana do stanu faktycznego.

## Warstwy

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

## Przepływ danych `run`

1. **scan** — profile sprzedaży → `listing`/`property` (nowe: stan „oczekuje”), historia cen, aktywność; profile najmu → `rental`.
2. **analyze** — dla oczekujących (limit 100): szczegóły ogłoszenia → LLM → geokodowanie.
3. **match + recalc** — dopasowanie najmu (promień, metraż, pokoje) → mediana najmu → inwestycja, ROI, kredyt → rabat (oferty/RCN) → okazja.
4. **report** — sekcje z plików kryteriów, okazje na górze, błędy.

`rcn-sync` działa niezależnie (co miesiąc) i po nim następuje `recalc --all`.

## Kluczowe założenia modelu

- `property` (mieszkanie) ↔ wiele `listing` (ogłoszeń) — [decyzja 0006](../decisions/0006-nieruchomosc-i-ogloszenia.md).
- Wartość efektywna pola = nadpisanie ręczne > LLM/skan.
- Relacja `property_rental` wiele-do-wielu z flagami `auto/excluded/manual`.
- Zadania: `job_run` + `job_lock` w bazie (jedna instancja na rodzaj zadania).

## Wdrożenie

- Rozwój: Windows 11, uruchomienie lokalne, Harmonogram zadań.
- Docelowo: Docker Compose na serwerze Linux w LAN, bez logowania; cron; wolumeny: baza, kopie, profil przeglądarki, konfiguracja.
