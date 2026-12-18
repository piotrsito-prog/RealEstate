---
type: spec
title: Oferty najmu i dopasowanie
area: RENT
updated: 2026-12-15
---

# Oferty najmu

Oferty najmu są zbierane **zbiorczo** (osobne profile skanowania z `transaction: rent`), a dopasowanie do nieruchomości odbywa się lokalnie po geolokalizacji ([decyzja 0003](../decisions/0003-zbiorczy-skan-najmu.md)).

### RENT-01 — Zbiorczy skan najmu
Profile `rent` skanują oferty najmu z obszaru (domyślnie cała Warszawa). Dla każdej oferty zapisywane: data publikacji, cena najmu, czynsz administracyjny, ogrzewanie/inne opłaty (jeśli podane), metraż, pokoje, lokalizacja (geokodowana, GEO-01), link. Nowa oferta → nowy `rental`; znana → aktualizacja `last_seen_at` i ceny.

Dane pochodzą z listy wyników (strony ofert nie są otwierane — wyjątek: lokalizacja z mapy, niżej). Ogrzewanie nie występuje w wynikach Otodom (`heating_fee` puste). Lokalizacja oferty ([decyzja 0007](../decisions/0007-lokalizacja-ofert-najmu.md)):
1. ulica (+ numer) → Nominatim, wynik musi leżeć w dzielnicy z ogłoszenia (`building`/`street`);
2. brak ulicy lub ulica nieznaleziona → strona oferty, pinezka z mapy portalu; promień przybliżenia ≤ `geocode.portal_max_radius_m` (500 m) → `street`;
3. pinezka przybliżona lub brak → środek dzielnicy (`district`) — **nie jest dopasowywana** do nieruchomości (RENT-03).
Limity na przebieg: `geocode.max_requests_per_run`, `scan.max_rental_details_per_run`; reszta czeka na kolejny przebieg.
- Akceptacja: test na zapisanych stronach wyników najmu Otodom.
- Etap: E1.3 · Status: done (2026-12-14)

### RENT-02 — Aktywność ofert najmu
Oferta widziana w ostatnim skanie: aktywna. Niewidziana przez `rental.inactive_after_days` (7) dni: nieaktywna, ale zostaje w bazie. Do średniej liczą się oferty aktywne oraz nieaktywne, których `last_seen_at` mieści się w `rental.history_days` (90) dniach.
- Akceptacja: test z podstawionym czasem.
- Etap: E1.3 · Status: done (2026-12-14; dezaktywacja tylko dla portali poprawnie przeskanowanych w profilach `rent`; warunek średniej — `services.scan.rentals_for_average`)

### RENT-03 — Dopasowanie do nieruchomości
Dla nieruchomości z ustalonymi współrzędnymi system wiąże (`property_rental`, `auto = true`) oferty najmu spełniające: odległość ≤ `radius_m` (1000), metraż ±`area_tolerance_pct` (20 %), liczba pokoi ±`rooms_tolerance` (1), lokalizacja z precyzją `building` lub `street`, nieignorowane globalnie, liczące się do średniej (RENT-02). Dopasowania są odświeżane po każdym skanie najmu i po zmianie danych nieruchomości.
**Promień stopniowany** (2026-12-16, zgłoszenie użytkownika na przykładzie otodom 68740809 — 114 ofert w 1000 m, z czego 47 w 500 m): kroki `rental_match.radius_steps_m` (domyślnie 500 m), na końcu `radius_m`; brany jest najmniejszy krok, w którym jest co najmniej `rental_match.step_min_samples` (10) pasujących, niewykluczonych ofert — dalsze nie wchodzą do próby. Ręcznie dodane i wykluczone zostają. Użyty promień widać przy medianie najmu i na mapie ofert najmu.
- Akceptacja (kroki): test — 3 oferty w 500 m przy progu 3 → oferta z 900 m nie jest dopasowana; 1 oferta w 500 m → krok 1000 m; wykluczona nie liczy się do progu.
- Akceptacja: test z syntetycznymi współrzędnymi — oferta 900 m dalej jest dopasowana, 1100 m nie.
- Etap: E1.5 · Status: done (2026-12-14; nieznany metraż oferty — nie pasuje, nieznane pokoje — nie odrzucają; odświeżanie przy każdym `recalc`)

