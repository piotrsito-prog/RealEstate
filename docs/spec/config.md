---
type: spec
title: Konfiguracja i wartości domyślne
area: CFG
updated: 2026-12-17
---

# Konfiguracja

### CFG-01 — Pliki konfiguracji
Konfiguracja w `config.yaml` (wersjonowany przykład `config.example.yaml`), sekrety w `.env` (poza repo). Ścieżka konfiguracji podawana opcją `--config` lub zmienną środowiskową. Konfiguracja jest walidowana przy starcie (czytelny błąd przy złej wartości).
- Akceptacja: błędna wartość (np. ujemny koszt remontu) zatrzymuje program z komunikatem wskazującym pole.
- Etap: E1.1 · Status: done

### CFG-02 — Profile skanowania
Wiele nazwanych profili (`search_profiles`), każdy: portal(e), typ transakcji, miasto, dzielnice, przedziały ceny, ceny/m², metrażu, liczby pokoi, maksymalny wiek ogłoszenia, limit stron, włączony/wyłączony. Profile skanowania są niezależne od zapisanych kryteriów widoku.
- Akceptacja: dwa profile skanują niezależnie; wyłączony profil jest pomijany.
Portale: `otodom`, `olx`, `adresowo` (E3.2), `oferty_net` (E3.3). `exclude_owner` (E3.3, domyślnie pusta lista): pomijani ogłoszeniodawcy — `private`, `agency`, `developer`, `municipality` (SCAN-02).
- Etap: E1.2 · Status: done (2026-12-14; jawnie wskazany `--profile` jest skanowany także, gdy wyłączony; Otodom: tylko miasto Warszawa)

### CFG-03 — Sekrety
`.env`: hasło aplikacji Gmail, klucze API (Anthropic, Google), `CLAUDE_CODE_OAUTH_TOKEN`. Sekrety nie trafiają do logów ani do bazy.
- Akceptacja: test — log przebiegu nie zawiera wartości sekretów.
- Etap: E1.1 · Status: done

## Wartości domyślne (do zmiany w `config.yaml`)

Parametry `loan.*` można też zmienić ze strony oferty (WEB-22) — zapis do `config.yaml` z zachowaniem komentarzy.

