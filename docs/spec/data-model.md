---
type: spec
title: Model danych
area: DATA
updated: 2026-12-17
---

# Model danych

Baza: SQLite przez SQLAlchemy, schemat wersjonowany migracjami Alembic (możliwe późniejsze przejście na PostgreSQL bez zmian w kodzie). Nazwy po angielsku.

## Encje (zarys — szczegóły ustala plan E1.1)

| Encja | Najważniejsze pola |
|---|---|
| `search_profile` | name, portal(e), transaction (sale/rent), city, districts[], price_min/max, price_m2_min/max, area_min/max, rooms_min/max, max_age_days, max_pages, enabled — źródło: plik konfiguracji |
| `property` | id, title, street, district, city, lat, lon, geo_precision, area_m2, rooms, floor, floors_total, build_year, market (primary/secondary), renovation (full/partial/ready/developer), furnished (bool/null), heating (urban/gas/electric/boiler_room/tiled_stove/heat_pump/other), share_pct (udział %, NULL = całość), auction (licytacja), broker (bool), broker_fee_pct, monthly_admin_fee, key_money, utilities_desc, status (new/watched/contact/rejected), notes, first_seen_at, last_seen_at, active, analysis_state, analyzed_at, geocoded_at (NULL = lokalizacja do ustalenia), llm_queued_at (kolejka analizy LLM), merged_into_id (scalona z — WEB-06) |
| `listing` | id, property_id, portal, portal_id, url, title, price, price_m2, published_at, published_at_estimated (data szacowana — SCAN-02, migracja 0017), first_seen_at, last_seen_at, active, agency_name, agent_name, phone (+48…), phone_source (description/portal/manual), is_business, raw_snapshot_ref, description, details_fetched_at, origin_property_id (przed scaleniem) |
| `price_history` | listing_id, observed_at, price |
| `property_override` | property_id, field, value, created_at — ręczne nadpisania |
| `merge_candidate` | property_a (mniejsze ID), property_b, score, reasons[], group_color, state (open/merged/dismissed), created_at, updated_at |
| `rental` | id, portal, portal_id, url, title, published_at, first_seen_at, last_seen_at, active, rent, admin_fee, heating_fee, area_m2, rooms, street, building_no, district, city, is_business, lat, lon, geo_precision, geocoded_at (NULL = kolejka lokalizacji), needs_map (lokalizacja z mapy strony oferty), map_radius_m, ignored (global) |
| `property_rental` | property_id, rental_id, distance_m, auto (bool), excluded (bool), manual (bool) — relacja wiele-do-wielu |
| `property_comparable` | property_id, other_property_id, manual (bool), excluded (bool), created_at — ręczne zmiany próby rabatu (CALC-09) |
| `analysis` | property_id, computed_at, inputs (JSON; m.in. najem z czynszem i czynsz nieruchomości — CALC-02), price, price_m2, monthly_rent (najem z czynszem − czynsz nieruchomości, CALC-02), renovation_cost, broker_cost, pcc_cost, notary_cost, furnishing_cost, total_investment, annual_rent_gross, annual_rent_net, roi_pct, loan_*, cash_on_cash_pct, own_funds (inwestycja − kredyt + prowizja, CALC-04), split_own_funds / split_annual_cash_flow / split_cash_on_cash_pct (CALC-13), rent_sample_size, low_data (bool), discount_vs_offers_pct, offers_sample_size, discount_vs_rcn_pct, rcn_sample_size, rcn_median_m2, rcn_radius_m, is_opportunity_offers, is_opportunity_rcn, is_opportunity (= którykolwiek), opportunity_source (offers/rcn/offers+rcn), has_assumptions — jedna bieżąca na nieruchomość |
| `rcn_transaction` | id (`<przestrzeń nazw>:<ID transakcji>:<ID lokalu>`), teryt, deed_date, price_gross (transakcji), unit_price_gross (lokalu), unit_price_m2 (do porównania), area_m2, rooms, floor, market, transaction_type, share, address_raw (`LOK_ADRES`), city, street, building_no, lat, lon, geo_precision, geocoded_at, version_id, fetched_at (data pobrania), first_fetched_at |
| `property_rcn` | property_id, rcn_id, distance_m, auto (bool), excluded (bool), manual (bool) — próba transakcji RCN (RCN-03/04) |
| `llm_result` | property_id, provider, model, created_at, raw_json, valid (bool), attempts, error |
| `geocode_cache` | query, lat, lon, precision, created_at |
| `job_run` | id, kind, trigger (cli/cron/web), started_at, finished_at, state, progress, log, errors[], pid, args[], summary (JSON), cancel_requested_at, cancel_mode (stop/rollback); stan: running/succeeded/failed/cancelled |
| `job_lock` | kind, holder_run_id, acquired_at |
| `scan_stat` | id, job_run_id (NULL poza zadaniem), scan_at (znacznik skanu = `price_history.observed_at`), profile, portal, transaction, started_at, finished_at, search_s, details_s, pages, pages_reported, page_limit_hit, fetched (N), filtered (F), known (D1), reposted (D2), cross_linked (S1), cross_merged (S2), cross_possible (S?), copies_skipped (K), new (W), price_changes (P), details_fetched, errors[], blocked, max_age_days, portal_max_age_days, max_pages, oldest_published_at, newest_published_at, oldest_new_published_at; indeks (portal, transaction, scan_at) — SCAN-11, migracja 0016 |
| `report_sent` | sent_at, criteria_files[], recipients[], success |

