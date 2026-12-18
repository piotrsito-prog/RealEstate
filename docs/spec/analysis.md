---
type: spec
title: Analiza opłacalności, kredyt, okazje
area: CALC
updated: 2026-12-16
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

Kwota remontu lub umeblowania wpisana ręcznie (CALC-10) zastępuje odpowiedni wiersz wyliczenia.

Udział (DATA-10, ułamek `u`, całość = 1): cena dotyczy udziału; remont i umeblowanie × `u`; pośrednik, PCC i notariusz od ceny udziału; założenie `share_partial`.

Stan wykończenia — kolejność: nadpisanie ręczne > LLM > stan z portalu (SCAN-05). Nieznany stan (`null`) → na rynku pierwotnym stawka `developer` (założenie `renovation_unknown_developer`), na wtórnym `partial` (założenie `renovation_unknown_partial`). LLM zwracający `full`/`partial` dla rynku pierwotnego jest zamieniany na `developer` (w nowym budynku to błąd interpretacji; `ready` — „pod klucz” — zostaje). Nieznane umeblowanie → traktowane jako nieumeblowane i flaga „założenie”.
- Akceptacja: przykład liczbowy poniżej jako test; rynek pierwotny bez stanu → stawka deweloperska.
- Etap: E1.5, E1.8 (rynek pierwotny) · Status: done (2026-12-15; założenia: nieznany rynek → wtórny, nieznany pośrednik → prowizja domyślna; prowizja z LLM bez doliczania VAT; E1.8: rynek pierwotny → stan deweloperski)

### CALC-02 — Roczny przychód z najmu

```
najem_mies      = mediana(najem + czynsz ofert najmu) − czynsz nieruchomości   # RENT-04; od 2026-12-17
przychód_brutto = najem_mies × udział × 12 × (52 − pustostan_tyg) / 52   # pustostan domyślnie 1 tydzień; udział — DATA-10
podatek         = przychód_brutto × 8,5 %                          # ryczałt, konfigurowalny
przychód_netto  = przychód_brutto − podatek
```

Założenie (od 2026-12-17, [decyzja 0015](../decisions/0015-najem-z-czynszem.md)): najemca płaci właścicielowi najem + czynsz z ogłoszenia, a właściciel opłaca czynsz administracyjny analizowanej nieruchomości. Do porównania służy więc mediana najmu **z czynszem**, a od niej odejmowany jest czynsz analizowanej nieruchomości. Czynsz nieruchomości: nadpisanie ręczne (`monthly_admin_fee`), w przeciwnym razie wartość z ogłoszenia/LLM. Gdy brak, ≤ 0 albo powyżej `income.admin_fee_max_per_m2` (60 zł/m²), czynsz jest szacowany: metraż × stawka zł/m² (mediana czynsz/metraż ofert najmu próby ze znanym czynszem, co najmniej 3; inaczej `income.admin_fee_per_m2_default`, 18 zł/m²). Szacunek ustawia założenie `admin_fee_estimated` („brak czynszu w ofercie — szacowany”), a na stronie oferty jest pole do wpisania czynszu. Nadpisanie `monthly_rent_estimate` oznacza najem z czynszem (też pomniejszany o czynsz). Media (prąd, gaz) nadal płaci najemca ponad czynsz.
- Wejścia w `analysis.inputs`: `rent_sample` (najem z czynszem), `rent_sample_estimated`, `rent_median`, `admin_fee`, `admin_fee_estimated`, `admin_fee_rate_m2`; `analysis.monthly_rent` = najem_mies (po odjęciu czynszu).
- Etap: E1.5, poprawka 2026-12-17 (czynsz) · Status: done (2026-12-14; czynsz 2026-12-17)

### CALC-03 — ROI

```
roi = przychód_netto / inwestycja
```
- Etap: E1.5 · Status: done (2026-12-14; bez najmu — ROI puste, flaga „założenie” `no_rent_data`)

### CALC-04 — Scenariusz kredytowy (podstawowy)

```
kredyt          = cena × (1 − wkład_własny_pct)
rata            = kredyt × r / (1 − (1 + r)^−n)     # r = oprocentowanie/12, n = lata × 12; raty równe
prowizja        = kredyt × prowizja_pct               # prowizja banku, domyślnie 0 %
cash_flow_rok   = przychód_netto − 12 × rata
środki_własne   = inwestycja − kredyt + prowizja
cash_on_cash    = cash_flow_rok / środki_własne
```

