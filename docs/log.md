---
type: log
title: Dziennik zmian dokumentacji
---

# Dziennik

Najnowsze na górze. Format: `## RRRR-MM-DD — krok/kontekst`, potem lista zmian.

## 2026-12-17 — czynsz w przychodzie z najmu
- CALC-02, RENT-04 ([decyzja 0015](decisions/0015-najem-z-czynszem.md)): przychód = mediana najmu z czynszem − czynsz nieruchomości; brak/0/nierealny czynsz (> 60 zł/m²) → szacunek metraż × stawka zł/m² z próby (mediana, min. 3 oferty) albo `income.admin_fee_per_m2_default` (18); założenie `admin_fee_estimated`, pole czynszu na stronie oferty, walidacja przy edycji.
- CALC-12: podział = 2 × mediana z czynszem − czynsz całego mieszkania.
- WWW: kolumna „Z czynszem” i oznaczenie „~… szac.” w tabelach najmu (strona oferty, próba podziału, mapa najmu); wzory z medianą z czynszem i czynszem; nadpisanie „Szacowany najem z czynszem”.
- Konfiguracja: `income.admin_fee_per_m2_default`, `income.admin_fee_max_per_m2`. Bez migracji (wejścia w `analysis.inputs`).

## 2026-12-17 — E3.3 Oferty.net (done)
- Krok 0 (22 zapytania, [e33-recon](sources/e33-recon-2026-12-17.md)): filtr dzielnic `text_queue[]` (lista), wyróżnione tylko na stronie 1, 19 ofert/stronę, `ps[owner][]` łączone przez OR; kod `NET-gratka-…` tylko u ofert prywatnych, biura — numery CRM (niejednoznaczne), konto biura w adresie miniatury (domy.pl, base64); „dodano” = import do Oferty.net; współrzędne wg `data-prc` (0 dokładne, −1 Gratka, 3 dzielnica); telefon oferenta w HTML; deweloperzy 38 % (inwestycja 30+ lokali jednego dnia) → decyzja użytkownika: `exclude_owner`.
- SCAN-13: wtyczka `portals/oferty_net.py` (sprzedaż i najem, filtry w adresie, okno 1/7/30/90/180/360, dzielnice listą, sortowanie wg daty, szczegóły ze strony, czas Warszawy → UTC), fixtures `tests/fixtures/oferty_net/` (`capture_fixture.py --portal oferty_net`).
- SCAN-02: wczesny koniec listy `SearchPage.sorted_by_date` (strona ze zwykłymi pozycjami sprzed okna jest ostatnią; wyróżnione nie kończą; bez `page_limit_hit`) — Otodom nie korzysta (sortowanie po dacie podbicia); `exclude_owner` (CFG-02) w adresie i lokalnie.
- DATA-14 / SCAN-10: `listing.source_ref` (migracja 0018, sprawdzona na kopii prawdziwej bazy) — `gratka:` / `domy:<konto>:<numer>` / `domy:f-`; przy skanie dołączenie do ogłoszenia z tym samym kluczem (D2/S1), bez dopasowania — zwykłe ogłoszenie; scalanie automatyczne po kluczu ([decyzja 0014](decisions/0014-klucz-zrodla-oferty.md)).
- Telefon oferenta ze strony ogłoszenia (`phone_source = portal`, dopisek w decyzji 0010); `agent_name` biura/dewelopera.
- Odejścia od planu: zob. [plan E3.3](plans/E3.3.md#odejścia-od-planu-wykonanie).
- Skan na kopii bazy ([e33-check](sources/e33-check-2026-12-17.md)): sprzedaż 5 z 17 stron (wczesny koniec przy oknie 2 dni), 34 nowe, 2 scalone automatycznie z Otodom (agent z karty oferenta), telefony 12/12; najem 18 nowych. Wpis skanu #37 w prawdziwej bazie ma stan `running`, ale jego proces nie działa.

## 2026-12-17 — kredyt po podziale i parametry kredytu
- CALC-13: scenariusz kredytowy dla wariantu „po podziale” — środki własne (z adaptacją), cash flow, cash-on-cash; kolumny `analysis.split_own_funds`, `split_annual_cash_flow`, `split_cash_on_cash_pct`; sekcja „Kredyt” w dwóch kolumnach.
- CALC-04: prowizja banku `loan.commission_pct` (domyślnie 0 %), płacona ze środków własnych — nie zmienia inwestycji ani ROI; kolumny `analysis.loan_commission`, `analysis.own_funds`. Migracja 0019 (sprawdzona na kopii prawdziwej bazy).
- WEB-22: parametry kredytu (wkład, oprocentowanie, okres, prowizja) nadpisywane dla oferty (`loan_*` w `property_override`) i domyślne zmieniane z WWW — zapis bloku `loan:` w `config.yaml` z zachowaniem komentarzy + zadanie „Przelicz wszystko”; API `GET/PUT /api/v1/settings/loan`. Strona `/jobs` pokazuje komunikat `msg`.
- Źródło domyślnych parametrów kredytu (20 %, 7 %, 25 lat): wartości przyjęte przy E1.5, bez źródła rynkowego.

## 2026-12-17 — poprawka: analiza jednej oferty bez szczegółów
- LLM-03: `analyze --property ID` (także przycisk w UI) dla oferty, której ogłoszenia nie mają jeszcze pobranych szczegółów, pobiera najpierw ich strony (`services.scan.fetch_property_details`) zamiast kończyć błędem „brak opisu ogłoszenia (szczegóły w skanie)”. Zgłoszenie: Otodom 68744282 — skan pobiera szczegóły z limitem `scan.max_details_per_run`, świeże oferty czekały na kolejny skan.

## 2026-12-17 — E3.2 Adresowo.pl (done)
- Krok 0 (14 zapytań, [e32-check](sources/e32-check-2026-12-17.md)): listy dzielnic mieszczą się w limicie 21 stron (Mokotów 306, Wola 234, Ochota 111), miasto nie (3228); strona poza zakresem zwraca stronę 1 (canonical bez `_l`); **strona ogłoszenia ma dokładny metraż**; najem: „+ opłaty”, „Kaucja”, JSON-LD z ceną 0; telefon za reCAPTCHA — nie pobieramy.
- SCAN-12: wtyczka `portals/adresowo.py` (selectolax/lexbor — nowa zależność), `portals/warsaw_areas.py` (osiedla MSI → dzielnica); sprzedaż wg list dzielnic (bez dzielnic — 18 list), najem z listy miasta, filtr lokalny wszystkich kryteriów, szczegóły z nagłówka i JSON-LD, najem bez otwierania stron (bez ulicy — dzielnica).
- SCAN-02: data z numeru ID (`services/id_dates.py`, `listing.published_at_estimated`, migracja 0017 — sprawdzona na kopii prawdziwej bazy), skala zapasowa wtyczki; koniec listy przy powtórzeniu ID; licznik ponad limit → `page_limit_hit`. SCAN-05: `detail_marker`, kolejka wg ID.
- DATA-12 / DATA-07: metraż zaokrąglony (±0,5 m² przed szczegółami, bez ceny/m², bez rynku pierwotnego), współrzędne przybliżone (`geo_error_m`) — [decyzja 0013](decisions/0013-scalanie-przy-metrazu-zaokraglonym.md). WEB-20: wniosek „filtered” dla `local_filters_only` bez rady o filtrach. WEB-04: kolumna „Dodane” (≈ przy szacunku).
- Poprawka: `get_portal` rejestrował wtyczki tylko przy pustym rejestrze — nowa wtyczka nie byłaby widoczna, gdy inne już zaimportowano.
- Odejścia od planu: pokoje bez `fp` (więcej zapytań niż zysku), skala zapasowa daty i ekstrapolacja tempem (bez nich filtr wieku nie działał przy pierwszym skanie — 27 ofert z Ochoty, część sprzed roku), wariant 0013 „ulica z numerem bez oferenta” odrzucony.
- Skan na kopii bazy (Ochota, 14 dni): 111 pozycji, 109 odrzuconych, 2 nowe ze szczegółami; 0 kandydatów z Adresowo.

## 2026-12-17 — plan kolejnych portali (E3)
- Decyzja użytkownika: kolejne portale zaczynając od Adresowo, potem Oferty.net i pozostałe. Scalona gałąź `portal-coverage-analysis` (rozpoznanie Adresowo/Oferty.net, `scripts/portal_coverage.py`); decyzja [0011](decisions/0011-wybor-portali.md) przyjęta z uzupełnieniem (zamiast wtyczki zwiadowczej — ocena ze statystyk skanów E1.16).
- Plany: [E3](plans/E3.md) (kolejność, wspólne zasady, ocena po 2 tygodniach), [E3.2 Adresowo](plans/E3.2.md), [E3.3 Oferty.net](plans/E3.3.md). Przenumerowanie: E3.2 Adresowo, E3.3 Oferty.net, E3.4 refaktoryzacja, E3.5 Gratka, E3.6 Morizon, E3.7–E3.9 pozostałe.
- Spec: SCAN-12, SCAN-13, DATA-14 (planned).

## 2026-12-17 — E1.16 statystyki skanów (done)
- SCAN-11: tabela `scan_stat` (migracja 0016) — wiersz na parę (profil, portal) w każdym skanie: czasy, strony (pobrane / zgłoszone / limit), liczniki N F D1 D2 S1 S2 S? K W P, okno profilu i wysłane do portalu, `published_at`, błędy, blokada, `job_run_id`. Pytania otwarte rozstrzygnięte wg planu: nowe = **W**; D = D1 + D2; N liczy wszystkie pozycje, F osobno; bilans N = F + D + S + K + W.
- WEB-20: `/stats/scans` (link ze „Statystyk”) — przebiegi z wierszami per portal, filtry, legenda, 9 reguł wniosków (progi `scan_stats:`); przebiegi sprzed E1.16 jako jeden wiersz zbiorczy. WEB-21: lista zmian cen ze skanu. API `GET /api/v1/stats/scans[/{id}/price-changes]`.
- Odejścia od planu: dodatkowa kolumna `oldest_new_published_at` (reguła „nowe na brzegu okna” potrzebuje najstarszego **nowego**, nie przyjętego); dodatkowy próg `scan_stats.min_known_for_price_check` (100, z planu „D1 ≥ 100”); P liczy różne ogłoszenia (cena z wyników i ze strony ogłoszenia w jednym skanie = 1); drugie wystąpienie ogłoszenia w tym samym skanie liczy się jako D1; lista zmian cen tylko dla sprzedaży (najem nie ma historii czynszów); zaokrąglenie propozycji okna z hooka wtyczki `sent_max_age_days` zamiast stałej Otodom (portale bez hooka — „portal nie dostaje okna”); propozycja reguły 5 wskazuje refaktoryzację wtyczek E3.4 (po przenumerowaniu etapów E3).
- Migracja 0016 sprawdzona na kopiach: bieżącej bazy (0016 → 0015 → 0016) i kopii zapasowej sprzed 0012 (0012 → 0016) — `foreign_key_check` pusty, `integrity_check ok`. Uwaga: prawdziwa baza została podniesiona do 0016 już w trakcie kroku przez serwer `serve --lan` uruchomiony (11:04) z drzewa roboczego gałęzi — tabela pusta, zmiana addytywna.
- Prawdziwe dane: 7 przebiegów skanu sprzed E1.16 (tylko zbiorcze) — wnioski pojawią się po pierwszym skanie z nowym kodem. Ze zbiorczych widać: ostatni skan (#28) — 1415 odrzuconych filtrem (wcześniej 3–312; prawdopodobnie OLX bez filtra dzielnicy/wieku), P = 0 w sprzedaży w 4 ostatnich skanach przy 31–258 znanych; okazje tylko w jednym portalu: Otodom 70, OLX 1.

## 2026-12-17 — sortowanie wielopoziomowe listy (WEB-02)
- Lista ofert: drugi i trzeci poziom sortowania (`sort2`/`order2`, `sort3`/`order3`) — formularz „Sortuj po / następnie po”, znacznik poziomu w nagłówku (▲2, ▼3), parametry adresu i API, pliki kryteriów (pola opcjonalne, tylko gdy ustawione). Klik w nagłówek zmienia pierwszy poziom; powtórzony klucz na niższym poziomie jest pomijany. Remisy na końcu rozstrzyga ID rosnąco (wcześniej przy malejącym — ID malejąco).

## 2026-12-17 — E1.13 przychód po podziale (done)
- RENT-06: próba najmu ok. połowy metrażu (pokoje dowolne, kroki promienia) dla mieszkań > 45 m², w osobnej tabeli `property_rental_split` (odejście od planu: zamiast `variant` w kluczu `property_rental` — bez przebudowy tabeli). Wykluczanie, dodawanie po linku i z mapy (`?variant=split`) niezależne od próby całego mieszkania.
- CALC-12: przychód 2 × mediana, adaptacja z `split.adaptation_cost` (domyślnie 40 000 zł — propozycja z planu, do potwierdzenia) lub nadpisania, ROI podziału; okazja bez zmian. Wzory w WEB-13.
- WEB-17: tabela „całe | po podziale” na szczegółach, sekcja próby podziału, mapa wariantu, kolumna/sortowanie/filtr „ROI podział” na liście; nowy DATA-13. Migracja 0015 — sprawdzona na kopii prawdziwej bazy; po przeliczeniu ROI podziału ma 62 ze 154 analiz (61 wyższe niż całe; część prób 1–2 oferty — „mało danych”).

## 2026-12-16 — E1.12 potencjał podziału z rzutu (done)
- LLM-08: ocena rzutu przez `claude -p` (sonnet) z narzędziem Read na kopii obrazka; rzut z migawki Otodom (`floorPlans`, `images[isFloorPlan]`), pamięć podręczna `data/floorplans/`. Uruchamianie: strona zadań — „analizuj rzut” (zaznaczony), szczegóły — „także rzut” (niezaznaczony), CLI `analyze --floorplan/--no-floorplan`, `analyze-floorplan --property ID | --all-pending [--force]`.
- CALC-11: flaga „podział?”, filtr „Podział (rzut)”, sekcja na szczegółach z miniaturą i korektą ręczną (nadpisanie `split_potential`). Migracja 0014 (`property.split_*`) — sprawdzona na kopii prawdziwej bazy.
- Odejście od planu: surowy wynik w `property.split_raw` zamiast `llm_result` (sekcja „Wynik analizy LLM” pokazuje ostatni wynik treści).
- Próba na 6 ofertach ([źródło](sources/floorplan-trial-2026-12-16.md)): oceny trafne, wizualizacje 3D → „niepewne”. Strony wiedzy: `claude-headless.md`, `otodom.md`.

## 2026-12-16 — E1.10 automatyczne scalanie (done)
- DATA-12: `merge.auto_merge` — pełna zgodność ceny, dzielnicy, metrażu, ceny/m², pokoi/piętra (gdy znane) i oferenta/agenta → scalenie do najstarszej, bez potwierdzenia; po skanie, po analizie LLM i `merge auto`; „scalono automatycznie” + „Rozdziel” w sekcji scalania; rozdzielona para nie wraca.
- LLM-07: `advertiser_name`, `agent_name` w wyniku LLM i w `property` (gdy portal nie podaje). Migracja 0013 (`property.advertiser_name/agent_name`, `merge_candidate.auto`) — sprawdzona na kopii prawdziwej bazy (`fk []`, `integrity ok`).
- Stan `auto_merged` z planu zastąpiony kolumną `merge_candidate.auto` przy stanie `merged` (bez przebudowy ograniczenia CHECK w SQLite).
- Próba na kopii bazy: 32 scalenia; większość to ponowne wystawienia (te same tytuły), kilka grup deweloperskich z różnymi tytułami — możliwe różne lokale ([decyzja 0012](decisions/0012-automatyczne-scalanie-duplikatow.md)).
- Testy z identycznymi sztucznymi ofertami (`test_queue_limit_newest_first`, `test_deactivation_after_inactive_days`, `test_run_command`) — z wyłączonym `merge.auto`.

## 2026-12-16 — E1.11 lokalizacja z mapy (done)
- Przycisk „Pokaż lokalizację lub zmień na mapie” (aktywny także bez lokalizacji); na mapie okolicy tryb „Zmień lokalizację” z przeciąganym znacznikiem, „Zapisz lokalizację”, „Anuluj”, „Przywróć z geokodowania” (WEB-16).
- Lokalizacja ręczna = nadpisania `lat`/`lon`, przeliczenie dopasowań najmu, RCN i analizy; walidacja ±0,5° od Warszawy; API `PUT/DELETE /api/v1/properties/{id}/location` (GEO-03). Bez migracji.

## 2026-12-16 — E1.14 koszt remontu i umeblowania (done)
- Nadpisania `renovation_cost`, `furnishing_cost` (bez migracji): kwota zastępuje wyliczenie, bez mnożenia przez udział, wzór „wpisano ręcznie” (CALC-10).
- Szczegóły: pola w wierszach Remont i Umeblowanie z kwotą bieżącą, „Przywróć wyliczenie”; API przez istniejące `overrides` (WEB-18). Spec: `analysis.md`, `web-api.md`, `data-model.md` (DATA-02).

## 2026-12-16 — E1.15 dostęp z sieci lokalnej (done)
- `serve --lan` / `web.host: lan`: nasłuch na adresie IPv4 interfejsu LAN, wypisanie adresu, ostrzeżenie przy profilu Windows „Publiczna” (WEB-19).
- Filtr klientów `web.allowed_networks` (middleware ASGI, 403 poza listą); `scripts/windows/allow-lan.ps1` / `remove-lan.ps1` — reguła zapory tylko Prywatna + LocalSubnet. Dopisek w decyzji 0008, `config.md`, `dev-environment.md` (instrukcja, diagnostyka, GPO).
- Laptop: profil sieci nadal Public — przed testem z telefonu potrzebne kroki 1–2 z `dev-environment.md` (administrator). GPO nie blokuje reguł lokalnych.
- Poprawione 3 „niestabilne” testy `test_analyze_*` w `test_cli.py`: oferta testowa miała stałą datę, a CLI bierze domyślne okno 24 h od bieżącego czasu.

## 2026-12-16 — plany E1.10–E1.15
- Zgłoszenia użytkownika: automatyczne scalanie pewnych duplikatów (oferent/agent także z LLM), poprawianie lokalizacji na mapie, potencjał podziału z rzutu (45–80 m²), przychód z najmu po podziale (> 45 m²) z edycją próby, edycja kosztu remontu i umeblowania, dostęp z LAN do testów.
- Decyzje: scalanie automatyczne bez potwierdzenia (z rozdzieleniem); koszt adaptacji z konfiguracji i osobny ROI podziału (okazja bez zmian); analiza rzutu — checkbox domyślnie zaznaczony w analizie zbiorczej, opcja CLI, checkbox domyślnie niezaznaczony na ekranie oferty.
- Realizacja w jednej sesji po kolei (oszczędność tokenów): E1.15 → E1.14 → E1.11 → E1.10 → E1.12 → E1.13. Tryb batch (Message Batches) dla analizy LLM — opcja w E5.
- Nowe wymagania (planned): DATA-12, LLM-07, LLM-08, GEO-03, RENT-06, CALC-10…12, WEB-16…19.

## 2026-12-16 — RENT-03: stopniowany promień dopasowania najmu
- Zgłoszenie: dla otodom 68740809 do mediany najmu wchodziło 114 ofert z 1000 m, choć 47 było w 500 m.
- `rental_match.radius_steps_m` (500) + `step_min_samples` (10): najmniejszy krok z wystarczającą próbą; użyty promień w `analysis.inputs.rent_radius_m`, przy medianie najmu i na mapie najmu.

## 2026-12-16 — analiza pokrycia: Adresowo.pl i Oferty.net (gałąź `portal-coverage-analysis`)
- Jednorazowa próbka (wariant A, bez zmian w `src/`): `scripts/portal_coverage.py` (fetch/parse/verify/measure), wyniki w [sources/portal-coverage-2026-12/](sources/portal-coverage-2026-12/README.md) z [kontrolą wyrywkową](sources/portal-coverage-2026-12/kontrola.md) do oceny przez użytkownika.
- Ustalenie: baza to okno ~2 tygodni — bez korekty odsetek „nowych” ofert zawyżony kilkukrotnie; 65 % „unikalnych” z Adresowo jest na Otodom (starsze). Po korekcie: Adresowo ≈ 9 %, Oferty.net ≈ 8 % (zastępczo) nowych ofert w oknie; OLX 1,5 %.
- Nowe strony wiedzy: [portal-coverage.md](knowledge/portal-coverage.md), [adresowo.md](knowledge/adresowo.md), [oferty-net.md](knowledge/oferty-net.md); [otodom.md](knowledge/otodom.md) — blokada AWS WAF („Human Verification”, HTTP 405) po 21 wąskich wyszukiwaniach.
- Projekt decyzji [0011](decisions/0011-wybor-portali.md) (`proposed`): progi 10 % / 5 %, Adresowo — wtyczka zwiadowcza, Oferty.net — odłożyć do ponownej weryfikacji, E3.2 odłożyć. Bez zmian w `index.md` i `spec/` do decyzji użytkownika.

## 2026-12-16 — scalenie E2 i E3.1 do main
- E2 scalone pierwsze; E3.1 drugie — migracja `0011_merge_phones` przenumerowana na `0012_merge_phones` (`down_revision = 0011`), obie sprawdzone na kopii prawdziwej bazy (klucze obce i integralność OK).
- Konflikty: `web/app.py` (routery obu kroków), `list.html` (flaga okazji ze źródłem + kolor kandydata), dokumentacja (`CLAUDE.md`, `index.md`, `architecture.md`, `web-api.md`, `log.md`).
- `dev-workflow.md`: sekcja „Praca równoległa”; `.gitignore`: `.claude/worktrees/`, `criteria/.last.yaml`.

## 2026-12-16 — E2 Rejestr Cen Nieruchomości (done)
- Zrealizowano plan [E2](plans/E2.md) na gałęzi `e2-rcn` (równolegle z E3.1, osobny worktree i kopia bazy).
- Decyzje użytkownika: kroki promienia 500 → 1000 → 2000 m; RCN jako osobny wskaźnik okazji (CALC-07: dwa wskaźniki, okazja = którykolwiek); sekcja transakcji RCN jak oferty najmu + mapa próby (nowe RCN-05); lokalizacja transakcji = budynek (punkt RCN, zapasowo Nominatim po `LOK_ADRES`); Warszawa + 9 powiatów ościennych w `rcn.teryt`; import z pliku tylko GeoPackage.
- Ustalenia (sprostowanie wiki): `CQL_FILTER` jest ignorowany przez serwer — filtr FES 2.0 działa, także po `DOK_DATA` (pobieramy tylko okno `rcn.sync_months`); `SORTBY=gid` działa, ale bez linku `next`; tylko GML. Źródło: [rcn-wfs-2026-12-16.md](sources/rcn-wfs-2026-12-16.md).
- Zmienione wymagania: RCN-01…04, nowe RCN-05, CALC-07, CALC-08, WEB-01/02/04/07, CLI-01, `config.md` (sekcja `rcn`), `data-model.md` (`property_rcn`, nowe pola).
- Migracja `0011_rcn_sample` (`down_revision = 0010`), sprawdzona na kopii prawdziwej bazy (dotychczasowe okazje → `is_opportunity_offers`).
- Nowa zależność: pyproj 3.8.0. Wiki: `architecture.md`, `tech-stack.md`, `rcn.md`.
- Pierwsza pełna synchronizacja (kopia bazy): 66 244 transakcje z 10 powiatów w 9 min 19 s (82 zapytania WFS); wykryto i poprawiono niepełne strony w środku stronicowania (koniec wg `RESULTTYPE=hits`). 433 testy (3 znane niestabilne `test_analyze_*`).

## 2026-12-16 — E3.1 OLX, telefony, kandydaci do scalenia (done)
- Rozpoznanie OLX ([źródło](sources/olx-phones-2026-12-16.md)): dane w `__PRERENDERED_STATE__`, wyniki z pełnymi danymi ogłoszenia, kopie Otodom (`externalUrl`), bezgłowa przeglądarka blokowana (403 CloudFront).
- Telefony: „pokaż numer” Otodom wymaga reCAPTCHA, OLX — widocznej przeglądarki → [decyzja 0010](decisions/0010-telefony-bez-obchodzenia-zabezpieczen.md): numer z opisu i ręcznie; `fetch_phone` w interfejsie wtyczki.
- Wtyczka OLX (sprzedaż i najem), kopie Otodom dołączane do nieruchomości oryginału / pomijane (SCAN-10); kandydaci do scalenia, scal / rozdziel / „to nie duplikat”, flaga na liście, telefony edytowalne (DATA-07, WEB-06, WEB-01, WEB-04, API-01). Migracja 0011.
- Na kopii bazy ([źródło](sources/e31-check-2026-12-16.md)): 56 kopii Otodom dołączonych, 45 par kandydatów; wykryty i poprawiony 15-sekundowy przestój logu przebiegu przy zajętej bazie (JOB-01) i błędy wyłuskiwania ulic.
- Strony wiedzy: olx.md, otodom.md (telefon), architecture.md, tech-stack.md; spec SCAN-01/06/10, DATA-07, WEB-01/04/06, API-01, config.md.

## 2026-12-16 — zmiana planu etapów (decyzja użytkownika)
- E2 = tylko RCN. Raport e-mail (REP-01…03) i prywatność (GEN-03) → nowy E4.
- E3 rozbity: E3.1 OLX, telefony, kandydaci do scalenia; E3.2 refaktoryzacja pod łatwe dodawanie portali; E3.3 Oferty.net; E3.4 Nieruchomosci-online.pl; E3.5 Adresowo.pl; E3.6 Morizon; E3.7 Gratka.pl; E3.8 Domiporta.pl; E3.9 RynekPierwotny.pl.
- Dawny E4 (Docker, Claude z tokenem, dostawcy `anthropic_api`/`google`, cron) → E5; dawny E5 (kredyt, API pod Androida) → E6.
- Zaktualizowano `docs/index.md`, etapy w `docs/spec/`, strony wiedzy, decyzję 0008, CLAUDE.md oraz komunikaty w kodzie; plany E1.x zostały bez zmian (zapis stanu z chwili planowania).

## 2026-12-16 — poprawka: pozycja zastępcza w wynikach Otodom
- Zgłoszenie: ogłoszenie 9000062407 — adres z innej oferty, bardzo długa historia cen.
- Przyczyna: od 2026-12-15 Otodom dodaje na każdej stronie wyników pozycję z `id` 9000xxxxxx (wspólnym dla wszystkich stron), datą 1999-02-29 i `slug` innego ogłoszenia za każdym razem; parser brał `id` jako `portal_id`, więc różne oferty trafiały do jednego rekordu (także w najmie).
- Parser pomija takie pozycje (SCAN-04); z bazy usunięto 3 nieruchomości i 3 oferty najmu z tymi ID (prawdziwe ogłoszenia były już w bazie osobno), ręczne oferty najmu przeniesiono do właściwej nieruchomości.

## 2026-12-15 — E1.9 mapy okolicy i próby rabatu, udział, licytacja, edycja (done)
- Zgłoszenie użytkownika (9 punktów):
  1. próba rabatu z mapy;
  2. mapa z komunikacją, sklepami i usługami;
  3. wyróżnione przyciski map z ikoną;
  4. link przy medianie najmu;
  5. bez przewijania przy wyborze punktu;
  6. udział (LLM, domyślnie 100 %);
  7. licytacja (LLM, domyślnie nie);
  8. zamiana kolumn edycji;
  9. pola edycji z wartością bieżącą.
- Decyzje użytkownika: udział przeliczany na całość; licytacja tylko oznaczana.
- Zrealizowano plan [E1.9](plans/E1.9.md); 396 testów.
- Nowe wymagania: WEB-14, WEB-15, DATA-10, DATA-11.
- Zmienione wymagania: WEB-02, WEB-04, WEB-05, WEB-12, CALC-01, CALC-02, CALC-06, CALC-07, CALC-09, LLM-02, `config.md` (`map.poi_radius_m`).
- Migracja `0010` (`property.share_pct`, `property.auction`), sprawdzona na kopii bazy.
- Decyzja 0009 uzupełniona o Overpass API. Wiki: `architecture.md`, `tech-stack.md`. Źródło: [e19-check-2026-12-15.md](sources/e19-check-2026-12-15.md).

## 2026-12-15 — E1.8.1 filtr rynku na liście (done)
- Zgłoszenie użytkownika: filtr „Rynek — pierwotny czy wtórny” na ekranie Nieruchomości.
- `Criteria.markets` (wielokrotny wybór, także w plikach kryteriów i API `markets=`). Nieznany rynek liczy się jako wtórny, spójnie z CALC-01 i grupami rabatu. Spec WEB-02. Testy: filtr, formularz, API.

## 2026-12-15 — E1.8 mapa, najem z mapy, wzory, próba rabatu, ogrzewanie (done)
- Zgłoszenie użytkownika (7 punktów):
  1. mapa OSM z lokalizacją oferty;
  2. „Dodaj oferty najmu z mapy”: okręgi 1/2/3 km, komunikacja miejska, oferty w promieniu do 4 km, dodawanie do porównania;
  3. wzory przy opłacalności;
  4. lista ofert próby rabatu z dodawaniem i usuwaniem;
  5. liczba ofert przy rabacie jako link do tej listy;
  6. pole „Ogrzewanie” (portal + LLM);
  7. rynek pierwotny → stan deweloperski.
- Zrealizowano plan [E1.8](plans/E1.8.md); 382 testy.
- Nowe wymagania: WEB-12, WEB-13, CALC-09, DATA-09.
- Zmienione wymagania:
  - CALC-01 — kolejność ustalania stanu, rynek pierwotny → deweloperski;
  - CALC-06 — próba bez samej nieruchomości;
  - LLM-02 — `heating`, `null` nie kasuje stanu z portalu;
  - SCAN-05 — ogrzewanie, `construction_status`;
  - RENT-05 — z mapy;
  - DATA-08 — migracje w transakcji;
  - CLI-01 — `db refresh-details`;
  - `config.md` — `rental_match.map_radius_m`.
- Migracja `0009`: `property.heating`, tabela `property_comparable`.
- Na kopii bazy użytkownika migracja wywracała się na kluczach obcych i zostawiała bazę w połowie. `migrations/env.py`: transakcja z jawnym `BEGIN`, `foreign_keys=OFF` na czas migracji. Dwa testy regresji.
- Decyzja [0009](decisions/0009-kafelki-mapy-z-internetu.md): Leaflet w repo, kafelki ÖPNVKarte i OSM ładuje przeglądarka.
- Wiki: `architecture.md`, `tech-stack.md` (Leaflet 1.9.4, serwery kafelków), `otodom.md` (`heating`, `construction_status` — rozkład w 330 migawkach), `dev-environment.md` (migracje na prawdziwej bazie, CRLF z `write_text`).
- Źródło: [e18-check-2026-12-15.md](sources/e18-check-2026-12-15.md).
- Uwaga: identyfikator DATA-07 był już zajęty (kandydaci do scalenia), więc ogrzewanie ma DATA-09. Plan i kod zostały poprawione przed scaleniem.

## 2026-12-15 — E1.7.3 analiza LLM dla wybranych ofert (done)
- Zgłoszenie użytkownika („racjonalizacja”): nie analizować wszystkich ofert przez LLM — zaznaczanie ofert (pojedynczo, strona, wszystkie wyniki), bez ponownej analizy przeanalizowanych (z opcją), w zadaniach od najnowszych z filtrem „od” z dokładnością do godziny (domyślnie teraz − 1 dzień).
- Odpowiedzi: zaznaczanie = kolejka; automat = kolejka + 24 h; data = publikacja na portalu; scalanie po zakończeniu skanu użytkownika.
- Zrealizowano [E1.7.3](plans/E1.7.3.md): nowe LLM-06, WEB-11; zmiana LLM-03 (od najnowszych); `services/llm_queue.py`, `analyze.Selection`, opcje CLI, panel analizy, pasek kolejki na liście, API `/llm-queue`, migracja `0008`, `llm.auto_since_hours`; 350 testów.
- Praca w osobnej kopii roboczej (`git worktree`), bo użytkownik miał uruchomiony skan z katalogu projektu (wcześniejszy przebieg #1 wywrócił się przez edycję plików w trakcie — `dev-environment.md`).

## 2026-12-15 — E1.7.2 statystyki bazy, ciemny motyw (done)
- Zgłoszenie użytkownika: zakładka ze statystykami (najważniejsze: wielkość baz najmu i sprzedaży, stan — w spoczynku / aktualizowana) oraz ciemny motyw.
- Zrealizowano [E1.7.2](plans/E1.7.2.md): nowe wymagania WEB-09, WEB-10; `services/stats.py`, `/stats` (stan odświeżany co 5 s), `GET /api/v1/stats`, ciemna paleta CSS (kontrast ≥ 4,5:1), etykiety wartości źródłowych w formularzu edycji; 337 testów.
- Weryfikacja: zrzuty ekranu Playwright (lista, szczegóły, zadania, statystyki) na bazie testowej.

## 2026-12-15 — E1.7.1 zatrzymanie i wycofanie zadań (done)
- Zgłoszenie użytkownika po pierwszym pełnym skanie: opcja anulowania zadań w toku z czyszczeniem wyników. Odpowiedź: dwa przyciski — „Zatrzymaj” (dane zostają) i „Zatrzymaj i wycofaj” (usuwa rekordy utworzone przez przebieg).
- Zrealizowano [E1.7.1](plans/E1.7.1.md): nowe wymagania JOB-03, WEB-08; punkty kontrolne w `scan`/`analyze`/`recalc`, `jobs.rollback_run`, `request_cancel`, `kill_tree`, `POST /api/v1/jobs/{id}/cancel`, przyciski w panelu, migracja `0007` (stan `cancelled`, kolumny anulowania); 332 testy.
- Weryfikacja na żywo: pierwsza próba ujawniła wyścig (żądanie zapisane 34 ms przed końcem przebiegu zostało nadpisane stanem `succeeded`) — poprawione atomowymi przejściami stanu; druga próba: skan zatrzymany po 1. stronie, 3 nowe oferty najmu wycofane.

## 2026-12-15 — E1.7 WWW: szczegóły, edycja, zadania (done)
- Zrealizowano [E1.7](plans/E1.7.md): `services/jobs.py`, `details.py`, `edit.py`, `rentals_admin.py`, strony szczegółów i panelu zadań, pełne `/api/v1`, migracja `0006` (`job_run.pid/args/summary`); wszystkie przebiegi CLI zapisują `job_run` pod blokadą; 318 testów.
- Statusy: done — WEB-04, WEB-05, WEB-07, RENT-05, JOB-01, JOB-02, DATA-02, GEO-02; in-progress — API-01 (E5), CALC-08 (RCN), LLM-04 (raport, serwer), GEN-01, CLI-01.
- Spec: WEB-04/05/07, JOB-01/02, RENT-05 (przywrócenie ignorowanej przelicza wszystkie), `config.md` — `jobs.lock_timeout_h`, `data-model.md` — `job_run`.
- Wiki: `architecture.md`, `tech-stack.md`; źródło `sources/web-check-2026-12-15.md` (część E1.7).
- Weryfikacja na żywo: edycja stanu remontu zmienia ROI, zadanie `recalc` z panelu wykonane przez osobny proces, druga próba — 409. Poprawione w trakcie: przywrócenie ignorowanej oferty nie wracało do dopasowania; ostrzeżenie SQLAlchemy przy dodawaniu oferty po linku.

## 2026-12-15 — E1.6 WWW: lista (done)
- Plany [E1.6](plans/E1.6.md) i [E1.7](plans/E1.7.md); odpowiedzi użytkownika: htmx, zadania z WWW jako osobny proces CLI, `serve` domyślnie na 127.0.0.1 ([decyzja 0008](decisions/0008-adres-nasluchu-serwera.md)).
- Zrealizowano E1.6: `services/listing_query.py`, `services/criteria.py`, `web/` (FastAPI, Jinja2, htmx 2.0.11, `/api/v1`), komenda `serve`; 264 testy.
- Statusy: done — WEB-01, WEB-02, WEB-03, DATA-05; in-progress — DATA-06 (raport E2), API-01, GEN-01, CLI-01.
- Spec: `web-api.md` (htmx, adres nasłuchu, szczegóły WEB-01/02), `config.md` — `ui.price_drop_days`, `ui.page_size`, `web.host`, `web.port`.
- Wiki: `architecture.md`, `tech-stack.md`, `dev-environment.md` (zablokowany `pytest-current` — przyczyna zawieszeń pytest, obejście); źródło `sources/web-check-2026-12-15.md`.

## 2026-12-14 — E1.5 dopasowanie najmu i opłacalność (done)
- Zrealizowano [E1.5](plans/E1.5.md): `services/calc.py`, `matching.py`, `recalc.py`, komendy `recalc` i `run` (bez raportu), przeliczanie po `scan`/`analyze`, migracja `0005` (rozbicie kosztów w `analysis`); 218 testów.
- Statusy: done — RENT-03, RENT-04, CALC-01, CALC-02, CALC-03, CALC-05, CALC-06; in-progress — CALC-04 (E5), CALC-07 (RCN: E2), CALC-08 (edycja: E1.7, RCN: E2), DATA-03 („obniżka”: E2), GEO-02 (edycja: E1.7), CLI-01.
- Spec: CALC-01 (założenia), CALC-06 (min. próba), CALC-08 (jedna bieżąca analiza), CLI-01 (`recalc` bez opcji = wszystkie, `run` mimo błędów); `config.md` — `opportunity.min_offer_samples`; `data-model.md` — kolumny `analysis`.
- Wiki: `costs-and-taxes.md` (założenia, ograniczenie rabatu vs oferty), `dev-environment.md` (cp1250), `architecture.md`, `tech-stack.md`; źródło `sources/recalc-check-2026-12-14.md`.
- Weryfikacja: `recalc --all` na bazie testowej, ręczne przeliczenie jednej nieruchomości zgodne co do grosza; poprawiony błąd kodowania konsoli (U+2212).

## 2026-12-14 — E1.4 analiza LLM (done)
- Zrealizowano [E1.4](plans/E1.4.md): pakiet `llm/` (interfejs, schemat `ListingFacts`, `claude_cli`), `services/analyze.py` (kolejka, przełączanie dostawców, geokodowanie nieruchomości), komenda `analyze`, migracja `0004` (`llm_result.attempts/error`, `property.geocoded_at`); 189 testów.
- Statusy: done — LLM-02, LLM-03, LLM-05, GEO-01; in-progress — LLM-01 (`anthropic_api`/`google`: E4), LLM-04 (historia/raport/serwer), GEO-02, CLI-01.
- Spec: LLM-01 (interfejs zwraca surowy JSON, walidacja wspólna), LLM-02 (reguły uzupełniania pól), LLM-03 (kolejka tylko z opisem), GEO-01 (kolejność dla nieruchomości); `config.md` — `llm.model` (`haiku`), `llm.timeout_s`, `llm.command`; `data-model.md`.
- Wiki: `claude-headless.md` (zweryfikowany format `--json-schema`), `architecture.md`, `tech-stack.md`; źródło `sources/claude-cli-analyze-2026-12-14.md`.
- Weryfikacja na żywo: 3 analizy `claude -p` (haiku), wszystkie poprawne, ~10 s każda; poprawiono wyświetlanie sekcji najmu w `scan` bez profili `rent`.

## 2026-12-14 — E1.3 skan najmu, geokodowanie (done)
- Plany E1.3–E1.5 przygotowane razem; odpowiedzi użytkownika: model LLM `haiku`, dostawcy `anthropic_api`/`google` w E4, oferty najmu bez ulicy — lokalizacja z mapy portalu ([decyzja 0007](decisions/0007-lokalizacja-ofert-najmu.md)), rabat vs oferty z bazy (min. 5).
- Zrealizowano [E1.3](plans/E1.3.md): `geo/` (Nominatim, haversine), profile `rent` w `scan`, lokalizacja ofert najmu (Nominatim → mapa strony oferty → dzielnica), dezaktywacja ofert najmu, migracja `0003`; 155 testów.
- Statusy: done — RENT-01, RENT-02; in-progress — GEO-01 (nieruchomości: E1.4), CLI-01.
- Spec: RENT-01 (lokalizacja, brak ogrzewania w wynikach), RENT-03 (tylko precyzja building/street), GEO-01 (wybór wyniku z dzielnicy), GEO-02 przesunięte na E1.4/E1.5/E1.7; `config.md` — `geocode.*`, `scan.max_rental_details_per_run`; `data-model.md` — kolumny `rental`.
- Wiki: `otodom.md` (najem), nowa `nominatim.md`, `architecture.md`, `tech-stack.md`; źródło `sources/otodom-rent-nominatim-2026-12-14.md`.
- Weryfikacja na żywo: 37 ofert najmu, 18 zlokalizowanych (16 Nominatim, 2 z mapy); wykryty i poprawiony błąd ulic o tej samej nazwie (Rejtana: Wesoła zamiast Mokotowa).

## 2026-12-14 — limit szczegółów
- `scan.max_details_per_run`: 10 → 150 (decyzja użytkownika po skanie próbnym); usunięto przypomnienie z `index.md`.

## 2026-12-14 — E1.2 skan sprzedaży Otodom (done)
- Zrealizowano plan [E1.2](plans/E1.2.md): `fetch/` (httpx + Playwright, wykrywanie blokad), `portals/` (interfejs, Otodom), `services/scan.py`, komendy `scan` i `browser-login`, migracja `0002` (`listing.description`, `listing.details_fetched_at`, `property.build_year`); 109 testów.
- Statusy: done — SCAN-01, SCAN-02, SCAN-03, SCAN-04, SCAN-05, SCAN-07, SCAN-08, SCAN-09, DATA-04, CFG-02; in-progress — DATA-03 (przeliczenie po obniżce: E1.5), CLI-01.
- Spec: SCAN-01 — interfejs wtyczki opisany wg kodu (wtyczka parsuje, `Fetcher` pobiera); SCAN-05 — kolejka, snapshoty, 404; `config.md` — `scan.max_details_per_run`, `scan.timeout_s`, `scan.max_retries`, `scan.user_agent`, `paths.snapshot_dir`; `data-model.md` — nowe kolumny.
- Wiki: `otodom.md` przepisana (parametry URL, ścieżki JSON, czynsz `rentPrice` w wynikach, promowane +1, OneTrust), `architecture.md`, `tech-stack.md`; źródło `sources/otodom-fixtures-2026-12-14.md`.
- Skan próbny na żywo: 37 ogłoszeń, 2 × 10 szczegółów, bez blokad; Playwright i baner cookies potwierdzone.

## 2026-12-14 — E1.2 plan
- Plan [E1.2](plans/E1.2.md) (draft): skan sprzedaży Otodom. Zweryfikowano na żywo (2 zapytania): HTTP 200 bez blokady, `__NEXT_DATA__` z `searchAds.items` i `ad`.
- Decyzje: własne Chromium Playwright; limit szczegółów 10 na przebieg (tymczasowo — sekcja „Do zmiany” w `index.md`).
- `.env` lokalnie z wartościami `????`; aplikacja traktuje `????` jak brak sekretu.

## 2026-12-14 — E1.1 szkielet (done)
- Zrealizowano plan [E1.1](plans/E1.1.md): pakiet `src/realestate`, konfiguracja, 14 tabel + migracja `0001`, CLI, kopie, logi, skrypt Harmonogramu zadań; 33 testy.
- Zmiana stosu: Python 3.12 → 3.14, uv (decyzja 0002 zaktualizowana).
- Statusy: done — CFG-01, CFG-03, DATA-01, DATA-08, OPS-03, OPS-04, DEV-01; in-progress — GEN-01, GEN-02, CFG-02, DATA-02, CLI-01, OPS-01.
- Spec `config.md`: nowe klucze `costs.broker_fee_vat_pct`, `geocode.user_agent`, `report.criteria_files`, `report.send_empty`, `paths.*`.
- Wiki: `architecture.md` (stan faktyczny), `tech-stack.md` (wersje), nowa strona `dev-environment.md`.

## 2026-12-14 — sesja wymagań („grilling”)
- Utworzono specyfikację `docs/spec/` (GEN, DATA, CFG, SCAN, RENT, LLM, GEO, CALC, RCN, CLI, WEB, API, JOB, REP, OPS, DEV) — wszystkie wymagania `planned`.
- Utworzono wiki: `knowledge/` (architektura, stos, Otodom, OLX, RCN, koszty i podatki, Claude bez okna, sposób pracy), `sources/research-2026-12-14.md`.
- Zapisano decyzje 0001–0006.
- Ustalono etapy E1.1–E1.7, E2–E5.
