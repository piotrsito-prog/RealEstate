---
type: spec
title: Analiza opłacalności, kredyt, okazje
area: CALC
updated: 2026-12-14
---

# Analiza opłacalności

Wszystkie obliczenia używają **wartości efektywnych** (nadpisanie ręczne > LLM/skan) i parametrów z konfiguracji. Zapis wejść w `analysis.inputs` pozwala odtworzyć wynik. Wiedza o kosztach i podatkach: [costs-and-taxes.md](../knowledge/costs-and-taxes.md).

### CALC-01 — Całkowita wartość inwestycji

```
remont      = metraż × stawka[renovation]           # full / partial / ready / developer
pośrednik   = cena × prowizja                       # prowizja z LLM; gdy pośrednik bez kwoty → 1,845 %; bezpośrednio → 0
pcc         = cena × 2 %       tylko rynek wtórny    # pierwotny: 0 (VAT w cenie)
notariusz   = cena × 1,5 %
umeblowanie = 30 000 + 300 × metraż   tylko gdy furnished == false
inwestycja  = cena + remont + pośrednik + pcc + notariusz + umeblowanie
```

Nieznany stan remontu (`null`) → stawka `partial` i flaga „założenie”. Nieznane umeblowanie → traktowane jako nieumeblowane i flaga „założenie”.
- Akceptacja: przykład liczbowy poniżej jako test.
- Etap: E1.5 · Status: done (2026-12-14; założenia: nieznany rynek → wtórny, nieznany pośrednik → prowizja domyślna; prowizja z LLM bez doliczania VAT)

### CALC-02 — Roczny przychód z najmu

```
przychód_brutto = najem_mies × 12 × (52 − pustostan_tyg) / 52     # pustostan domyślnie 1 tydzień
podatek         = przychód_brutto × 8,5 %                          # ryczałt, konfigurowalny
przychód_netto  = przychód_brutto − podatek
```

Założenie: czynsz administracyjny i media płaci najemca ponad najem (nie obniżają przychodu).
- Etap: E1.5 · Status: done (2026-12-14)

### CALC-03 — ROI

```
roi = przychód_netto / inwestycja
```
- Etap: E1.5 · Status: done (2026-12-14; bez najmu — ROI puste, flaga „założenie” `no_rent_data`)

### CALC-04 — Scenariusz kredytowy (podstawowy)

```
kredyt          = cena × (1 − wkład_własny_pct)
rata            = kredyt × r / (1 − (1 + r)^−n)     # r = oprocentowanie/12, n = lata × 12; raty równe
cash_flow_rok   = przychód_netto − 12 × rata
środki_własne   = inwestycja − kredyt
cash_on_cash    = cash_flow_rok / środki_własne
```

Logika kredytowa będzie rozbudowana w E5 (np. kilka scenariuszy, nadpłaty, koszty kredytu, odsetki w czasie).
- Etap: E1.5 (podstawa), E5 (rozbudowa) · Status: in-progress (podstawa: E1.5; rozbudowa: E5)

### CALC-05 — Przykład liczbowy (test referencyjny)

Wejście: cena 600 000 zł, 50 m², rynek wtórny, remont częściowy, nieumeblowane, pośrednik bez podanej prowizji, mediana najmu 3 500 zł/mies., domyślna konfiguracja.

| Pozycja | Wartość |
|---|---|
| remont 50 × 1 200 | 60 000,00 |
| pośrednik 600 000 × 1,845 % | 11 070,00 |
| PCC 2 % | 12 000,00 |
| notariusz 1,5 % | 9 000,00 |
| umeblowanie 30 000 + 50 × 300 | 45 000,00 |
| **inwestycja** | **737 070,00** |
| przychód brutto 3 500 × 12 × 51/52 | 41 192,31 |
| podatek 8,5 % | 3 501,35 |
| **przychód netto** | **37 690,96** |
| **ROI** | **5,11 %** |
| kredyt 80 % ceny | 480 000,00 |
| rata (7 %, 25 lat) | 3 392,54 |
| cash flow roczny | −3 019,52 |
| środki własne | 257 070,00 |
| **cash-on-cash** | **−1,17 %** |

- Akceptacja: test jednostkowy odtwarza te wartości z dokładnością do 0,01 zł / 0,01 p.p.
- Etap: E1.5 · Status: done (2026-12-14; test `tests/test_calc.py::test_reference_example`)

### CALC-06 — Rabat względem mediany ofert
Dla każdej nieruchomości: mediana ceny/m² aktywnych ofert sprzedaży w tej samej dzielnicy (z tym samym typem rynku) z bazy; `discount_vs_offers = 1 − cena_m2 / mediana`. Mediana liczona, gdy w grupie jest co najmniej `opportunity.min_offer_samples` (5) ofert.
- Etap: E1.5 · Status: done (2026-12-14; jedna wartość na nieruchomość, nieznany rynek → wtórny, min. próba `opportunity.min_offer_samples` (5); próba = ogłoszenia z bazy, filtrowane profilami — mediana bywa zaniżona)

### CALC-07 — Flaga „okazja”
`is_opportunity = rabat ≥ opportunity.discount_threshold_pct (10 %)`, gdzie rabat to `discount_vs_rcn`, jeśli próbka RCN ≥ `rcn.min_samples`, w przeciwnym razie `discount_vs_offers` (RCN-04). UI pokazuje, z którego źródła pochodzi flaga.
- Akceptacja: testy obu gałęzi.
- Etap: E1.5 (oferty), E2 (RCN) · Status: in-progress (gałąź ofert i logika RCN: E1.5; dane RCN: E2)

### CALC-08 — Przeliczanie
Analiza jest przeliczana (jedna bieżąca analiza na nieruchomość — przeliczenie zastępuje poprzednią): po analizie LLM, po zmianie ceny, po zmianie dopasowań najmu, po edycji danych, po synchronizacji RCN, na żądanie (pojedyncza nieruchomość lub wszystkie) z UI/CLI. Zmiana konfiguracji kosztów wymaga przeliczenia wszystkich (`recalc --all`).
- Etap: E1.5 · Status: in-progress (po analizie LLM, po zmianie ceny w skanie, po zmianie ofert najmu — wszystkie, na żądanie `recalc`: E1.5; po edycji: E1.7; po RCN: E2)
