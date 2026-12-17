---
type: concept
title: Architektura
updated: 2026-12-17
status: E2 (RCN — synchronizacja WFS/GeoPackage, porównanie transakcyjne, dwa wskaźniki okazji, sekcja i mapa próby RCN) i E3.1 (OLX sprzedaż i najem, telefony z opisu i ręcznie, kandydaci do scalenia, scal/rozdziel) zrealizowane równolegle po pełnym etapie E1; dalej E3.2 (portale), E4 (raport)
---

# Architektura

> Strona utrzymywana przez Claude Code. Sekcja „Stan faktyczny” opisuje kod; „Docelowo” — projekt z planu.

## Stan faktyczny (po E2 i E3.2)

```
src/realestate/
  cli.py              Typer — tylko interfejs; kody wyjścia 0/1/2(konfiguracja)/3(niezaimplementowane);
                      make_fetcher, make_geocoder, make_llm_providers — punkty podmiany w testach
  config.py           AppConfig (pydantic, extra=forbid) z config.yaml; Secrets (pydantic-settings) z .env/środowiska
  logging_setup.py    plik z rotacją + konsola (WARNING+), SecretMaskingFilter
  labels.py           (E1.8) polskie etykiety enumów (stan, rynek, ogrzewanie) — WWW, wzory, tekst dla LLM
  numfmt.py           (E1.8) liczby po polsku (money/num/pct) — wspólne dla WWW i usług
  db/
    base.py           Base z konwencją nazw ograniczeń; utcnow() — naiwny UTC
    models.py         15 tabel z docs/spec/data-model.md (E1.8: property_comparable, property.heating);
                      enumy jako tekst + CHECK
    session.py        engine (SQLite: foreign_keys=ON, WAL), sessionmaker
  migrations/         Alembic w pakiecie (script_location = realestate:migrations), render_as_batch;
                      SQLite: migracja w jednej transakcji (jawne BEGIN), foreign_keys=OFF na czas migracji
    versions/0001_initial.py, 0002_listing_details.py, 0003_rental_location.py, 0004_llm_result_details.py,
                      0005_analysis_breakdown.py, 0006_job_run_process.py,
                      0007_job_cancel.py, 0008_llm_queue.py, 0009_comparables_heating.py,
                      0010_share_auction.py, 0011_rcn_sample.py (E2), 0012_merge_phones.py (E3.1), …,
                      0016_scan_stat.py (E1.16), 0017_listing_published_at_estimated.py (E3.2),
                      0018_listing_source_ref.py (E3.3)
  fetch/              (E1.2)
    http.py           Fetcher: httpx, opóźnienie delay_s przed każdym zapytaniem poza pierwszym,
                      ponowienia (5xx, błąd połączenia), przy blokadzie/braku danych → przeglądarka
    browser.py        BrowserFetcher (Playwright, trwały profil browser-profile/<portal>), cookies,
                      browser_login (widoczne okno)
    blocking.py       detect_block, wyjątki FetchError / NotFound / PortalBlocked
  portals/            (E1.2)
    base.py           Portal (Protocol), ListingSummary, ListingDetail, SearchPage, rejestr,
                      fold/slugify, split_street (ulica bez „ul.”, numer budynku z nazwy);
                      E3.1: PhonePortal.fetch_phone (opcjonalne), extract_phone / normalize_phone,
                      ListingSummary.detail (pełne dane z wyników), external_url (kopia), lat/lon;
                      E3.2: detail_marker(), SearchPage.truncated, ListingSummary.published_at_estimated,
                      ListingDetail.published_at/published_before; rejestr importuje wtyczki, gdy
                      nazwy brak (nie tylko przy pustym rejestrze);
                      E3.3: SearchPage.sorted_by_date, parse_search_at (wtyczki relative_dates dostają
                      chwilę skanu), ListingSummary.source_ref/seller, ListingDetail.phone
    otodom.py         adresy wyszukiwania (sprzedaż/najem), parsowanie __NEXT_DATA__ (wyniki, ogłoszenie,
                      promień pinezki mapDetails.radius); parse_raw — obiekt `ad` (też z migawki);
                      E1.8: heating, construction_status → renovation
    olx.py            (E3.1) adresy wyszukiwania (sprzedaż/najem, district_id), parsowanie
                      window.__PRERENDERED_STATE__ (wyniki = pełne dane ogłoszenia), kopie Otodom
                      (otodom_key), ulica z tytułu/opisu najmu
    adresowo.py       (E3.2) listy dzielnic (sprzedaż bez dzielnic: 18 list; najem: lista miasta),
                      `_l{n}`, karty `div[data-offer-card]` (selectolax/lexbor), licznik re.totalOffers
                      → stron (40 + 120, maks. 21), canonical → bieżąca strona; strona ogłoszenia:
                      nagłówek #offer-navigation (dokładny metraż, piętro, rok budowy, opłaty),
                      JSON-LD Place, biuro, data względna → raw (migawka) → parse_raw; cechy:
                      detail_marker, local_filters_only, area_precision_m2, geo_error_m, id_dated
                      (+ id_anchor/id_per_day — skala zapasowa)
    oferty_net.py     (E3.3) jeden adres /mieszkania/szukaj (filtry ps[…], dzielnice text_queue[],
                      okno added_at_N, owner[] z exclude_owner, sortowanie added_at_desc; &page=N);
                      wiersze tr.property (19/stronę, highlight → promoted, „dziś o …” → UTC bez bazy
                      stref), klucz źródła z alt + miniatury base64 (gratka:/domy:); strona ogłoszenia:
                      dl, baseParam, opis, karta oferenta (telefon, osoba), mapa data-prc (tylko 0)
                      → raw → parse_raw; cechy: detail_marker, sorted_by_date, relative_dates,
                      sent_max_age_days
    warsaw_areas.py   (E3.2) osiedla/obszary MSI → dzielnica (district_of, district_of_slug)
  geo/                (E1.3)
    distance.py       haversine_m, bbox (filtr wstępny w SQL)
    crs.py            (E2) puwg92_to_wgs84: EPSG:2180 → WGS84 (pyproj, always_xy)
    nominatim.py      Geocoder: budynek → ulica → dzielnica, wynik z dzielnicy ogłoszenia, odstęp ≥ 1 s,
                      geocode_cache (także puste wyniki), limit zapytań na przebieg
  llm/                (E1.4)
    base.py           ListingFacts (pydantic, schemat LLM-02), LlmProvider (Protocol), extract_facts
                      (walidacja + 1 ponowienie), wyjątki ProviderAuthError/Unavailable/InvalidResponse
    prompt.py         instrukcja systemowa, tekst = znane dane + tytuł + opis (≤ 12 000 znaków)
    claude_cli.py     claude -p --json-schema (stdin, bez narzędzi), token_expiry_warning
    registry.py       make_providers(cfg): główny + zapasowy; anthropic_api/google → „E5”
  web/                (E1.6) — tylko interfejs
    app.py            create_app(cfg, session_factory=None): FastAPI, Jinja2, /static (htmx, CSS,
                      Leaflet 1.9.4, map.js); middleware NetworkFilter
    netfilter.py      (E1.15) filtr adresów klientów (web.allowed_networks → 403), wybór adresu LAN
                      dla serve --lan, wykrycie profilu sieci Windows „Publiczna”
    api_merge.py      (E3.1) /api/v1: merge-candidates (lista, find, merge, dismiss, reopen),
                      properties/{id}/merge-candidates, properties/{id}/split, listings/{id}/phone
    pages_merge.py    (E3.1) fragment /properties/{id}/merge (htmx) i formularze tych akcji
    api_scan_stats.py (E1.16) /api/v1/stats/scans, /api/v1/stats/scans/{id}/price-changes
    pages_scan_stats.py (E1.16) /stats/scans, /stats/scans/{id}/price-changes (scan_stats.html,
                      scan_price_changes.html)
    api.py            /api/v1: properties (lista, szczegóły, PATCH status/notatki, overrides, recalc,
                      analyze, rentals, rental-map, rentals/link, comparables), rentals (ignorowanie),
                      criteria (CRUD), jobs, meta
    actions.py        (E1.7) akcje wspólne stron i API: błędy usług → HTTP 404/409/422
    api_rcn.py        (E2) /api/v1/properties/{id}/rcn (GET/POST, PATCH/DELETE …/{rcn_id}), rcn-map;
                      akcje wspólne ze stronami RCN — osobny router (praca równoległa z E3.1)
    pages_rcn.py      (E2) /properties/{id}/rcn/map, dodaj / wyklucz / usuń z próby (formularze)
    pages.py          /properties (lista, filtry, sortowanie, strony), status/notatki (htmx lub
                      formularz + przekierowanie), /criteria; E1.7: /properties/{id} (szczegóły,
                      edycja, przelicz, wymuś analizę, najem), /jobs (panel, przebieg, fragment htmx)
    deps.py, format.py  sesja na żądanie; formatowanie liczb (spacja nierozdzielająca, przecinek)
    templates/, static/ base, list, _status, detail, jobs, job, _job, stats, _db_state, rental_map,
                      (E2) _rcn.html (sekcja w detail.html), rcn_map.html + rcn-map.js;
                      app.css (ciemny motyw na zmiennych CSS), htmx.min.js 2.0.11,
                      leaflet/ (1.9.4); map-core.js (kafelki, okręgi, znacznik, punkty okolicy z
                      Overpass) + rental-map.js, sale-map.js, area-map.js (dane z #map-data,
                      zmiany przez /api/v1); _maps.html — makro przycisków map (kolor + ikona)
  services/
    db_admin.py       upgrade()/check() — Alembic programowo
    properties.py     effective_value / set_override / clear_override / current_price / has_location
    analyze.py        kolejka pending z opisem → LLM (przełączanie dostawców) → llm_result + pola
                      property → geokodowanie przeanalizowanych (budynek → pinezka → ulica → dzielnica)
    listing_query.py  (E1.6) PropertyRow (wartości efektywne + bieżąca analiza + flagi), Criteria,
                      filtrowanie/sortowanie w Pythonie, stronicowanie, filtr profilu
    criteria.py       (E1.6) pliki kryteriów YAML w criteria_dir, `.last.yaml`
    details.py        (E1.7) property_detail: pola (efektywne/źródłowe/nadpisane), analiza, ogłoszenia,
                      historia cen, oferty najmu, wynik LLM
    edit.py           (E1.7) apply_edits: typy i walidacja, nadpisania, geokodowanie po zmianie
                      adresu, współrzędne ręczne, przeliczenie; parametry kredytu loan_* (WEB-22)
    loan_settings.py  (WEB-22) domyślne loan.* z WWW: podmiana bloku `loan:` w config.yaml
                      (komentarze zostają), kontrolne wczytanie, cfg.loan w pamięci
    rentals_admin.py  (E1.7) wyklucz/przywróć, ignoruj globalnie, dodaj ofertę najmu po linku;
                      (E1.8) link_rentals (z mapy), unlink (ręczna — usuń, automatyczna — wyklucz)
    floorplan.py      (E1.12) rzut z migawki, pobranie i pamięć podręczna, ocena, zapis split_*
    location.py       (E1.11) lokalizacja ręczna z mapy (nadpisania lat/lon), przywrócenie, obszar
    rental_map.py     (E1.8) oferty najmu w promieniu map_radius_m ze stanem względem nieruchomości;
                      (E1.9) property_point, area_map (mapa okolicy)
    sale_map.py       (E1.9) oferty sprzedaży wokół nieruchomości ze stanem względem próby rabatu
    comparables.py    (E1.8) próba rabatu: sample_rows, add (ID/link, spoza bazy — pobranie),
                      set_excluded, remove
    explain.py        (E1.8) formulas(analysis): wzory z liczbami z analysis.inputs
    llm_queue.py      (E1.7.3) kolejka analizy LLM (property.llm_queued_at): add/remove/queued_ids
    stats.py          (E1.7.2) statystyki: stan bazy (trwający przebieg), sprzedaż, najem, dzielnice,
                      ostatnie przebiegi, rozmiary plików — /stats i GET /api/v1/stats
    jobs.py           (E1.7) job_run + job_lock: start/adopt/finish, konflikty (run ↔ scan/analyze/
                      recalc), blokady osierocone (PID, czas), JobLogHandler, launch_background
    calc.py           (E1.5) czyste obliczenia: compute(CalcInputs) → CalcResult, median, loan_payment,
                      discount_pct, opportunity; założenia dla braków; resolve_renovation, broker_fee
                      (wspólne z wzorami). Czynsz (CALC-02, decyzja 0015): known_fee, admin_fee_rate,
                      fee_or_estimate, rental_fee_view (tabele najmu: „Z czynszem”, „szac.”)
    matching.py       (E1.5) match_property: bbox w SQL + haversine, metraż/pokoje, precyzja
                      building/street; rent_rows (najem, czynsz, metraż), rent_sample
    recalc.py         (E1.5) recalc(ids|None): dopasowanie → mediana najmu z czynszem − czynsz
                      nieruchomości (rent_totals) → compute → rabat vs
                      mediana ofert → okazja; zastępuje wiersz analysis. E2: + próba RCN (rcn_match)
                      → rabat vs RCN → dwa wskaźniki okazji (calc.Opportunity). E1.8: offer_groups (dzielnica,
                      rynek) + offer_sample (bez siebie, − usunięte, + ręczne) per nieruchomość
    merge.py          (E3.1) find_candidates (okno po metrażu, kryteria DATA-07, grupy i kolory),
                      merge / split / dismiss / reopen, set_phone (ręczny), property_info, open_colors;
                      E1.10: auto_merge (DATA-12); E3.2: area_slack (metraż zaokrąglony przed
                      szczegółami), geo_error (współrzędne przybliżone) — decyzja 0013;
                      E3.3: _merge_same_source — ten sam listing.source_ref → scalenie (decyzja 0014)
    id_dates.py       (E3.2) IdDateScale: data z numeru ID (interpolacja po punktach z bazy,
                      ekstrapolacja tempem, skala zapasowa wtyczki) — SCAN-02
    backup.py         kopia przez sqlite3 backup API + rotacja (dzienne/miesięczne)
    rcn.py            (E2) WfsClient (FES 2.0, SORTBY gid, STARTINDEX, ponowienia, opóźnienie), parse_page
                      (GML), record_from_props (ID, adres, udział, rynek), assign_unit_prices, upsert
                      (first_fetched_at/fetched_at), geocode_missing, sync, import_file, is_new
    rcn_gpkg.py       (E2) GeoPackage: tabela z LOK_FUNKCJA, nagłówek GPKG + WKB (punkt), → RcnRecord
    rcn_match.py      (E2) build_context (okno, percentyle powiat+rynek), candidates (bbox + haversine),
                      fits, match_property: kroki promienia, property_rcn (auto/manual/excluded), mediana
    rcn_admin.py      (E2) set_excluded / add / remove + section (dane sekcji RCN szczegółów i API)
    rcn_map.py        (E2) transakcje w promieniu największego kroku ze stanem i powodem niedopasowania
    scan.py           scan(): profile sale → strony wyników → filtr lokalny → upsert → kolejka
                      szczegółów (limit); profile rent → rental (upsert) → lokalizacja ofert
                      (Nominatim, mapa strony oferty, dzielnica) → dezaktywacja niewidzianych
                      (ogłoszenia i oferty najmu); rentals_for_average(); ScanResult;
                      apply_portal_facts, refresh_from_snapshots (E1.8, `db refresh-details`);
                      E3.1: kopie (find_original → ogłoszenie przy nieruchomości oryginału),
                      szczegóły z wyników, telefony (opis, _fetch_phones), kandydaci po skanie;
                      E1.16: PortalStat per (profil, portal) w ScanResult.portal_stats, classify_new
                      po scaleniu (D2/S2/S?), save_stats → scan_stat (także przy przerwaniu);
                      E3.2: _estimate_dates (portale id_dated), koniec listy przy powtórzeniu ID,
                      truncated → page_limit_hit, _apply_detail_date, kolejka szczegółów wg ID,
                      detail_marker przy stronach ogłoszeń (też comparables, rentals_admin);
                      E3.3: _beyond_window (wczesny koniec listy sorted_by_date, bez wyróżnionych),
                      find_by_source_ref (ten sam klucz → D2/S1, oryginał na portalu źródłowym),
                      exclude_owner w matches, telefon ze strony ogłoszenia (phone_source=portal)
    scan_stats.py     (E1.16) runs (przebiegi z wierszami scan_stat + zbiorcze sprzed E1.16),
                      reguły wniosków jako czyste funkcje na Row (evaluate), price_changes (WEB-21);
                      E3.2: wniosek „filtered” dla portali local_filters_only bez rady o filtrach
scripts/windows/register-tasks.ps1   Harmonogram zadań: run i backup codziennie, rcn-sync miesięcznie
scripts/capture_fixture.py           zapis przyciętej strony portalu do tests/fixtures/ (otodom, olx,
                                    adresowo — E3.2, oferty_net — E3.3)
tests/                              pytest; baza tymczasowa na migracjach (conftest.write_config)
```