### RENT-04 — Szacowany najem
Szacowany miesięczny najem nieruchomości = **mediana najmu z czynszem** (najem + czynsz administracyjny) dopasowanych, niewykluczonych ofert, pomniejszona o czynsz analizowanej nieruchomości (CALC-02; do 2026-12-17: mediana samego najmu). Oferta najmu bez czynszu, z czynszem 0 zł albo nierealnym (> `income.admin_fee_max_per_m2` zł/m²) dostaje czynsz szacowany: metraż × stawka zł/m² z próby (CALC-02). W tabelach ofert najmu (strona oferty, próba podziału, mapa) kolumny „Czynsz” i „Z czynszem”; czynsz szacowany jest oznaczony „~… szac.” z podpowiedzią „brak czynszu w ofercie”. Gdy próbka < `min_samples` (3), analiza ma flagę „mało danych” (nadal jest liczona, jeśli próbka > 0). Wartość można nadpisać ręcznie (DATA-02) jako najem z czynszem.
- Akceptacja: test — próba [3000, 3400, 3500, 9000] z czynszem 700 i czynsz nieruchomości 600 → mediana z czynszem 4150, najem 3550; próbka 2 → `low_data = true`; oferta bez czynszu → „szac.”.
- Etap: E1.5 · Status: done (2026-12-14; nadpisanie `monthly_rent_estimate`; czynsz 2026-12-17)

### RENT-05 — Wykluczanie ofert najmu
Na ekranie edycji nieruchomości użytkownik może:
- wykluczyć ofertę najmu z porównania **dla tej nieruchomości** (`excluded = true`),
- oznaczyć ofertę jako **ignorowaną globalnie** (`rental.ignored = true`, np. pokój zamiast mieszkania),
- dodać ofertę najmu **ręcznie po linku** (pobranie i zapis jak w RENT-01, `manual = true`).
Wykluczenia i ręczne dodania przetrwają ponowne dopasowanie automatyczne. Każda zmiana uruchamia przeliczenie analizy.
- Akceptacja: wykluczona oferta nie wraca po ponownym dopasowaniu; zmienia się mediana i ROI.
Także z mapy (WEB-12): dodanie oferty z bazy do porównania (`manual = true`); usunięcie z porównania — oferta dodana tylko ręcznie traci powiązanie, dopasowana automatycznie jest wykluczana.
- Etap: E1.7, E1.8 (mapa) · Status: done (2026-12-15; dodanie po linku — Otodom; przywrócenie ignorowanej oferty przelicza wszystkie nieruchomości)

### RENT-06 — Próba najmu dla wariantu podziału
Dla mieszkań powyżej `split.rent_min_area_m2` (domyślnie 45 m²) druga próba najmu: oferty o metrażu ok. połowy mieszkania (połowa ± tolerancja `rental_match`), z tymi samymi krokami promienia (RENT-03). Wykluczanie, przywracanie, dodanie ręczne i z mapy — jak RENT-05 / WEB-12, osobno dla wariantu „podział”.
- Realizacja: osobna tabela `property_rental_split` (zamiast kolumny `variant` w kluczu `property_rental` — bez przebudowy tabeli, ścieżka „całe” bez zmian). Docelowy metraż = połowa ±`rental_match.area_tolerance_pct`, pokoje dowolne, te same kroki promienia (RENT-03). Wariant dla metrażu > `split.rent_min_area_m2`. Akcje RENT-05 z parametrem `variant=split` (strony i API).
- Etap: E1.13 · Status: done (2026-12-17)
