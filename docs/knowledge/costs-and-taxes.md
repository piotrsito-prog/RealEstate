---
type: concept
title: Koszty zakupu i podatki od najmu
updated: 2026-12-14
---

# Koszty zakupu i podatki

Wartości liczbowe są w konfiguracji ([config.md](../spec/config.md)); tu — znaczenie i założenia.

- **PCC 2 %** — podatek od czynności cywilnoprawnych przy zakupie na **rynku wtórnym**. Na rynku pierwotnym cena zawiera VAT, PCC nie występuje. (Istnieje zwolnienie z PCC dla pierwszego mieszkania — nie dotyczy zakupu inwestycyjnego, nie modelujemy.)
- **Notariusz i opłaty sądowe** — taksa notarialna + VAT, wpis do księgi wieczystej, wypisy; przybliżone jako 1,5 % ceny.
- **Pośrednik** — prowizja kupującego; domyślnie 1,5 % + 23 % VAT = 1,845 %, gdy ogłoszenie jest przez pośrednika, a prowizja nie jest podana. Oferta bezpośrednia = 0.
- **Remont** — stawka za m² wg stanu: pełny / częściowy / do zamieszkania / stan deweloperski (wykończenie). Wartości orientacyjne dla Warszawy, koniec 2026.
- **Umeblowanie** — tylko gdy mieszkanie nieumeblowane (ustala LLM).
- **Ryczałt od przychodów ewidencjonowanych z najmu** — 8,5 % do 100 000 zł przychodu rocznie, 12,5 % od nadwyżki. Model używa jednej stawki konfigurowalnej (dla jednego mieszkania próg nie jest osiągany). Ryczałt nie pozwala odliczać kosztów ani odsetek kredytu.
- **Czynsz administracyjny i media** — w Warszawie zwykle płaci najemca ponad cenę najmu; nie obniżają przychodu. Uproszczenie: w czasie pustostanu czynsz płaci właściciel — pomijamy.
- **Pustostan** — domyślnie 1 tydzień w roku.

## Założenia przy brakach danych (E1.5, `services/calc.py`)

| Brak | Założenie | Flaga |
|---|---|---|
| stan remontu | częściowy (`partial`) | `renovation_unknown_partial` |
| umeblowanie | nieumeblowane (koszt umeblowania liczony) | `furnished_unknown_unfurnished` |
| rynek | wtórny (PCC liczone — wariant ostrożny) | `market_unknown_secondary` |
| pośrednik (LLM i portal nie wiedzą) | pośrednik z prowizją domyślną 1,845 % | `broker_unknown_default_fee` |
| lokalizacja | brak dopasowań najmu | `no_location` |
| najem (brak dopasowań i nadpisania) | brak przychodu i ROI | `no_rent_data` |

Prowizja podana w ogłoszeniu (LLM) jest traktowana jako kwota końcowa (bez doliczania VAT).

**Rabat vs oferty** (CALC-06) liczony z ogłoszeń w bazie — są to oferty przefiltrowane profilami skanu (np. maks. cena/m²), więc mediana bywa zaniżona, a rabaty mniejsze niż rynkowe. Decyzja użytkownika 2026-12-14: akceptujemy, docelowe źródło porównania — RCN (E2).

## Adaptacja mieszkania do podziału (E1.13, 2026-12-17)
- Koszt podziału na dwa lokale (ścianka, drugie wejście/korytarz, druga łazienka i aneks na tym samym pionie, instalacje) przyjęty ryczałtowo: `split.adaptation_cost` = 40 000 zł + 0 zł/m² — wartość robocza z planu E1.13, bez źródła rynkowego; do potwierdzenia/zmiany przez użytkownika, edytowalna dla oferty.
- Podział może wymagać zgody wspólnoty/spółdzielni i zmian w księdze wieczystej (wyodrębnienie lokali) — koszty formalne nie są liczone.