Zasady wprowadzone w E1.1:
- **Konfiguracja**: ścieżki względne liczone od katalogu pliku konfiguracji; nieznane klucze = błąd; wybór pliku `--config` > `REALESTATE_CONFIG` > `./config.yaml`.
- **Wartość efektywna** pola nieruchomości: `property_override` > kolumna `property` (dla `price`: najniższa cena aktywnego ogłoszenia). Dozwolone pola: `OVERRIDABLE_FIELDS` w `services/properties.py`.
- **Schemat** zmienia się wyłącznie migracjami; test `alembic check` pilnuje zgodności modeli z migracjami.
- **CLI** importuje usługi leniwie (szybki start, brak zależności dla komend niezaimplementowanych).

Zasady wprowadzone w E1.2:
- **Wtyczka portalu nie pobiera** — buduje adresy i parsuje HTML; pobieranie, opóźnienia i blokady są wspólne (`Fetcher`). Testy usługi skanu używają atrapy `FakeFetcher` (adres → HTML).
- **Przebieg skanu**: commit po każdej stronie wyników i po każdym ogłoszeniu (przerwanie nie traci danych). `PortalBlocked` przerywa dany portal (także kolejkę szczegółów); inne błędy — tylko bieżące wyszukiwanie/ogłoszenie. Błędy zbierane w `ScanResult.errors`, CLI zwraca wtedy kod 1.
- **Kolejka szczegółów** = `listing.details_fetched_at IS NULL` (aktywne), najnowsze najpierw, limit `scan.max_details_per_run` łącznie na przebieg.
- **Kolumny `property` = dane ze skanu**; skan je nadpisuje danymi ze strony ogłoszenia, nadpisania ręczne żyją osobno i wygrywają w wartości efektywnej.
- **Dezaktywacja** tylko dla portali poprawnie przeskanowanych w przebiegu; `property.active` liczone jednym UPDATE z EXISTS.
- **Snapshoty** ogłoszeń: `paths.snapshot_dir/<portal>/<portal_id>.json`, ścieżka względna w `listing.raw_snapshot_ref`.
- Współrzędne z portalu zapisywane w `property.lat/lon` bez `geo_precision` (ustali geokodowanie, E1.3/E1.4).