Parametry kredytu (wkład własny, oprocentowanie, okres, prowizja banku) — domyślne `loan.*` z konfiguracji, zmieniane z WWW dla wszystkich ofert, albo nadpisane dla jednej nieruchomości (`loan_down_payment_pct`, `loan_interest_pct`, `loan_years`, `loan_commission_pct` w `property_override`; WEB-22; zgłoszenie użytkownika 2026-12-17). Prowizja banku jest płacona z góry ze środków własnych (nie kredytowana): zwiększa środki własne, nie wchodzi do inwestycji ani ROI (ROI = zakup za gotówkę). Kolumny `analysis.loan_commission`, `analysis.own_funds`; użyte parametry w `analysis.inputs.calc.loan_*` (None = migawka `inputs.config.loan`).

Logika kredytowa będzie rozbudowana w E6 (np. kilka scenariuszy, nadpłaty, koszty kredytu, odsetki w czasie).
- Etap: E1.5 (podstawa), E6 (rozbudowa) · Status: in-progress (podstawa: E1.5; rozbudowa: E6)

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
Dla każdej nieruchomości: mediana ceny/m² aktywnych ofert sprzedaży w tej samej dzielnicy (z tym samym typem rynku) z bazy, **bez samej nieruchomości** i bez udziałów (DATA-10); cena/m² nieruchomości z udziałem = cena / (metraż × udział); z ręcznymi zmianami próby (CALC-09); `discount_vs_offers = 1 − cena_m2 / mediana`. Mediana liczona, gdy próba ma co najmniej `opportunity.min_offer_samples` (5) ofert.
- Etap: E1.5, E1.8 · Status: done (2026-12-15; jedna wartość na nieruchomość, nieznany rynek → wtórny; próba = ogłoszenia z bazy, filtrowane profilami — mediana bywa zaniżona; E1.8: bez samej siebie — wcześniej nieruchomość zaniżała własny rabat)

### CALC-09 — Próba ofert do rabatu
Na szczegółach nieruchomości lista ofert sprzedaży, z których policzono rabat (adres z linkiem do nieruchomości, rynek, metraż, cena, cena/m², link do ogłoszenia, stan: automatyczna / ręczna / usunięta), z medianą. Użytkownik może **usunąć** ofertę z próby (i przywrócić) oraz **dodać** ofertę spoza grupy — po ID nieruchomości albo linku do ogłoszenia (oferta spoza bazy jest pobierana z portalu i zapisywana jako nowa nieruchomość). Zmiany ręczne w `property_comparable` przetrwają przeliczenia; każda zmiana przelicza nieruchomość. W `analysis.inputs.offers_sample` — ID ofert próby. API: `GET|POST /api/v1/properties/{id}/comparables`, `PATCH|DELETE .../comparables/{other_id}`.
- Akceptacja: usunięcie oferty zmienia medianę i rabat; oferta z innej dzielnicy dodana ręcznie liczy się do mediany.
Także z mapy (WEB-15).
- Etap: E1.8, E1.9 (mapa) · Status: done (2026-12-15; dodanie oferty z tej samej grupy tylko przywraca ją do próby — bez wpisu ręcznego)

### CALC-07 — Flaga „okazja”
Dwa niezależne wskaźniki atrakcyjności (decyzja użytkownika 2026-12-16 — RCN to osobna kategoria, a nie zamiennik ofert):
- `is_opportunity_offers = discount_vs_offers ≥ opportunity.discount_threshold_pct (10 %)` (CALC-06),
- `is_opportunity_rcn = discount_vs_rcn ≥ opportunity.discount_threshold_pct`, gdy próba RCN ≥ `rcn.min_samples` (RCN-03).

`is_opportunity = is_opportunity_offers OR is_opportunity_rcn`; `opportunity_source` = `offers`, `rcn` albo `offers+rcn`. Nigdy dla udziału (DATA-10). Lista i szczegóły pokazują, z którego źródła pochodzi flaga (WEB-01).
- Akceptacja: testy — okazja tylko z ofert, tylko z RCN, z obu, z żadnego; udział nigdy.
- Etap: E1.5 (oferty), E2 (RCN, dwa wskaźniki) · Status: done (2026-12-16; `opportunity_source` = `offers`/`rcn`/`offers+rcn`)

### CALC-08 — Przeliczanie
Analiza jest przeliczana (jedna bieżąca analiza na nieruchomość — przeliczenie zastępuje poprzednią): po analizie LLM, po zmianie ceny, po zmianie dopasowań najmu, po edycji danych, po synchronizacji RCN (wszystkie), na żądanie (pojedyncza nieruchomość lub wszystkie) z UI/CLI. Zmiana konfiguracji kosztów wymaga przeliczenia wszystkich (`recalc --all`).
- Etap: E1.5 · Status: done (po analizie LLM, zmianie ceny, zmianie ofert najmu, na żądanie: E1.5; po edycji i zmianach najmu z WWW: E1.7; po RCN: E2)

