---
type: index
title: RealEstate — spis dokumentacji
updated: 2026-12-17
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
| E1.3 | Skan najmu Otodom, geokodowanie Nominatim, reguły aktywności | **done** — [plan](plans/E1.3.md) |
| E1.4 | Analiza ogłoszeń przez LLM (`claude -p`, interfejs dostawców) | **done** — [plan](plans/E1.4.md) |
| E1.5 | Dopasowanie najmu, ROI, scenariusz kredytowy, rabat vs mediana ofert, okazje | **done** — [plan](plans/E1.5.md) |
| E1.6 | WWW: lista, filtry, sortowanie, zapisane kryteria, statusy | **done** — [plan](plans/E1.6.md) |
| E1.7 | WWW: szczegóły, edycja, wykluczenia, przeliczanie, uruchamianie zadań | **done** — [plan](plans/E1.7.md) |
| E1.7.1 | Zatrzymanie i wycofanie trwających zadań (JOB-03, WEB-08) | **done** — [plan](plans/E1.7.1.md) |
| E1.7.2 | Statystyki bazy, ciemny motyw (WEB-09, WEB-10) | **done** — [plan](plans/E1.7.2.md) |
| E1.7.3 | Analiza LLM tylko dla wybranych ofert: kolejka, okno czasowe (LLM-06, WEB-11) | **done** — [plan](plans/E1.7.3.md) |
| E1.8 | Mapa OSM, oferty najmu z mapy, wzory, próba rabatu, ogrzewanie, stan deweloperski (WEB-12, WEB-13, CALC-09, DATA-09) | **done** — [plan](plans/E1.8.md) |
| E1.8.1 | Filtr rynku (pierwotny / wtórny) na liście (WEB-02) | **done** |
| E1.9 | Mapy okolicy (Overpass) i próby rabatu, udział, licytacja, edycja z wartościami bieżącymi (WEB-14, WEB-15, DATA-10, DATA-11) | **done** — [plan](plans/E1.9.md) |
| E1.10 | Automatyczne scalanie pewnych duplikatów, oferent/agent z LLM (DATA-12, LLM-07) | **done** — [plan](plans/E1.10.md) |
| E1.11 | Lokalizacja poprawiana na mapie (GEO-03, WEB-16) | **done** — [plan](plans/E1.11.md) |
| E1.12 | Potencjał podziału z rzutu mieszkania (LLM-08, CALC-11) | **done** — [plan](plans/E1.12.md) |
| E1.13 | Przychód z najmu po podziale, próba i ROI podziału (RENT-06, CALC-12, WEB-17) | **done** — [plan](plans/E1.13.md) |
| E1.14 | Koszt remontu i umeblowania wpisywany dla oferty (CALC-10, WEB-18) | **done** — [plan](plans/E1.14.md) |
| E1.15 | Dostęp z sieci lokalnej do testów (WEB-19) | **done** — [plan](plans/E1.15.md) |
| E1.16 | Statystyki skanów per portal: czas, N/F/D/S/W/P, lista zmian cen, wnioski o oknie i sensie skanowania portalu (SCAN-11, WEB-20, WEB-21) | **done** — [plan](plans/E1.16.md) |
| E2 | Rejestr Cen Nieruchomości: synchronizacja WFS/GeoPackage, porównanie transakcyjne, dwa wskaźniki okazji, sekcja i mapa próby (RCN-01…05, CALC-07) | **done** — [plan](plans/E2.md) |
| E3.1 | OLX (sprzedaż i najem), telefony, kandydaci do scalenia (SCAN-06, SCAN-10, DATA-07, WEB-06) | **done** — [plan](plans/E3.1.md) |
| E3.2 | Portal Adresowo.pl — sprzedaż i najem, filtr lokalny, data z ID, scalanie przy metrażu zaokrąglonym (SCAN-12) | **done** — [plan](plans/E3.2.md), [zasady E3](plans/E3.md) |
| E3.3 | Portal Oferty.net — filtry w adresie, wczesny koniec stron, klucz źródła oferty, `exclude_owner` (SCAN-13, SCAN-02, DATA-14) | **done** — [plan](plans/E3.3.md), [decyzja 0014](decisions/0014-klucz-zrodla-oferty.md) |
| — | Kredyt po podziale, parametry kredytu per oferta i domyślne z WWW, prowizja banku (CALC-04, CALC-13, WEB-22) | **done** (2026-12-17, poprawka poza etapami) |
| — | Czynsz w przychodzie z najmu: mediana z czynszem − czynsz nieruchomości, szacunek z metrażu (CALC-02, CALC-12, RENT-04, decyzja 0015) | **done** (2026-12-17, poprawka poza etapami) |
| E3.4 | Refaktoryzacja wtyczek po dwóch portalach HTML (wspólne parsowanie, mapa osiedli, kontrakt testów) | planned |
| E3.5 | Portal Gratka.pl (źródło części Oferty.net) | planned |
| E3.6 | Portal Morizon | planned |
| E3.7 | Portal Nieruchomosci-online.pl | planned |
| E3.8 | Portal Domiporta.pl | planned |
| E3.9 | Portal RynekPierwotny.pl | planned |
| E4 | Raport e-mail, prywatność danych (REP-01…03, GEN-03) | planned |
| E5 | Wdrożenie Docker na serwer Linux, Claude z tokenem; opcja: dostawca `anthropic_api` z trybem batch (Message Batches, −50 %) dla analizy nocnej | planned |
| E6 | Rozbudowa logiki kredytowej, kompletne API pod Androida | planned |

## Do zmiany (przypomnienia)

- (brak)

## Wiedza

- [architecture.md](knowledge/architecture.md) — architektura i przepływ danych
- [tech-stack.md](knowledge/tech-stack.md) — wybrane technologie z uzasadnieniem
- [otodom.md](knowledge/otodom.md), [olx.md](knowledge/olx.md) — portale (zweryfikowane ścieżki JSON i parametry URL, sprzedaż i najem; „pokaż numer” — reCAPTCHA / CloudFront)
- [adresowo.md](knowledge/adresowo.md) — Adresowo.pl (HTML, listy dzielnic, limit 21 stron, dokładny metraż na stronie ogłoszenia, data z ID), [oferty-net.md](knowledge/oferty-net.md), [portal-coverage.md](knowledge/portal-coverage.md) — pokrycie kolejnych portali
- [nominatim.md](knowledge/nominatim.md) — geokodowanie OSM: zapytania, pułapki
- [rcn.md](knowledge/rcn.md) — Rejestr Cen Nieruchomości (WFS: filtr FES 2.0, pola, ID rekordu, TERYT powiatów)
- [costs-and-taxes.md](knowledge/costs-and-taxes.md) — koszty zakupu i podatki
- [claude-headless.md](knowledge/claude-headless.md) — Claude Code bez okna na serwerze
- [dev-workflow.md](knowledge/dev-workflow.md) — sposób pracy
- [dev-environment.md](knowledge/dev-environment.md) — środowisko deweloperskie, pułapki Windows