## Wymagania

### DATA-01 — Nieruchomość i ogłoszenia
Jedna nieruchomość ma wiele ogłoszeń (różne portale, ponowne wystawienia). Analiza, nadpisania, status, notatki i dopasowania najmu należą do nieruchomości; cena, link, portal i dane kontaktowe — do ogłoszenia. Bieżąca cena nieruchomości = najniższa cena aktywnego ogłoszenia.
- Akceptacja: test — dwa ogłoszenia scalone w jedną nieruchomość; analiza liczona raz, z niższą ceną.
- Etap: E1.1 · Status: done

### DATA-02 — Nadpisania ręczne
Edycja pola na ekranie zapisuje `property_override`. Wartość efektywna = nadpisanie, jeśli istnieje, w przeciwnym razie wartość ze skanu/LLM. Pola tylko ręczne (bez kolumny w `property`): `price` (domyślnie z ogłoszeń), `monthly_rent_estimate`, `renovation_cost`, `furnishing_cost` (CALC-10), `split_adaptation_cost` (CALC-12), parametry kredytu `loan_down_payment_pct`, `loan_interest_pct`, `loan_years`, `loan_commission_pct` (CALC-04, WEB-22; bez nadpisania — `loan.*` z konfiguracji). Skan i LLM nigdy nie zmieniają nadpisań. Interfejs oznacza wartości pochodzące z nadpisań i pozwala je usunąć.
- Akceptacja: test — po nadpisaniu `renovation` i ponownej analizie LLM wartość efektywna pozostaje ręczna.
- Etap: E1.1 (model), E1.7 (UI) · Status: done (2026-12-15; UI: formularz szczegółów, oznaczenie „ręcznie”, usunięcie przez puste pole; API `overrides`)

### DATA-03 — Historia cen
Każda zmiana ceny ogłoszenia zapisuje wpis w `price_history`. Spadek ceny powoduje ponowne przeliczenie analizy i oznaczenie „obniżka” dla raportu.
- Akceptacja: test — skan z niższą ceną tworzy wpis historii i nową analizę.
- Etap: E1.2 · Status: in-progress (historia cen: E1.2 — także pierwsza cena i zmiana ceny na stronie ogłoszenia; przeliczenie analizy po zmianie ceny: E1.5; oznaczenie „obniżka” w raporcie: E4)

### DATA-04 — Aktywność ogłoszeń sprzedaży
Ogłoszenie widziane w skanie: `last_seen_at = teraz`, `active = true`. Ogłoszenie niewidziane przez `listing_inactive_after_days` (domyślnie 7) dni: `active = false`. Nieruchomość jest aktywna, gdy ma co najmniej jedno aktywne ogłoszenie. Dane nigdy nie są usuwane.
- Akceptacja: test z podstawionym czasem.
- Etap: E1.2 · Status: done (2026-12-14; dezaktywacja tylko dla portali poprawnie przeskanowanych w danym przebiegu)

### DATA-05 — Statusy i notatki
Nieruchomość ma status nadawany ręcznie: `new`, `watched`, `contact`, `rejected`, oraz pole notatek. Odrzucone są domyślnie ukryte w widokach i raportach.
- Akceptacja: filtr domyślny listy nie zwraca `rejected`.
- Etap: E1.6 · Status: done (2026-12-14; raporty — E4)