### CALC-10 — Koszt remontu i umeblowania wpisany ręcznie
Koszt remontu i koszt umeblowania można nadpisać kwotą dla nieruchomości (DATA-02); nadpisanie zastępuje wyliczenie ze stawek, wzór (WEB-13) pokazuje „wpisano ręcznie”; usunięcie nadpisania przywraca wyliczenie.
- Kwota wpisana dotyczy całego zakupu i jest rzeczywiście ponoszona przez kupującego — przy udziale (DATA-10) **nie** jest mnożona przez udział. Przy kwocie ręcznej nie ma założeń `renovation_unknown_*` / `furnished_unknown_unfurnished` dla tej pozycji. Wpisane kwoty trafiają do `analysis.inputs.calc` (`renovation_cost_override`, `furnishing_cost_override`).
- Akceptacja: test — nadpisanie 10 000 zł → `renovation_cost` = 10 000, inwestycja zmienia się o różnicę; usunięcie → wyliczenie.
- Etap: E1.14 · Status: done (2026-12-16)

### CALC-11 — Flaga „potencjał podziału”
Wynik LLM-08 jako flaga nieruchomości (tak / nie / niepewne / nie sprawdzono) z uzasadnieniem; ręczna korekta (nadpisanie). Flaga i filtr na liście; bez wpływu na flagę „okazja”.
- Flaga „podział?” na liście przy wyniku „tak” (efektywnym — z korektą ręczną). Filtr „Podział (rzut)”: tak / niepewne / nie / nie sprawdzono (wielokrotny wybór); ocenione bez wyniku (brak rzutu) nie pasują do żadnej wartości. Korekta: nadpisanie `split_potential` w tabeli edycji i w sekcji „Potencjał podziału (rzut)” na szczegółach (miniatura rzutu z linkiem, położenie wejścia/łazienki/WC, pewność).
- Etap: E1.12 · Status: done (2026-12-16)

### CALC-12 — Opłacalność wariantu podziału
Dla mieszkań z RENT-06: przychód = 2 × mediana najmu z czynszem próby „podział” − czynsz całego mieszkania (CALC-02, od 2026-12-17); koszt adaptacji = `split.adaptation_cost.fixed` + `per_m2` × metraż (nadpisywany dla nieruchomości); osobny ROI podziału w analizie, kolumna i filtr na liście. Flaga „okazja” liczona jak dotąd.
- Wzór: przychód = (2 × mediana z czynszem − czynsz) × udział × 12 × (52 − pustostan)/52 − ryczałt (jak CALC-02); inwestycja podziału = inwestycja (CALC-01) + adaptacja; ROI podziału = netto / inwestycja podziału. Kolumny `analysis.rent_split` (mediana z czynszem), `split_sample_size`, `split_adaptation_cost`, `split_total_investment`, `split_annual_rent_net`, `roi_split`; wejścia w `analysis.inputs.split`. Domyślna adaptacja: 40 000 zł + 0 zł/m² (propozycja z planu — do potwierdzenia przez użytkownika). Nadpisanie `split_adaptation_cost` jak koszty CALC-10.
- Etap: E1.13 · Status: done (2026-12-17)

### CALC-13 — Kredyt po podziale
Dla mieszkań z wariantem CALC-12 scenariusz kredytowy także „po podziale”: kredyt, rata i prowizja jak dla całego mieszkania (ta sama cena i parametry CALC-04).

```
środki_własne_podział = inwestycja_podziału − kredyt + prowizja    # inwestycja_podziału = inwestycja + adaptacja
cash_flow_podział     = przychód_netto_podziału − 12 × rata
cash_on_cash_podział  = cash_flow_podział / środki_własne_podział
```
Kolumny `analysis.split_own_funds`, `split_annual_cash_flow`, `split_cash_on_cash_pct` (NULL bez wariantu podziału). Na stronie oferty sekcja „Kredyt” ma wtedy dwie kolumny: całe mieszkanie i po podziale.
- Akceptacja: testy — wzory powyżej na wejściu CALC-05 z prowizją; brak wartości dla mieszkania bez wariantu podziału.
- Etap: poprawka po E3.3 (2026-12-17) · Status: done (2026-12-17)