Zasady wprowadzone w E1.3:
- **Oferty najmu** tylko z listy wyników; strona oferty otwierana wyłącznie po pinezkę z mapy, gdy brak ulicy lub ulica nieznaleziona (decyzja 0007). Kolejki: `rental.geocoded_at IS NULL` (lokalizacja), `rental.needs_map` (strona oferty).
- **Geokoder** jest wspólny (najem teraz, nieruchomości w E1.4); limit `geocode.max_requests_per_run` liczy tylko zapytania sieciowe. Niedostępny Nominatim = błąd przebiegu, kolejka czeka; wyczerpany limit = nie błąd.
- `ScanResult.changed_property_ids` i `rentals_changed` — wejście dla przeliczeń (E1.5).

Zasady wprowadzone w E1.4:
- **LLM zapisuje kolumny `property`** (jak skan); nadpisania ręczne wygrywają w wartości efektywnej (LLM-05). Pola strony mają pierwszeństwo przed LLM dla czynszu, piętra, pokoi, rynku.
- **Stany analizy**: `pending` → `done` (poprawny wynik) / `failed` (2× niezgodny ze schematem — do ręcznego uzupełnienia). Brak działającego dostawcy przerywa przebieg, nieruchomości zostają `pending`.
- **Geokodowanie nieruchomości** po LLM, kolejka `property.geocoded_at IS NULL`; ponowna analiza zeruje `geocoded_at`.