| Klucz | Domyślnie | Opis |
|---|---|---|
| `costs.renovation_per_m2.full` | 3000 zł | remont pełny |
| `costs.renovation_per_m2.partial` | 1200 zł | remont częściowy |
| `costs.renovation_per_m2.ready` | 0 zł | do zamieszkania |
| `costs.renovation_per_m2.developer` | 2500 zł | wykończenie stanu deweloperskiego |
| `costs.furnishing.fixed` | 30 000 zł | umeblowanie — ryczałt (tylko nieumeblowane) |
| `costs.furnishing.per_m2` | 300 zł | umeblowanie — za m² |
| `costs.broker_fee_default_pct` | 1,5 % | prowizja netto, gdy pośrednik, a LLM nie znalazł prowizji |
| `costs.broker_fee_vat_pct` | 23 % | VAT doliczany do prowizji domyślnej (razem 1,845 %) |
| `costs.pcc_pct` | 2 % | tylko rynek wtórny |
| `costs.notary_pct` | 1,5 % | notariusz + opłaty sądowe |
| `income.vacancy_weeks` | 1 | pustostan w roku |
| `income.rental_tax_pct` | 8,5 % | ryczałt od najmu |
| `income.admin_fee_per_m2_default` | 18 zł/m² | stawka zapasowa szacunku czynszu, gdy próba najmu ma mniej niż 3 oferty ze znanym czynszem (CALC-02) |
| `income.admin_fee_max_per_m2` | 60 zł/m² | czynsz powyżej tej stawki to błąd w ogłoszeniu, traktowany jak brak; limit przy edycji (CALC-02) |
| `loan.down_payment_pct` | 20 % | wkład własny (od ceny) |
| `loan.interest_pct` | 7,0 % | oprocentowanie roczne |
| `loan.years` | 25 | okres kredytu, raty równe |
| `loan.commission_pct` | 0 % | prowizja banku za udzielenie kredytu (% kredytu), płacona ze środków własnych |
| `rental_match.radius_m` | 1000 | promień dopasowania najmu — maksymalny (ostatni krok) |
| `rental_match.radius_steps_m` | [500] | mniejsze kroki promienia (RENT-03): bierzemy najmniejszy z co najmniej `step_min_samples` ofertami |
| `rental_match.step_min_samples` | 10 | ofert w kroku, by nie rozszerzać promienia |
| `rental_match.area_tolerance_pct` | 20 | tolerancja metrażu |
| `rental_match.rooms_tolerance` | 1 | tolerancja liczby pokoi |
| `rental_match.min_samples` | 3 | poniżej → „mało danych” |
| `rental_match.map_radius_m` | 4000 | promień map najmu i próby rabatu (WEB-12, WEB-15) |
| `map.poi_radius_m` | 1000 | promień punktów okolicy z Overpass (WEB-14) |
| `rental.inactive_after_days` | 7 | oferta najmu niewidziana → nieaktywna |
| `rental.history_days` | 90 | nieaktywne oferty liczone do średniej |
| `listing_inactive_after_days` | 7 | ogłoszenie sprzedaży niewidziane → nieaktywne |
| `opportunity.discount_threshold_pct` | 10 | próg flagi „okazja” |
| `opportunity.min_offer_samples` | 5 | min. ofert sprzedaży w dzielnicy (i rynku) do mediany ceny/m² (CALC-06) |
| `rcn.teryt` | 1465 + 1405, 1408, 1412, 1414, 1417, 1418, 1421, 1432, 1434 | powiaty pobierane przez `rcn-sync` — Warszawa i ościenne (nazwy w `config.example.yaml`) |
| `rcn.radius_steps_m` | [500, 1000, 2000] | kolejne promienie porównania (RCN-03), rosnące |
| `rcn.months` | 24 | okno transakcji w porównaniu (data aktu) |
| `rcn.sync_months` | 24 | okno aktów pobieranych przez `rcn-sync` (≥ `rcn.months`) |
| `rcn.area_tolerance_pct` | 30 | metraż transakcji ± % |
| `rcn.min_samples` | 5 | min. transakcji do rabatu vs RCN |
| `rcn.transaction_types` | [wolnyRynek] | rodzaje transakcji (`TRAN_RODZAJ_TRANS`) w porównaniu |
| `rcn.outlier_pct` | 1 | odstające ceny/m²: poza 1.–99. percentylem (powiat + rynek) |
| `rcn.wfs_url` | `https://mapy.geoportal.gov.pl/wss/service/rcn` | usługa WFS RCN |
| `rcn.page_size` | 1000 | rekordów na stronę WFS |
| `rcn.max_geocode_per_run` | 300 | zapytania Nominatim o adresy transakcji bez punktu w przebiegu |
| `scan.delay_s` | [2, 5] | losowe opóźnienie między zapytaniami |
| `scan.fetch_phones` | true | „pokaż numer” portalu dla nowych ogłoszeń sprzedaży — tylko wtyczki z `fetch_phone` (Otodom/OLX nie: decyzja 0010) |
| `scan.phones_from_description` | true | numer komórkowy z opisu ogłoszenia (SCAN-06) |
| `scan_stats.lookback_runs` | 5 | ostatnie skany pary (profil, portal) brane do wniosków (WEB-20) |
| `scan_stats.known_share_high_pct` | 90 | D/(N-F) — „okno za długie” |
| `scan_stats.filtered_share_high_pct` | 90 | F/N — „filtr portalu nieskuteczny” |
| `scan_stats.cross_share_high_pct` | 90 | S/(S+W) — „portal powiela inne” |
| `scan_stats.no_new_runs` | 5 | skany sprzedaży bez nowych — „portal nic nie wnosi” |
| `scan_stats.no_price_change_runs` | 10 | skany bez zmian cen — możliwa regresja parsera ceny |
| `scan_stats.min_known_for_price_check` | 100 | … gdy znanych (D1) łącznie co najmniej tyle |
| `merge.enabled` | true | wyszukiwanie kandydatów do scalenia po skanie (DATA-07) |
| `merge.require_contact` | true | wymagany wspólny telefon lub biuro/agent |
| `merge.area_tolerance_m2` | 0.5 | różnica metrażu |
| `merge.price_tolerance_pct` | 3 | różnica ceny (% większej) |
| `merge.max_distance_m` | 150 | odległość, gdy obie mają współrzędne (inaczej ta sama dzielnica) |
| `split.area_min_m2` / `split.area_max_m2` | 45 / 80 | metraż mieszkań, dla których oceniany jest rzut (LLM-08) |
| `split.rent_min_area_m2` | 45 | wariant „po podziale” dla metrażu powyżej progu (RENT-06) |
| `split.adaptation_cost.fixed` / `.per_m2` | 40 000 / 0 | koszt adaptacji do podziału (CALC-12), nadpisywany dla nieruchomości |
| `split.floorplan_in_analyze` | true | `analyze` (CLI, `run`) ocenia też rzuty przeanalizowanych; strona zadań — checkbox |
| `llm.floorplan_model` | `sonnet` | model oceny rzutu (z widzeniem) |
| `merge.auto` | true | scalanie automatyczne pewnych duplikatów (DATA-12) |
| `merge.auto_area_tolerance_m2` | 0.01 | różnica metrażu przy scalaniu automatycznym |
| `scan.max_details_per_run` | 150 | limit stron ogłoszeń otwieranych w przebiegu (SCAN-05); do 2026-12-14 tymczasowo 10 |
| `scan.max_rental_details_per_run` | 100 | limit stron ofert najmu otwieranych w przebiegu (lokalizacja z mapy, RENT-01) |
| `scan.timeout_s` | 30 | limit czasu zapytania / ładowania strony |
| `scan.max_retries` | 3 | ponowienia przy błędzie przejściowym |
| `scan.user_agent` | nagłówek Chrome | User-Agent zwykłych zapytań HTTP |
| `llm.provider` | `claude_cli` | `claude_cli` / `anthropic_api` / `google` |
| `llm.fallback_provider` | brak | zapasowy dostawca |
| `llm.max_per_run` | 100 | limit analiz na przebieg |
| `llm.model` | `haiku` | model dla `claude_cli` (alias lub pełna nazwa; decyzja użytkownika 2026-12-14) |
| `llm.timeout_s` | 180 | limit czasu jednego wywołania |
| `llm.command` | `claude` | program Claude Code |
| `llm.auto_since_hours` | 24 | automat (`run`, cron, `analyze` bez opcji): kolejka + oferty opublikowane w ostatnich N godzinach (LLM-06) |
| `geocode.min_interval_s` | 1 | limit Nominatim (min. 1) |
| `geocode.user_agent` | `realestate-personal-tool` | nagłówek dla Nominatim, bez danych osobowych |
| `geocode.base_url` | `https://nominatim.openstreetmap.org` | adres usługi Nominatim |
| `geocode.timeout_s` | 20 | limit czasu zapytania |
| `geocode.max_requests_per_run` | 1000 | zapytania sieciowe na przebieg (trafienia z pamięci podręcznej się nie liczą) |
| `geocode.portal_max_radius_m` | 500 | pinezka portalu o większym promieniu przybliżenia = tylko dzielnica |
| `ui.new_badge_days` | 3 | plakietka „nowa” |
| `ui.price_drop_days` | 14 | flaga „obniżka” na liście: ostatnia zmiana ceny to spadek nie starszy niż N dni |
| `ui.page_size` | 50 | pozycji na stronie listy |
| `web.host` | `127.0.0.1` | adres nasłuchu `serve`; `lan` = adres IP interfejsu sieci lokalnej, `0.0.0.0` = wszystkie interfejsy (decyzja 0008, WEB-19) |
| `web.port` | 8000 | port `serve` |
| `web.allowed_networks` | `127.0.0.0/8, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, ::1/128, fe80::/10` | sieci klientów dopuszczonych do strony i API; inni dostają 403 (WEB-19) |
| `report.top_n` | 10 | top N na sekcję |
| `report.recipients` | [] | odbiorcy raportu |
| `report.criteria_files` | [] | pliki kryteriów = sekcje raportu |
| `report.send_empty` | true | wysyłaj raport także bez nowości (REP-03) |
| `jobs.lock_timeout_h` | 6 | blokada zadania starsza niż N godzin jest zwalniana (JOB-02) |
| `backup.dir` | `./backups` | katalog kopii |
| `backup.keep_daily` / `keep_monthly` | 14 / 6 | rotacja kopii |
| `paths.db_path` | `data/realestate.db` | baza |
| `paths.log_dir` | `logs` | logi |
| `paths.browser_profile_dir` | `browser-profile` | trwały profil Playwright |
| `paths.criteria_dir` | `criteria` | zapisane kryteria widoku |
| `paths.snapshot_dir` | `data/snapshots` | surowe dane ogłoszeń (JSON, `<portal>/<id>.json`) |

Ścieżki względne liczone są względem katalogu pliku konfiguracji. Nieznane klucze są błędem (literówki nie przechodzą po cichu).
