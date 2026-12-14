---
type: spec
title: Oferty najmu i dopasowanie
area: RENT
updated: 2026-12-14
---

# Oferty najmu

Oferty najmu są zbierane **zbiorczo** (osobne profile skanowania z `transaction: rent`), a dopasowanie do nieruchomości odbywa się lokalnie po geolokalizacji ([decyzja 0003](../decisions/0003-zbiorczy-skan-najmu.md)).

### RENT-01 — Zbiorczy skan najmu
Profile `rent` skanują oferty najmu z obszaru (domyślnie cała Warszawa). Dla każdej oferty zapisywane: data publikacji, cena najmu, czynsz administracyjny, ogrzewanie/inne opłaty (jeśli podane), metraż, pokoje, lokalizacja (geokodowana, GEO-01), link. Nowa oferta → nowy `rental`; znana → aktualizacja `last_seen_at` i ceny.
- Akceptacja: test na zapisanych stronach wyników najmu Otodom.
- Etap: E1.3 · Status: planned

### RENT-02 — Aktywność ofert najmu
Oferta widziana w ostatnim skanie: aktywna. Niewidziana przez `rental.inactive_after_days` (7) dni: nieaktywna, ale zostaje w bazie. Do średniej liczą się oferty aktywne oraz nieaktywne, których `last_seen_at` mieści się w `rental.history_days` (90) dniach.
- Akceptacja: test z podstawionym czasem.
- Etap: E1.3 · Status: planned

### RENT-03 — Dopasowanie do nieruchomości
Dla nieruchomości z ustalonymi współrzędnymi system wiąże (`property_rental`, `auto = true`) oferty najmu spełniające: odległość ≤ `radius_m` (1000), metraż ±`area_tolerance_pct` (20 %), liczba pokoi ±`rooms_tolerance` (1), nieignorowane globalnie, liczące się do średniej (RENT-02). Dopasowania są odświeżane po każdym skanie najmu i po zmianie danych nieruchomości.
- Akceptacja: test z syntetycznymi współrzędnymi — oferta 900 m dalej jest dopasowana, 1100 m nie.
- Etap: E1.5 · Status: planned

### RENT-04 — Szacowany najem
Szacowany miesięczny najem nieruchomości = **mediana** cen najmu (bez czynszu administracyjnego) dopasowanych, niewykluczonych ofert. Gdy próbka < `min_samples` (3), analiza ma flagę „mało danych” (nadal jest liczona, jeśli próbka > 0). Wartość można nadpisać ręcznie (DATA-02).
- Akceptacja: test — mediana z [3000, 3400, 3500, 9000] = 3450; próbka 2 → `low_data = true`.
- Etap: E1.5 · Status: planned

### RENT-05 — Wykluczanie ofert najmu
Na ekranie edycji nieruchomości użytkownik może:
- wykluczyć ofertę najmu z porównania **dla tej nieruchomości** (`excluded = true`),
- oznaczyć ofertę jako **ignorowaną globalnie** (`rental.ignored = true`, np. pokój zamiast mieszkania),
- dodać ofertę najmu **ręcznie po linku** (pobranie i zapis jak w RENT-01, `manual = true`).
Wykluczenia i ręczne dodania przetrwają ponowne dopasowanie automatyczne. Każda zmiana uruchamia przeliczenie analizy.
- Akceptacja: wykluczona oferta nie wraca po ponownym dopasowaniu; zmienia się mediana i ROI.
- Etap: E1.7 · Status: planned
