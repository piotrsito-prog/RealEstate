---
type: spec
title: Rejestr Cen Nieruchomości
area: RCN
updated: 2026-12-14
---

# Rejestr Cen Nieruchomości (RCN)

Źródło i szczegóły techniczne: [knowledge/rcn.md](../knowledge/rcn.md).

### RCN-01 — Synchronizacja
Komenda `rcn-sync` (także z WWW i harmonogramu, domyślnie raz w miesiącu) pobiera **pełny** zestaw transakcji lokali mieszkalnych (`ms:lokale`, `LOK_FUNKCJA = mieszkalna`) dla powiatów z `rcn.teryt` (domyślnie `1465` — Warszawa) z usługi WFS ze stronicowaniem. Zapasowo: import paczki GeoPackage/GeoParquet z geoportalu (`rcn-sync --file`). Współrzędne przeliczane z EPSG:2180 na WGS84.
- Akceptacja: test na nagranych odpowiedziach WFS (2 strony); import pliku daje te same rekordy.
- Etap: E2 · Status: planned

### RCN-02 — Data pobrania i nowe transakcje
Każdy rekord ma `first_fetched_at` (kiedy pierwszy raz go zobaczyliśmy) i `fetched_at` (ostatnia synchronizacja). Transakcja jest „nowa”, gdy `first_fetched_at` = ostatnia synchronizacja. Rekordy istniejące są aktualizowane, a nie duplikowane.
- Akceptacja: druga synchronizacja z jednym dodatkowym rekordem oznacza jako nowy tylko ten rekord.
- Etap: E2 · Status: planned

### RCN-03 — Porównanie transakcyjne
Dla nieruchomości ze współrzędnymi: mediana ceny transakcyjnej za m² (`LOK_CENA_BRUTTO / LOK_POW_UZYT`, a gdy brak ceny lokalu — cena transakcji) dla transakcji z ostatnich `rcn.months` (24) miesięcy, tego samego typu rynku (jeśli znany), metraż ±`rcn.area_tolerance_pct` (30 %), w promieniu 500 m; gdy próbka < `rcn.min_samples` (5) → 1000 m; potem cała dzielnica. Zapisywane: mediana, promień, wielkość próbki, `discount_vs_rcn = 1 − cena_m2 / mediana`. Pomijane transakcje z udziałem < 1 oraz z ceną/m² odstającą (poza 1.–99. percentylem w dzielnicy).
- Akceptacja: test z syntetycznymi transakcjami dla każdego stopnia rozszerzania promienia.
- Etap: E2 · Status: planned

### RCN-04 — Prezentacja
Ekran nieruchomości pokazuje: medianę transakcyjną, rabat, użyty promień i próbkę, listę transakcji (data aktu, adres, metraż, cena, cena/m², odległość) z wyróżnieniem nowych (RCN-02). Informacja, że RCN ma opóźnienie kilku miesięcy.
- Etap: E2 · Status: planned