### DATA-06 — „Nowa” nieruchomość
Nieruchomość jest „nowa w raporcie”, gdy `first_seen_at` > data ostatniego udanego `report_sent`. W UI plakietka „nowa” przez `new_badge_days` (domyślnie 3) dni od `first_seen_at`.
- Akceptacja: test obu reguł.
- Etap: E1.6 (plakietka), E4 (raport) · Status: in-progress (plakietka: E1.6)

### DATA-07 — Kandydaci do scalenia
Po każdym skanie (i komendą `merge find`) system wyszukuje pary aktywnych, niescalonych nieruchomości będące prawdopodobnie tym samym mieszkaniem i zapisuje `merge_candidate` z powodami. Kryteria (konfigurowalne, sekcja `merge`): ten sam telefon **lub** ta sama nazwa biura/agenta (`merge.require_contact`), oraz metraż ±0,5 m², cena ±3 %, ta sama liczba pokoi i piętro (gdy znane po obu stronach), odległość ≤ 150 m (gdy obie mają współrzędne; inaczej ta sama dzielnica). Grupy (spójne składowe par) mają wspólny kolor w UI. **Scalenie zawsze wymaga ręcznego zatwierdzenia** ([decyzja 0006](../decisions/0006-nieruchomosc-i-ogloszenia.md)); możliwe też „rozdziel” i „to nie duplikat” (para odrzucona nie wraca). Kandydaci otwarci, którzy przestali spełniać kryteria, są usuwani przy kolejnym wyszukiwaniu.
Scalenie: ogłoszenia nieruchomości źródłowej przechodzą do docelowej (`listing.origin_property_id` pamięta pochodzenie), źródłowa dostaje `merged_into_id` i znika z listy; dane, nadpisania i najem docelowej wygrywają. Rozdzielenie przywraca ogłoszenia wg `origin_property_id`. Po obu przeliczenie (CALC-08).
- Akceptacja: test — dwie nieruchomości spełniające kryteria tworzą kandydata z listą powodów; bez zatwierdzenia nie są scalane; scal → rozdziel przywraca stan.
Metraż zaokrąglony (DATA-12) poszerza tolerancję metrażu o ±0,5 m²; nieruchomość, której wszystkie ogłoszenia mają współrzędne przybliżone (`geo_error_m`, Adresowo 500 m), ma odpowiednio większy dopuszczalny odstęp.
- Etap: E3.1, E3.2 (metraż zaokrąglony, współrzędne przybliżone) · Status: done (2026-12-16; rozdzielenie oznacza parę jako „nie duplikat”; łańcuch scaleń wskazuje ostatnią docelową)

### DATA-08 — Migracje
Każda zmiana schematu ma migrację Alembic; baza jest tworzona i aktualizowana wyłącznie przez migracje. Na SQLite migracja wykonuje się w jednej transakcji (także DDL) z wyłączonymi na ten czas kluczami obcymi; nowe naruszenia kluczy obcych wycofują całą migrację.
- Akceptacja: `alembic upgrade head` na pustej bazie daje aktualny schemat; migracja na bazie z danymi przechodzi; przerwana migracja nie zostawia zmian.
- Etap: E1.1, E1.8 (transakcja) · Status: done (2026-12-15)

### DATA-09 — Ogrzewanie
Pole `property.heating`: `urban` (miejskie), `gas`, `electric`, `boiler_room` (kotłownia), `tiled_stove` (piece kaflowe), `heat_pump`, `other`. Źródła: portal (SCAN-05) > LLM (tylko gdy brak z portalu, LLM-02) — nadpisanie ręczne wygrywa (DATA-02). Widoczne i edytowalne w szczegółach, filtr na liście, w API.
- Akceptacja: parsowanie z zapisanej strony; LLM nie nadpisuje wartości z portalu.
- Etap: E1.8 · Status: done (2026-12-15)

### DATA-10 — Udział
Pole `property.share_pct`: udział we współwłasności w procentach, gdy sprzedawany jest tylko udział (np. 1/2 → 50); `NULL` = całość (100 %). Źródło: LLM (LLM-02); nadpisanie ręczne wygrywa (0 < udział ≤ 100). Wpływ na obliczenia (decyzja użytkownika, 2026-12-15): przeliczenie na całość — CALC-01, CALC-02, CALC-06, CALC-07. Flaga „udział N %” i filtr „całość / udział” na liście.
- Akceptacja: udział 50 % — remont, umeblowanie i najem × 0,5; cena/m² całości; poza próbami innych; bez okazji.
- Etap: E1.9 · Status: done (2026-12-15)