Zasady wprowadzone w E1.5:
- **Obliczenia bez bazy** (`calc.compute`) — test referencyjny CALC-05 na czystej funkcji; `recalc` tylko zbiera wejścia z wartości efektywnych.
- **Jedna bieżąca analiza** na nieruchomość; `inputs` zawiera wejścia, próbę najmu, medianę ofert, założenia i użytą konfigurację kosztów.
- Przeliczane są nieruchomości `done`/`failed`; `pending` czekają na LLM (jawne `recalc --property` liczy każdą).
- **Wyzwalacze w CLI**: `scan` → zmiana cen (te nieruchomości) lub zmiana ofert najmu (wszystkie); `analyze` → przeanalizowane; `run` = scan → analyze → recalc wszystkich. Kroki CLI (`_scan_step`, `_analyze_step`, `_recalc_step`) są wspólne dla komend i `run`.
- Teksty wypisywane w konsoli — tylko znaki z cp1250 (dev-environment.md).

Zasady wprowadzone w E1.6:
- **Lista filtrowana w Pythonie** na wierszach z wartości efektywnych (nadpisania), proste warunki (aktywność, status) w SQL.
- **Strony i API wołają te same usługi**; test pilnuje, że każda trasa strony ma odpowiednik w `/api/v1`. Strony działają bez JS (formularze + przekierowanie 303), htmx podmienia fragmenty.
- **Kryteria** = model `Criteria` (pydantic) — parametry adresu listy, parametry API (`Query()` z modelem) i zawartość plików YAML (raport E4).
- `serve` domyślnie na `127.0.0.1` (decyzja 0008); migracje przy starcie.

