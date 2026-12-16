---
type: spec
title: Rejestr Cen Nieruchomości
area: RCN
updated: 2026-12-16
---

# Rejestr Cen Nieruchomości (RCN)

Źródło i szczegóły techniczne: [knowledge/rcn.md](../knowledge/rcn.md).

### RCN-01 — Synchronizacja
Komenda `rcn-sync` (także z WWW i harmonogramu, domyślnie raz w miesiącu) pobiera transakcje lokali mieszkalnych (`ms:lokale`, `LOK_FUNKCJA = mieszkalna`) z aktem z ostatnich `rcn.sync_months` miesięcy dla powiatów z `rcn.teryt` (domyślnie Warszawa `1465` i powiaty ościenne: 1405 grodziski, 1408 legionowski, 1412 miński, 1414 nowodworski, 1417 otwocki, 1418 piaseczyński, 1421 pruszkowski, 1432 warszawski zachodni, 1434 wołomiński) z usługi WFS ze stronicowaniem (filtr FES 2.0). Zapasowo: import paczki **GeoPackage** z geoportalu (`rcn-sync --file`; GeoParquet nie jest obsługiwany — te same dane, bez zależności pyarrow). Lokalizacja transakcji = budynek: punkt z RCN przeliczany z EPSG:2180 na WGS84; rekord bez punktu — geokodowanie `LOK_ADRES` (ulica + numer) przez Nominatim z pamięcią podręczną, najwyżej `rcn.max_geocode_per_run` zapytań w przebiegu.
- Akceptacja: test na nagranych odpowiedziach WFS (2 strony); import pliku daje te same rekordy.
- Etap: E2 · Status: done (2026-12-16; filtr FES 2.0 — CQL_FILTER serwer ignoruje; okno aktów `rcn.sync_months`; strony `SORTBY=gid` + `STARTINDEX`; GeoPackage niezweryfikowany na prawdziwej paczce)

### RCN-02 — Data pobrania i nowe transakcje
Każdy rekord ma `first_fetched_at` (kiedy pierwszy raz go zobaczyliśmy) i `fetched_at` (ostatnia synchronizacja). Transakcja jest „nowa”, gdy `first_fetched_at` = ostatnia synchronizacja. Rekordy istniejące są aktualizowane, a nie duplikowane.
- Akceptacja: druga synchronizacja z jednym dodatkowym rekordem oznacza jako nowy tylko ten rekord.
- Etap: E2 · Status: done (2026-12-16; ostatnia synchronizacja = najnowsze `fetched_at`)

### RCN-03 — Porównanie transakcyjne
Dla nieruchomości ze współrzędnymi: mediana ceny transakcyjnej za m² (`LOK_CENA_BRUTTO / LOK_POW_UZYT`, a gdy brak ceny lokalu i transakcja dotyczy jednego lokalu — cena nieruchomości lub transakcji) dla transakcji z ostatnich `rcn.months` (24) miesięcy, rodzaju z `rcn.transaction_types` (wolny rynek), tego samego typu rynku (jeśli znany), metraż ±`rcn.area_tolerance_pct` (30 %), w promieniu kolejno z `rcn.radius_steps_m` (500 → 1000 → 2000 m) — pierwszy, przy którym próba ≥ `rcn.min_samples` (5). Zapisywane: mediana, promień, wielkość próbki, `discount_vs_rcn = 1 − cena_m2 / mediana` (gdy próba ≥ `rcn.min_samples`). Pomijane transakcje z udziałem < 1 oraz z ceną/m² odstającą (poza `rcn.outlier_pct`–(100 − `rcn.outlier_pct`). percentylem, domyślnie 1.–99., liczonym w całej próbie powiatu i rynku). Próba uwzględnia zmiany ręczne (RCN-04).
- Akceptacja: test z syntetycznymi transakcjami dla każdego stopnia rozszerzania promienia.
- Etap: E2 · Status: done (2026-12-16; do próby automatycznej tylko lokalizacja budynku; percentyle w grupie ≥ 20 transakcji; mediana zapisywana także przy małej próbie, rabat — od `rcn.min_samples`)

### RCN-04 — Prezentacja
Ekran nieruchomości ma sekcję transakcji RCN (analogiczną do ofert najmu): mediana transakcyjna, rabat, użyty promień i próbka, lista transakcji próby (data aktu, adres, metraż, cena, cena/m², rynek, odległość, stan: automatyczna / ręczna / wykluczona) z wyróżnieniem nowych (RCN-02). Użytkownik może **wykluczyć** transakcję z próby i przywrócić ją oraz **dodać** transakcję spoza próby automatycznej (po ID transakcji albo z mapy, RCN-05); zmiany ręczne w `property_rcn` przetrwają przeliczenia, każda zmiana przelicza nieruchomość. Informacja, że RCN ma opóźnienie kilku miesięcy. API: `GET|POST /api/v1/properties/{id}/rcn`, `PATCH|DELETE .../rcn/{rcn_id}`.
- Akceptacja: wykluczenie transakcji zmienia medianę i rabat; transakcja dodana ręcznie liczy się do mediany.
- Etap: E2 · Status: done (2026-12-16; dodanie po ID transakcji — ID widoczne w tabeli i na mapie)

### RCN-05 — Próba RCN z mapy
Przy sekcji RCN przycisk „Edytuj próbę z mapy”: mapa (Leaflet, jak WEB-12) wyśrodkowana na mieszkaniu, okręgi z `rcn.radius_steps_m`, transakcje z ceną/m² i lokalizacją z okna `rcn.months` w promieniu największego kroku, zgrupowane w budynki; kolor wg stanu (w próbie / wykluczona / pasuje do kryteriów poza próbą / nie pasuje), cena/m² w dymku; dodawanie do próby i usuwanie z dymka, tabeli i zaznaczonych hurtem, po zmianie odświeżone mediana i rabat. API: `GET /api/v1/properties/{id}/rcn-map` + `rcn`.
- Akceptacja: dodanie transakcji z mapy zmienia próbę i rabat; usunięcie transakcji automatycznej ją wyklucza.
- Etap: E2 · Status: done (2026-12-16; tabela mapy do 300 wierszy)