### DATA-11 — Licytacja
Pole `property.auction`: licytacja (komornicza, syndyk, przetarg); `NULL`/`false` = zwykła sprzedaż. Źródło: LLM; nadpisanie ręczne wygrywa. Tylko oznaczenie (decyzja użytkownika): flaga „licytacja” i filtr na liście, bez wpływu na obliczenia.
- Etap: E1.9 · Status: done (2026-12-15)

### DATA-12 — Automatyczne scalanie pewnych duplikatów
Para aktywnych, niescalonych nieruchomości jest scalana automatycznie (bez potwierdzenia), gdy: cena równa, dzielnica równa, metraż równy (±0,01 m²), cena/m² równa (po zaokrągleniu do 1 zł), wspólny oferent lub agent (z portalu albo wyczytany przez LLM — LLM-07; porównanie bez polskich znaków i wielkości liter); pokoje i piętro, gdy znane po obu stronach, równe. Docelowa = starsza (`first_seen_at`). Scalenie zapisane jako automatyczne z powodami, widoczne na szczegółach; „rozdziel” działa jak przy ręcznym (DATA-07, WEB-06), rozdzielona para nie jest scalana ponownie. Metraż zaokrąglony (portal z `area_precision_m2`, np. Adresowo, ogłoszenie bez pobranych szczegółów i bez nadpisania metrażu): tolerancja metrażu powiększona o pół kroku zaokrąglenia (±0,5 m²), cena/m² nie jest porównywana, para z rynkiem pierwotnym nie jest scalana automatycznie ([decyzja 0013](../decisions/0013-scalanie-przy-metrazu-zaokraglonym.md)); po pobraniu szczegółów metraż jest dokładny i obowiązuje zwykła reguła. Uruchamiane po skanie i po analizie LLM; wyłącznik `merge.auto`. Uzupełnia decyzję 0006 ([decyzja 0012](../decisions/0012-automatyczne-scalanie-duplikatow.md)).
- Zapis: para w `merge_candidate` ze stanem `merged` i `auto = true`, powody zaczynają się od „scalono automatycznie”. Grupa > 2: każda młodsza do najstarszej; para z najstarszą odrzucona — zostaje osobno. Wywołanie po `find_candidates` w skanie, na końcu `analyze` (gdy coś przeanalizowano) i ręcznie `merge auto`; liczba w wyniku przebiegu (`auto_merged`).
- Akceptacja: test — para spełniająca wszystkie warunki scalona, różnica ceny 1 zł — nie; po rozdzieleniu kolejny przebieg nie scala.
- Etap: E1.10, E3.2 (metraż zaokrąglony) · Status: done (2026-12-16; 2026-12-17: decyzja 0013)

### DATA-13 — Próba najmu wariantu podziału
Tabela `property_rental_split` (jak `property_rental`: `distance_m`, `auto`, `excluded`, `manual`) — powiązania z ofertami najmu dla wariantu „po podziale” (RENT-06); kolumny wyniku w `analysis` (CALC-12). Migracja 0015.
- Etap: E1.13 · Status: done (2026-12-17)

### DATA-14 — Klucz źródła ogłoszenia
`listing.source_ref` (String 100, indeks; migracja 0018) — klucz oferty źródłowej, gdy portal agreguje oferty innych: `gratka:<id>` (ogłoszenia prywatne z Gratki na Oferty.net), `domy:<konto biura>:<numer CRM>` (eksport biura przez domy.pl — konto z adresu miniatury), `domy:f-<id>` (lokale deweloperów). Sam numer CRM (`NET-102`) nie jest kluczem — biura mają te same krótkie numery.
- Skan (SCAN-10): nowe ogłoszenie z kluczem dołącza do nieruchomości najstarszego ogłoszenia z tym samym kluczem (ten sam portal → D2 „ponowne wystawienie”, inny → S1) albo do oryginału na portalu źródłowym (`gratka:<id>` → ogłoszenie `gratka` o tym ID, po E3.5); bez dopasowania jest zapisywane jako zwykłe (inaczej niż kopie OLX).
- Scalanie automatyczne (DATA-12): nieruchomości, których ogłoszenia mają ten sam `source_ref`, są scalane do najstarszej bez porównywania danych (powód „ten sam kod źródła oferty: …”); pary odrzucone lub rozdzielone zostają osobno.
- Najem: klucz nie jest zapisywany (oferty najmu nie są scalane).
- Akceptacja: testy skanu (ponowny eksport, kopia z oryginałem, bez oryginału) i scalania; migracja na kopii prawdziwej bazy.
- Etap: E3.3 · Status: done (2026-12-17)