Zasady wprowadzone w E1.7:
- **Każdy przebieg** (`scan`, `analyze`, `recalc`, `run`, `backup`) — z CLI, crona i WWW — ma `job_run` pod blokadą; log przebiegu = rekordy `logging` (INFO+, maskowanie sekretów); wynik usług w `summary`.
- **Zadania z WWW** = osobny proces CLI: serwer zakłada przebieg i blokadę (od razu 409 przy kolizji), proces dostaje `--job-id` i przejmuje przebieg (PID). Wyjście procesu → `logs/jobs-web.log`.
- **Edycja = nadpisania** (DATA-02); pusta wartość usuwa nadpisanie. Po każdej zmianie przeliczenie nieruchomości; ignorowanie oferty przelicza powiązane, przywrócenie — wszystkie.
- SQLite: `busy_timeout` 15 s (serwer i procesy zadań piszą równolegle, WAL).
- Wykrywanie żywego procesu bez sygnałów (`os.kill` na Windows kończy proces) — `OpenProcess`/`GetExitCodeProcess`.

Zasady wprowadzone w E1.7.1 (JOB-03):
- **Zatrzymanie kooperacyjne**: usługi wołają `jobs.checkpoint()` po każdym zapisanym elemencie; w przebiegu CLI `jobs.cancellation()` sprawdza `job_run.cancel_requested_at` co ≤ 1 s i rzuca `JobCancelled` (`BaseException` — nie gubi go żadne `except Exception`). Poza przebiegiem `checkpoint()` nic nie robi.
- **Atomowe przejścia stanu**: zakończenie przebiegu — `UPDATE … WHERE cancel_requested_at IS NULL`; żądanie zatrzymania — `UPDATE … WHERE state = 'running'`. Żądanie nie ginie w wyścigu z końcem przebiegu (wykryte w weryfikacji na żywo).
- **Wycofanie** po znacznikach czasu od `job_run.started_at` (kolizje wyklucza blokada `scan`/`run`); martwy proces lub „wymuś” (`taskkill /T /F`) — anulowanie wykonuje żądanie WWW.

