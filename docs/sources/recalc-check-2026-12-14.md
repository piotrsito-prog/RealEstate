---
type: source
title: Przeliczenie opłacalności — sprawdzenie ręczne (2026-12-14)
date: 2026-12-14
method: `realestate recalc --all` i `recalc --property 3` na bazie testowej z E1.3/E1.4 (katalog tymczasowy), konfiguracja domyślna
---

# Przeliczenie — sprawdzenie ręczne (2026-12-14)

Baza testowa: 37 ogłoszeń sprzedaży (Mokotów, 3 przeanalizowane przez LLM), 37 ofert najmu (cała Warszawa, 18 zlokalizowanych). `recalc --all`: 3 analizy, **0 dopasowań najmu** (najbliższa zlokalizowana oferta ok. 2,6 km) — ROI puste, flaga `no_rent_data`. Mediana ceny/m² Mokotów (wtórny): próba 37.

Do pełnego sprawdzenia nieruchomości #3 (ID4Ep9m) ustawiono nadpisanie `monthly_rent_estimate = 3600` (jak edycja ręczna, DATA-02).

Wejście: cena 780 000 zł, 47,32 m², wtórny, `partial` (LLM), umeblowanie nieznane → nieumeblowane (założenie), pośrednik bez prowizji, najem 3 600 zł/mies.

| Pozycja | Wzór | Ręcznie | Aplikacja |
|---|---|---|---|
| remont | 47,32 × 1 200 | 56 784,00 | 56 784,00 |
| pośrednik | 780 000 × 1,845 % | 14 391,00 | 14 391,00 |
| PCC | 2 % | 15 600,00 | 15 600,00 |
| notariusz | 1,5 % | 11 700,00 | 11 700,00 |
| umeblowanie | 30 000 + 300 × 47,32 | 44 196,00 | 44 196,00 |
| inwestycja | suma | 922 671,00 | 922 671,00 |
| przychód brutto | 3 600 × 12 × 51/52 | 42 369,23 | 42 369,23 |
| przychód netto | × (1 − 8,5 %) | 38 767,85 | 38 767,85 |
| ROI | netto / inwestycja | 4,20 % | 4,2017 % |
| kredyt | 80 % ceny | 624 000,00 | 624 000,00 |
| rata | 7 %, 25 lat (= 1,3 × 3 392,54) | 4 410,30 | 4 410,30 |
| cash flow roczny | netto − 12 × rata | −14 155,78 | −14 155,78 |
| środki własne | inwestycja − kredyt | 298 671,00 | — (w `inputs`) |
| cash-on-cash | | −4,74 % | −4,7396 % |

Rabat vs oferty: #1 −10,9 % (drożej niż mediana), #2 +6,6 %, #3 +3,9 % — poniżej progu 10 %, bez okazji.

Wykryty przy weryfikacji błąd: znak „−” (U+2212) w komunikacie CLI wywracał wypisywanie w konsoli Windows (cp1250) — zastąpiony „-” (także „→” w komunikatach).
