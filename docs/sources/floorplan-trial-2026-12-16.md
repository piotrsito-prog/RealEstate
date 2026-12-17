---
type: source
title: Próba oceny rzutów przez model z widzeniem (E1.12)
date: 2026-12-16
---

# Próba oceny rzutów — 2026-12-16

Środowisko: Claude Code CLI (`claude -p`), model `sonnet` (w `modelUsage`: `claude-sonnet-5-5`), kopia prawdziwej bazy po migracji 0014 (`fk []`, `integrity ok`).

## Wywołanie
- `claude -p --output-format json --model sonnet --tools Read --allowedTools Read --no-session-persistence --json-schema …`, katalog roboczy = katalog tymczasowy z plikiem `plan.jpg`, polecenie przez stdin („Przeczytaj plik plan.jpg …”).
- Read czyta obraz bez dodatkowych uprawnień; `structured_output` zawiera obiekt zgodny ze schematem. Czas ok. 13 s, `num_turns` 3, koszt wg cennika ok. 0,046 USD (w subskrypcji — zużycie limitu).
- Obrazki rzutów Otodom (`floorPlans`, CDN `ireland.apollo.olxcdn.com/…/image`) pobierają się zwykłym GET bez ciasteczek (`image/jpeg`, ok. 50–200 kB).

## Dane
- Aktywne, nieocenione, 45–80 m²: 289; z rzutem w migawce: 136 (47 %).

## Wyniki (6 ofert)
| # | m² | pokoje | wynik | ocena ręczna |
|---|---|---|---|---|
| 436 | 49,3 | 2 | tak — przedpokój na środku dolnej ściany, łazienka i WC naprzeciw | zgodna (rzut obejrzany) |
| 446 | 54,0 | 3 | nie — łazienka i WC w rogu obok wejścia | zgodna (rzut obejrzany) |
| 441 | 59,6 | 3 | nie — łazienka w rogu przy wejściu | — |
| 455 | 64,8 | 3 | tak — łazienka i WC na osi przedpokoju, na przeciwnym końcu | — |
| 451 | 59,7 | 3 | niepewne — wizualizacja 3D, nie rzut | słusznie |
| 465 | 59,74 | 4 | niepewne — wizualizacja 3D, nie rzut | słusznie |

Wniosek: ocena trafna na sprawdzonych przykładach; wizualizacje 3D rozpoznawane (`is_floorplan = false` → „niepewne”).