Zasady wprowadzone w E1.7.3 (LLM-06):
- **LLM nie analizuje wszystkiego**: `analyze` dostaje `Selection` — kolejka (zaznaczone na liście, zawsze analizowane) → okno czasowe publikacji ≥ „od”, od najnowszych, domyślnie bez przeanalizowanych; łączny limit `llm.max_per_run`. Automat (`run`, cron): kolejka + `llm.auto_since_hours`.
- Czas „od” w interfejsie i CLI jest lokalny, w bazie naiwny UTC — konwersja w CLI (`_parse_local`); WWW przekazuje czas lokalny do procesu CLI.
- Prace przy działającym procesie użytkownika — w osobnej kopii roboczej (`git worktree`); przebieg uruchomiony z katalogu projektu ładuje moduły leniwie i wywraca się na plikach zmienionych w trakcie (przebieg #1, 2026-12-15).

Zasady wprowadzone w E1.8:
- **Stan wykończenia**: nadpisanie > LLM > portal (`construction_status`) > reguła rynku (pierwotny → deweloperski, przy obliczeniu). Portal zapisuje stan tylko przed analizą LLM lub gdy pusty; LLM `null` nie kasuje stanu z portalu. **Ogrzewanie**: portal > LLM (tylko gdy brak).
- **Próba rabatu per nieruchomość**: grupa automatyczna liczona w locie, w bazie tylko zmiany ręczne (`property_comparable`); ID próby w `analysis.inputs.offers_sample` — lista na stronie pokazuje dokładnie to, z czego policzono medianę.
- **Wzory** z `analysis.inputs` (wejścia + migawka konfiguracji), nie z bieżącej konfiguracji; wybór stanu i prowizji (`resolve_renovation`, `broker_fee`) wspólny dla obliczeń i wzorów.
- **Mapa**: dane w JSON osadzonym w stronie, zmiany przez `/api/v1` (odpowiedź = nowe dane mapy, bez przeładowania); formularze jako zapas bez JS. Kafelki ładuje przeglądarka (decyzja 0009).
- **Migracje SQLite transakcyjne** (pysqlite nie obejmuje DDL transakcją — przerwana migracja zostawiała bazę w połowie); `foreign_keys=OFF` na czas migracji, bo przebudowa tabeli (batch) usuwa starą tabelę; nowe naruszenia kluczy obcych wycofują migrację. Wykryte na kopii bazy użytkownika — testy na pustej bazie tego nie pokazywały.

Zasady wprowadzone w E1.9:
- **Udział** (`share_pct`) — przeliczenie na całość w jednym miejscu: `calc.compute` (`CalcInputs.share`: remont, umeblowanie, najem × udział), `recalc` (cena/m² całości, udziały poza próbami — `offer_price_m2` → `None`, bez okazji), lista (`price_m2` całości). **Licytacja** — tylko oznaczenie.
- **Edycja z wartościami bieżącymi**: formularz wypełniony wartościami efektywnymi (`edit.input_value` — postać, która po sparsowaniu daje tę samą wartość); `apply_edits` porównuje z wartością efektywną (bez zmian = brak nadpisania), a wartość równa źródłowej (`edit.source_value`) usuwa nadpisanie.
- **Mapy**: jeden rdzeń JS (`REMap`) i trzy strony; punkty okolicy z Overpass ładowane w przeglądarce tylko po włączeniu warstwy (na mapie okolicy — od razu). Odświeżenie tabeli bez przewijania strony (`keepScroll`).
- Klasy CSS przycisków nie mogą kolidować z klasami kontenerów (`.map` → `.btn-map`) — wykryte na zrzucie ekranu, testy HTML tego nie widzą.

Zasady wprowadzone w E2:
- **RCN = osobna kategoria atrakcyjności** (CALC-07): `is_opportunity_offers` i `is_opportunity_rcn` liczone niezależnie, `is_opportunity` = którykolwiek, `opportunity_source` = `offers`/`rcn`/`offers+rcn`. Lista: kolumny „Rabat (oferty)” i „Rabat RCN”, filtr źródła okazji.
- **Próba RCN zapisywana w całości** (`property_rcn`, wzór `property_rental`), w odróżnieniu od próby ofert (tylko zmiany ręczne): automatyczne powiązania zmieniają się przy przeliczeniu, wykluczone i ręczne zostają. Promień — pierwszy krok z `rcn.radius_steps_m`, przy którym próba po zmianach ręcznych ma `rcn.min_samples`.
- **Lokalizacja transakcji = budynek** (punkt z RCN; bez punktu — Nominatim po `LOK_ADRES`); do próby automatycznej tylko precyzja `building`.
- **Synchronizacja per powiat**: wszystkie strony powiatu → filtr → cena/m² (liczba lokali w transakcji) → upsert → commit; błąd powiatu nie zatrzymuje pozostałych. Po `rcn-sync` — `recalc` wszystkich (CALC-08). `rcn-sync` zatrzymywalny (checkpoint po stronie), bez wycofania.
- **Pliki wspólne z równoległym E3.1** zmieniane w osobnych blokach: routery `api_rcn.py`/`pages_rcn.py` (test zgodności stron i API we własnym pliku testów), sekcja `_rcn.html` przez include, w `config.py` tylko `Rcn`.

Zasady wprowadzone w E3.1:
- **Wyniki z pełnymi danymi** (`ListingSummary.detail`) — skan stosuje je od razu (`apply_detail`, migawka), ogłoszenie nie trafia do kolejki szczegółów; portal bez tej cechy (Otodom) działa jak dotąd.
- **Kopia ogłoszenia z innego portalu** (`external_url`) nie tworzy nieruchomości: ogłoszenie dołączane do nieruchomości oryginału (pewne — nie jest to scalanie z DATA-07), bez oryginału pomijane; w najmie zawsze pomijane.
- **Telefony**: z opisu (bez zapytań), z portalu tylko przez `fetch_phone` przy `scan.fetch_phones` (decyzja 0010 — Otodom/OLX nie), ręcznie (`phone_source = manual`, skan nie nadpisuje).
- **Scalanie zawsze ręczne** (decyzja 0006): skan tylko zapisuje kandydatów; scalenie przenosi ogłoszenia (pochodzenie w `listing.origin_property_id` — bez klucza obcego, by złączenia `property`–`listing` zostały jednoznaczne), źródłowa (`merged_into_id`) znika z listy i z prób rabatu (nieaktywna). Rozdzielenie = para „nie duplikat”.
- **Praca równoległa** z E2: osobne routery (`api_merge.py`, `pages_merge.py`) i szablony (`_merge.html`, `_merge_body.html`, `_phone.html`); test „każda akcja strony ma endpoint” dla routera scalania osobno.

Zasady wprowadzone w E1.14 (CALC-10, WEB-18):
- **Nadpisanie wyniku obliczenia**: `renovation_cost`/`furnishing_cost` to pola tylko w `property_override` (bez migracji); `calc.compute` używa kwoty zamiast stawek. Wartość „bieżąca” w formularzu pochodzi z `analysis` (`edit.computed_cost`), a niezmieniona kwota nie tworzy nadpisania.

Zasady wprowadzone w E1.10 (DATA-12, LLM-07):
- **Scalanie automatyczne** (`merge.auto_merge`) używa tej samej funkcji `merge()` co ręczne (para `merge_candidate` ze stanem `merged`, `auto = true`) — rozdzielenie i blokada ponownego scalenia działają tak samo. Porównanie w oknie po cenie (równa cena), grupy łączone do najstarszej.
- Oferent/agent z LLM w kolumnach `property` (tylko gdy portal nie podaje) — kontakt do porównań to suma nazw z ogłoszeń i z LLM.

Zasady wprowadzone w E1.13 (RENT-06, CALC-12, WEB-17):
- **Wariant próby najmu** jako parametr `variant` (`whole`/`split`) w dopasowaniu, akcjach RENT-05, mapie najmu, stronach i API; powiązania „split” w osobnej tabeli `property_rental_split` — kod ścieżki „całe” nie filtruje po wariancie. Obliczenie podziału (`calc.compute_split`) obok głównego, bez wpływu na okazję.

Zasady wprowadzone w E1.12 (LLM-08, CALC-11):
- **Ocena rzutu** osobnym wywołaniem `claude -p` z narzędziem `Read` (jedyny plik w katalogu tymczasowym) i własnym schematem (`llm/floorplan.py`); usługa `services/floorplan.py` (URL z migawki, pamięć podręczna obrazków, zapis `property.split_*`). Krok CLI po analizie treści, przełącznik `--floorplan/--no-floorplan` przekazywany przez zadania WWW.

Zasady wprowadzone w E1.11 (GEO-03, WEB-16):
- **Lokalizacja z mapy** = nadpisania `lat`+`lon` (`services/location.py`), przeliczenie jednej nieruchomości; kolumny geokodowania zostają, więc przywrócenie nie wymaga sieci. Znacznik przeciągalny tylko w trybie edycji; zapis zwykłym formularzem (działa bez JS), API zwraca nowe dane mapy.

Zasady wprowadzone w E1.16 (SCAN-11, WEB-20, WEB-21):
- **Statystyka skanu jako migawka**: wiersz `scan_stat` na parę (profil, portal) zapisywany na końcu skanu (i przy przerwaniu); `job_run.summary["scan"]` zostaje zbiorczy (pola `ScanResult` z `metadata={"summary": False}` pomijane w podsumowaniu). Zmiany cen nie mają osobnej tabeli — lista to `price_history` ze znacznikiem `scan_at`.
- **Opcjonalne hooki wtyczki**: `sent_max_age_days(profile)` (okno wysłane do portalu) — skan zapisuje je w statystyce, a reguła „okno za długie” zaokrągla propozycję tym samym hookiem; brak hooka = portal nie dostaje okna.
- **Wnioski** to czyste funkcje na listach `Row` (testy bez bazy); dane z bazy (okazje tylko w portalu, ostatnia zmiana ceny) przekazywane jako argumenty.

Zasady wprowadzone w E1.15 (WEB-19):
- **Dwie warstwy dostępu z LAN**: adres nasłuchu (`127.0.0.1` domyślnie, `--lan` = jeden adres interfejsu LAN) i filtr adresu klienta w aplikacji (czysty middleware ASGI, działa przy każdym adresie nasłuchu, także w kontenerze). Zapora Windows tylko w profilu Prywatna (skrypt dla administratora).

## Docelowo — warstwy

```
┌───────────┐  ┌────────────────────┐  ┌──────────────┐
│ CLI       │  │ WWW (szablony)     │  │ REST /api/v1 │   ← interfejsy, bez logiki
└─────┬─────┘  └─────────┬──────────┘  └──────┬───────┘
      └──────────────────┼────────────────────┘
                 ┌───────▼────────┐
                 │ usługi         │  scan, analyze, match, calc, rcn, report, jobs, backup
                 └───────┬────────┘
     ┌──────────┬────────┼─────────┬────────────┬───────────┐
┌────▼────┐ ┌───▼───┐ ┌──▼───┐ ┌───▼─────┐ ┌────▼────┐ ┌────▼────┐
│ portale │ │ LLM   │ │ geo  │ │ RCN WFS │ │ SMTP    │ │ baza    │
│ wtyczki │ │ dost. │ │Nomin.│ │         │ │ Gmail   │ │ SQLite  │
└─────────┘ └───────┘ └──────┘ └─────────┘ └─────────┘ └─────────┘
```

Zasada (GEN-01): CLI, WWW i API wywołują te same funkcje usług. Integracje zewnętrzne są za interfejsami (wtyczki portali, dostawcy LLM), co pozwala testować bez sieci.

## Docelowo — przepływ `run`

1. **scan** — profile sprzedaży → `listing`/`property` (nowe: `analysis_state = pending`), historia cen, aktywność; profile najmu → `rental`.
2. **analyze** — dla oczekujących (limit 100): szczegóły ogłoszenia → LLM → geokodowanie.
3. **match + recalc** — dopasowanie najmu → mediana najmu → inwestycja, ROI, kredyt → rabat vs oferty i vs RCN → dwa wskaźniki okazji.
4. **report** — okazje na górze, sekcje z plików kryteriów, błędy.

`rcn-sync` działa niezależnie (co miesiąc), po nim `recalc --all`.

## Wdrożenie

- Rozwój: Windows 11, `uv run realestate …`, Harmonogram zadań.
- Docelowo: Docker Compose na serwerze Linux w LAN, bez logowania; cron; wolumeny: baza, kopie, profil przeglądarki, konfiguracja.
