---
type: decision
id: "0013"
title: Scalanie przy metrażu zaokrąglonym i współrzędnych przybliżonych
date: 2026-12-17
status: accepted
---

# 0013 — Scalanie przy metrażu zaokrąglonym i współrzędnych przybliżonych

**Kontekst.** Adresowo podaje w wynikach metraż w pełnych m² (51 m² zamiast 51,3 m²), a współrzędne ze strony ogłoszenia są przybliżone (w samokontroli 0–440 m od budynku). Reguła automatycznego scalania ([0012](0012-automatyczne-scalanie-duplikatow.md)) wymaga metrażu ±0,01 m² i równej ceny/m², a wyszukiwanie kandydatów (DATA-07) — odległości ≤ 150 m. Duplikaty z Otodom/OLX nie byłyby więc ani scalane, ani wskazywane. Rozpoznanie 2026-12-17 pokazało, że strona ogłoszenia Adresowo ma **dokładny** metraż w nagłówku — zaokrąglenie dotyczy tylko ofert, których szczegółów jeszcze nie pobrano.

**Decyzja** (plan E3.2, zatwierdzony przez użytkownika 2026-12-17).
- Wtyczka deklaruje `area_precision_m2` (Adresowo: 1,0). Nieruchomość, której metraż pochodzi z wyników takiego portalu (żadne ogłoszenie nie ma pobranych szczegółów i nie ma nadpisania metrażu), ma tolerancję metrażu powiększoną o pół kroku (±0,5 m²) — w scalaniu automatycznym (DATA-12) i w kandydatach (DATA-07).
- Przy metrażu zaokrąglonym cena/m² nie jest porównywana (zależy od zaokrąglenia); pozostałe warunki 0012 bez zmian: cena co do złotówki, dzielnica, pokoje i piętro (gdy znane), **wspólny oferent/agent**.
- Rynek pierwotny przy metrażu zaokrąglonym → tylko kandydat (deweloper ma wiele lokali o tej samej cenie i podobnym metrażu).
- Wtyczka deklaruje `geo_error_m` (Adresowo: 500 m). Nieruchomość, której wszystkie ogłoszenia są z takich portali, ma dopuszczalną odległość kandydata powiększoną o ten błąd.
- Po pobraniu szczegółów metraż jest dokładny i obowiązuje zwykła reguła 0012.

**Odrzucone.** Scalanie bez wspólnego oferenta przy tej samej ulicy z numerem budynku (wariant z planu): Adresowo podaje numer rzadko, a ryzyko pomylenia dwóch lokali w jednym budynku jest większe niż zysk; para bez wspólnego oferenta trafia do kandydatów tylko przy wspólnym telefonie (DATA-07).

**Konsekwencje.** Okno tolerancji dotyczy krótkiego czasu (do pobrania szczegółów — zwykle w tym samym przebiegu, limit `scan.max_details_per_run`). Rozdzielenie odwraca scalenie jak w 0012.
