---
type: spec
title: CLI, strona WWW, REST API, zadania w tle
area: CLI, WEB, API, JOB
updated: 2026-12-17
---

# CLI

### CLI-01 — Komendy
| Komenda | Działanie |
|---|---|
| `scan [--profile NAME]` | skan sprzedaży i najmu wg profili |
| `analyze [--property ID] [--force]` | analiza LLM + geokodowanie: kolejka + okno czasowe (`--since`, `--since-hours`, `--queue-only`, `--include-analyzed`, `--all-pending`; LLM-06) |
| `recalc [--property ID \| --all]` | przeliczenie opłacalności (bez opcji = `--all`) |
| `rcn-sync [--file PATH] [--teryt KOD...] [--no-geocode]` | synchronizacja RCN (WFS lub GeoPackage) + przeliczenie wszystkich (E2) |
| `report [--criteria FILE...] [--dry-run]` | raport e-mail (E4); `--dry-run` zapisuje HTML do pliku |
| `run` | całość: scan → analyze → recalc → report (kroki wykonują się mimo błędów poprzednich) |
| `serve` | strona WWW + API |
| `db upgrade` | migracje bazy (w transakcji; przerwana nie zostawia zmian) |
| `db refresh-details` | uzupełnienie ogrzewania i stanu wykończenia z migawek ogłoszeń (bez sieci) + przeliczenie |
| `browser-login [--portal NAME]` | widoczna przeglądarka z trwałym profilem (SCAN-09) |
| `backup` | kopia bazy (OPS-03) |
| `db upgrade` | migracje |

Kod wyjścia ≠ 0 przy błędzie; komendy działają bez interakcji (nadają się do crona).
- Etap: E1.1 (szkielet), kolejne komendy w swoich etapach · Status: in-progress (szkielet: E1.1; działają config check, db upgrade, backup; E1.2: scan (sprzedaż), browser-login; E1.3: scan (najem, lokalizacja ofert najmu); E1.4: analyze; E1.5: recalc, run bez raportu; scan i analyze przeliczają zmienione nieruchomości; E1.6: serve; E1.7: wszystkie przebiegi zapisują `job_run` pod blokadą, opcje globalne `--trigger cli|cron|web` i `--job-id`; E2: rcn-sync)

# Strona WWW

Strona renderowana po stronie serwera (FastAPI + szablony Jinja2, interakcje htmx bez CDN), korzysta z tej samej warstwy usług co API. Dostępna w sieci lokalnej, **bez logowania** ([decyzja 0004](../decisions/0004-lan-bez-logowania.md)); domyślnie nasłuch tylko na `127.0.0.1`, LAN przez `web.host` ([decyzja 0008](../decisions/0008-adres-nasluchu-serwera.md)).

### WEB-01 — Lista nieruchomości
Kolumny: adres (link do oryginalnego ogłoszenia), metraż, cena, koszt remontu, koszt pośrednika, PCC, cena końcowa/m² (inwestycja/metraż), całkowity koszt zakupu (inwestycja), roczny dochód z najmu (netto), ROI, cash-on-cash, rabat vs oferty, rabat vs RCN, flagi: nowa, okazja (ze źródłem: oferty / RCN / oba — CALC-07), obniżka, mało danych, założenie, kandydat do scalenia (kolor grupy), podział? (CALC-11), status.
- Etap: E1.6, E2 (rabat RCN, źródło okazji) · Status: done (2026-12-16 — E2: kolumny „Rabat (oferty)”, „Rabat RCN”, flaga okazji ze źródłem; flaga „kandydat do scalenia” w kolorze grupy i filtr — E3.1 (2026-12-16); „obniżka” = ostatnia zmiana ceny to spadek w ciągu `ui.price_drop_days`)

### WEB-02 — Filtry, sortowanie, zapisane kryteria
Filtrowanie po: profilu, dzielnicy, rynku (pierwotny / wtórny — nieznany liczony jako wtórny, jak w CALC-01), ogrzewaniu (DATA-09), udziale (całość / udział, DATA-10), licytacji (DATA-11), potencjale podziału z rzutu (CALC-11), cenie, cenie/m², metrażu, pokojach, ROI, rabacie vs oferty, rabacie vs RCN, źródle okazji (oferty / RCN), statusie, flagach, dacie pojawienia się, aktywności. Sortowanie po dowolnej kolumnie, do trzech poziomów: drugi i trzeci poziom (każdy z własnym kierunkiem) porządkują oferty o równych wartościach poziomu wyższego; wartości puste na każdym poziomie na końcu. Ostatnie kryteria są zapamiętywane. Kryteria można zapisać do pliku zewnętrznego (YAML, katalog `criteria/`) i wczytać; te same pliki definiują sekcje raportu (REP-02).
- Akceptacja: zapisany plik kryteriów wczytany ponownie daje tę samą listę; sortowanie np. po statusie, a następnie po cenie, daje oferty pogrupowane po statusie i w każdej grupie uporządkowane po cenie.
- Etap: E1.6, E1.8.1 (rynek), E1.9 (udział, licytacja), E2 (rabat RCN, źródło okazji) · Status: done (2026-12-15; filtr „profil” = bieżące kryteria profilu na wartościach efektywnych; ostatnie kryteria w `criteria/.last.yaml`; plik: `name`, `filters`, `sort`, `order`; 2026-12-17: poziomy 2 i 3 — `sort2`/`order2`, `sort3`/`order3` w adresie, API i pliku kryteriów, wybór w formularzu „Sortuj po / następnie po”, klik w nagłówek zmienia poziom 1)

### WEB-03 — Statusy
Zmiana statusu (`new/watched/contact/rejected`) i notatek bezpośrednio z listy i ze szczegółów.
- Etap: E1.6 · Status: done (2026-12-14; z listy — htmx; ze szczegółów — E1.7)

### WEB-04 — Szczegóły nieruchomości
Wszystkie dane z WEB-01, rozbicie kosztów i przychodu (ze wzorami — WEB-13), scenariusz kredytowy, próba ofert do rabatu (CALC-09), przycisk mapy okolicy (WEB-14), liczba ofert przy medianie najmu jako link do sekcji ofert najmu, wszystkie ogłoszenia nieruchomości (portal, link, historia cen, biuro/agent, telefon, data dodania — szacowana oznaczona „≈”, SCAN-02), powiązane oferty najmu (ID, link, adres, cena, czynsz, odległość, status wykluczenia), porównanie RCN z transakcjami i edycją próby (RCN-04, RCN-05), kandydaci do scalenia (E3.1), surowy wynik LLM.
- Etap: E1.7 · Status: done (2026-12-15; porównanie RCN — E2 (sekcja `_rcn.html`, 2026-12-16), kandydaci do scalenia i telefony z edycją — E3.1, 2026-12-16; data dodania ogłoszenia — E3.2, 2026-12-17)

### WEB-05 — Edycja i przeliczenie
Edycja każdego pola wejściowego analizy (jako nadpisanie, DATA-02) — kolumny: pole | wartość bieżąca (przy nadpisaniu także ze skanu/LLM) | pole edycji wypełnione wartością bieżącą; zapis zmienia tylko pola różne od bieżących, wpisanie wartości ze skanu/LLM lub puste pole przywraca automat; wykluczanie/ignorowanie/dodawanie ofert najmu (RENT-05), przycisk „przelicz” (pojedyncza) i „wymuś ponowną analizę LLM”. Wynik przeliczenia widoczny od razu.
- Akceptacja: zmiana stanu remontu na ekranie zmienia ROI po przeliczeniu.
- Etap: E1.7, E1.9 (układ, wartości startowe) · Status: done (2026-12-15; puste pole = wartość ze skanu/LLM, zmiana adresu → geokodowanie, wpisane współrzędne = lokalizacja ręczna; „wymuś analizę” = zadanie w tle)

### WEB-06 — Scalanie
Na szczegółach (sekcja „Kandydaci do scalenia” pod ogłoszeniami): kandydaci z kolorem grupy, powodami i porównaniem (metraż, cena, pokoje, piętro, odległość, biuro/telefon); akcje: „scal tutaj” (bieżąca nieruchomość docelowa), „scal tam”, „to nie duplikat”; dla nieruchomości scalonej — informacja i „rozdziel”. Na liście flaga „kandydat do scalenia” w kolorze grupy (WEB-01); nieruchomości scalone są ukryte. API: `/api/v1/properties/{id}/merge-candidates`, `/api/v1/merge-candidates/{id}/merge|dismiss`, `/api/v1/properties/{id}/split`, `/api/v1/merge-candidates/find`, `/api/v1/listings/{id}/phone`.
- Etap: E3.1 · Status: done (2026-12-16; sekcja ładowana przez htmx z `/properties/{id}/merge`, bez JS — link; „przywróć” dla par odrzuconych)

### WEB-07 — Uruchamianie zadań
Panel zadań: uruchomienie `scan`, `analyze`, `recalc --all`, `rcn-sync`, `report`, `run`; podgląd postępu i logu bieżącego przebiegu; historia przebiegów z błędami.
- Etap: E1.7 · Status: done (2026-12-15; przycisk „Synchronizacja RCN” od E2; nieaktywny `report` do E4; zadanie = osobny proces CLI `--job-id`)

### WEB-11 — Zaznaczanie ofert do analizy LLM
Na liście nieruchomości: pole wyboru przy każdej pozycji, akcje „dodaj zaznaczone”, „dodaj całą stronę”, „dodaj wszystkie wyniki wyszukiwania” do kolejki analizy LLM (z opcją „także już przeanalizowane”), „usuń zaznaczone z kolejki”, „analizuj kolejkę teraz”; flaga i filtr „w kolejce LLM”. API: `GET|POST|DELETE /api/v1/llm-queue`. Reguły: LLM-06.
- Etap: E1.7.3 · Status: done (2026-12-15; komunikat po akcji — jednorazowe ciasteczko, bo parametry listy to wyłącznie kryteria)

### WEB-12 — Mapa i oferty najmu z mapy
Na szczegółach: mapa okolicy (WEB-14; od E1.9 zamiast samego linku do openstreetmap.org, który zostaje jako „otwórz w OSM”); przy „Oferty najmu” przycisk „Dodaj oferty najmu z mapy” — strona z mapą (Leaflet) wyśrodkowaną na mieszkaniu, okręgami 1, 2, 3 km i maksymalnym `rental_match.map_radius_m` (4000 m), warstwą komunikacji miejskiej (ÖPNVKarte) i OSM do wyboru, wszystkimi ofertami najmu liczącymi się do średniej (RENT-02) w promieniu maksymalnym z lokalizacją `building`/`street` (kolor wg stanu: w porównaniu / wykluczona / pasuje metrażem i pokojami / nie pasuje). Dodawanie do porównania i usuwanie z dymka oferty, wiersza tabeli i zaznaczonych hurtem (RENT-05); po zmianie odświeżone stany, mediana najmu i ROI. Bez lokalizacji przyciski nieaktywne. API: `GET /api/v1/properties/{id}/rental-map`, `POST .../rentals/link`, `DELETE .../rentals/{rental_id}`.
- Akceptacja: dodanie oferty z mapy zmienia medianę najmu i ROI; oferty poza promieniem i z lokalizacją tylko do dzielnicy nie są pokazywane.
Przyciski map (wszystkie strony) wyróżnione kolorem i ikoną mapy. Wybór punktu na mapie lub dodanie/usunięcie oferty nie przewija strony (E1.9).
- Etap: E1.8, E1.9 (przyciski, przewijanie) · Status: done (2026-12-15; kafelki ładuje przeglądarka z internetu — decyzja 0009; oferty z lokalizacją do dzielnicy tylko policzone)

### WEB-14 — Mapa okolicy
„Pokaż na mapie” na szczegółach otwiera stronę mapy okolicy: mieszkanie, okręgi 500 m i 1 km, warstwa komunikacji miejskiej (ÖPNVKarte), punkty w promieniu `map.poi_radius_m` (1000 m) z OpenStreetMap (Overpass API, pobiera przeglądarka): przystanki (autobus, tramwaj, metro, kolej), sklepy, usługi (apteka, poczta, bank/bankomat, przychodnia/lekarz, fryzjer, gastronomia, przedszkole/szkoła, paczkomat…), z licznikami. Te same warstwy (wyłączone) na mapach najmu i próby. Link „otwórz w OSM”. API: `GET /api/v1/properties/{id}/area-map`.
- Etap: E1.9 · Status: done (2026-12-15; bez internetu — komunikat „punkty niedostępne”; wynik Overpass w sessionStorage)

### WEB-15 — Próba rabatu z mapy
Przy sekcji „Oferty sprzedaży do rabatu” przycisk „Edytuj próbę z mapy”: mapa ofert sprzedaży (aktywne, z ceną i lokalizacją, bez udziałów) w promieniu `rental_match.map_radius_m` oraz wszystkie oferty próby; kolor wg stanu (w próbie / usunięta / ten sam rynek poza próbą / inny rynek), cena/m² w dymku i etykietach (po przybliżeniu); dodawanie do próby i usuwanie z dymka i tabeli (CALC-09) z odświeżeniem mediany i rabatu. API: `GET /api/v1/properties/{id}/sale-map` + `comparables`.
- Akceptacja: usunięcie oferty z mapy zmienia liczebność próby; oferta innego rynku dodana z mapy jest w próbie jako ręczna.
- Etap: E1.9 · Status: done (2026-12-15)

### WEB-13 — Wzory przy opłacalności
Przy liczbach w sekcji „Opłacalność” i „Kredyt” w nawiasie wzór z podstawionymi wartościami (np. „57,3 m² × 1 200 zł/m² — do odświeżenia”, „cena × 2 %”, „1 − 11 336 / mediana 15 859 zł/m²”). Wzory z wejść i migawki konfiguracji zapisanych w `analysis.inputs`, więc zgadzają się z wynikiem także po zmianie konfiguracji. Także w API szczegółów (`analysis.formulas`).
- Etap: E1.8 · Status: done (2026-12-15)

### WEB-08 — Zatrzymanie zadania
Trwający przebieg można zatrzymać ze strony (panel zadań, podgląd przebiegu) i przez API — szczegóły w JOB-03.
- Etap: E1.7.1 · Status: done (2026-12-15; przyciski „Zatrzymaj”, „Zatrzymaj i wycofaj”, „Wymuś zakończenie”)

### WEB-09 — Statystyki bazy
Zakładka „Statystyki”: **stan bazy** — „w spoczynku” albo „aktualizowana” (trwający przebieg zadania: rodzaj, postęp, start; ostatni zapis do bazy), wielkość bazy sprzedaży (nieruchomości, ogłoszenia, aktywne, kolejki szczegółów i analizy LLM, przeanalizowane, okazje, bez lokalizacji), wielkość bazy najmu (oferty, aktywne, liczące się do średniej, wg precyzji lokalizacji, kolejka lokalizacji, ignorowane), przyrosty (nowe w 24 h / 7 dni, zmiany cen), przekrój wg dzielnic (liczba ofert, mediana ceny/m², mediana najmu, mediana ROI), ostatnie przebiegi każdego rodzaju, rozmiar plików (baza, snapshoty). Stan odświeżany automatycznie. API: `GET /api/v1/stats`.
- Etap: E1.7.2 · Status: done (2026-12-15; „aktualizowana” = trwający przebieg z żywym procesem; liczby przeliczane przy odświeżeniu strony, stan co 5 s)

### WEB-10 — Ciemny motyw
Strona w ciemnym motywie (dark mode) — kolory tła, tekstu, tabel, flag i formularzy dobrane do ciemnego tła, czytelny kontrast.
- Etap: E1.7.2 · Status: done (2026-12-15; ciemny zamiast jasnego, bez przełącznika; kontrast ≥ 4,5:1)

# REST API

### API-01 — `/api/v1`
REST JSON pod `/api/v1` z automatyczną dokumentacją OpenAPI. Obejmuje wszystkie operacje strony WWW: lista z filtrami, szczegóły, edycja/nadpisania, statusy, wykluczenia najmu, przeliczanie, zadania, kryteria, scalanie.
- Akceptacja: test — każda akcja WEB ma endpoint API.
- Etap: E1.6–E1.7 (bieżąco), E6 (kompletność pod Androida) · Status: in-progress (E1.6–E1.7: każda akcja strony ma endpoint — test `test_every_page_action_has_api_endpoint`; E3.1: scalanie i telefony — test `test_every_merge_page_action_has_api_endpoint`; kompletność pod Androida — E6)

### API-02 — Gotowość na uwierzytelnienie
Bez logowania teraz; API zaprojektowane tak, by dało się dodać token (middleware) bez zmian w endpointach. Dostęp spoza domu (VPN, np. Tailscale + token) — wymaganie przyszłe.
- Etap: E6 · Status: planned

# Zadania w tle

### JOB-01 — Wykonanie w tle
Zadanie uruchomione z WWW wykonuje się w tle; strona nie czeka. Każdy przebieg zapisuje `job_run` (wyzwalacz, czas, postęp, log, błędy).
- Etap: E1.7 · Status: done (2026-12-15; także CLI i cron — `--trigger`; log przebiegu z maskowaniem sekretów, wynik w `job_run.summary`)

### JOB-02 — Blokada
Blokada w bazie (`job_lock`) nie pozwala uruchomić drugiego przebiegu tego samego rodzaju (oraz `run` równolegle ze składowymi). Dotyczy CLI, crona i WWW. Blokada osierocona (proces nie żyje, przekroczony limit czasu) jest zwalniana.
- Akceptacja: test — druga próba `scan` w trakcie trwającego kończy się komunikatem „zadanie już trwa”.
- Etap: E1.7 · Status: done (2026-12-15; martwy proces wykrywany po PID, limit `jobs.lock_timeout_h`; CLI kod 1, API 409)

### JOB-03 — Anulowanie i wycofanie przebiegu
Trwający przebieg (`scan`, `analyze`, `recalc`, `run`) można zatrzymać na dwa sposoby:
- **Zatrzymaj** — przebieg kończy się w najbliższym bezpiecznym punkcie (po stronie wyników, ogłoszeniu, ofercie, analizie nieruchomości), stan `cancelled`, blokada zwolniona; zapisane dotąd dane zostają (kolejny przebieg kontynuuje).
- **Zatrzymaj i wycofaj** (`scan`, `analyze`, `run`) — dodatkowo usuwa rekordy **utworzone** przez przebieg: nowe ogłoszenia z historią cen i snapshotami, nowe nieruchomości (z analizami i wynikami LLM), nowe oferty najmu (nieruchomości, z którymi były powiązane, są przeliczane); nieruchomości przeanalizowane w przebiegu wracają do kolejki analizy (wyniki LLM i analizy usunięte). Zmian w istniejących rekordach (data ostatniego widzenia, nowa cena, uzupełnione dane ogłoszenia) nie cofa się. Dla `recalc` wycofanie jest niedostępne (poprzednie analizy nie są przechowywane).
Gdy proces nie żyje — anulowanie i wycofanie wykonuje od razu strona/API. „Wymuś” kończy proces (z procesami potomnymi) bez czekania na bezpieczny punkt.
Żądanie zgłoszone po ostatnim punkcie kontrolnym też jest honorowane: zakończenie przebiegu jest atomowe („tylko jeśli nie zgłoszono zatrzymania”), inaczej przebieg kończy się jako anulowany (z wycofaniem, jeśli zażądano). API: `POST /api/v1/jobs/{id}/cancel` `{rollback, force}` — 404 brak, 409 już zakończony, 422 wycofanie niedostępne.
- Akceptacja: test — żądanie zatrzymania przerywa skan po bieżącej stronie, stan `cancelled`, blokada zwolniona; wycofanie usuwa nowe ogłoszenia/nieruchomości/oferty najmu przebiegu, a rekordy sprzed przebiegu zostają.
- Etap: E1.7.1 · Status: done (2026-12-15)

### WEB-16 — Zmiana lokalizacji na mapie
Przycisk na szczegółach: „Pokaż lokalizację lub zmień na mapie”; mapa z przeciągalnym znacznikiem, „Zapisz lokalizację”, „Przywróć z geokodowania” (GEO-03). API dla każdej akcji.
- Mapa okolicy (`/properties/{id}/map`): „Zmień lokalizację” włącza przeciąganie znacznika (i przeniesienie kliknięciem), pola szer./dł. pokazują nową pozycję, „Zapisz lokalizację” / „Anuluj”. Bez JS — formularz ze współrzędnymi. Przycisk na szczegółach aktywny także bez lokalizacji.
- Strony: `POST /properties/{id}/location` (lat, lon), `POST /properties/{id}/location/restore`; API: `PUT /api/v1/properties/{id}/location` `{lat, lon}`, `DELETE …/location` — odpowiedź = dane mapy okolicy (z `location`: `located`, `manual`, `geocoded`).
- Etap: E1.11 · Status: done (2026-12-16)

### WEB-17 — Przychód z najmu: całe mieszkanie i po podziale
Dla mieszkań z RENT-06 sekcja przychodu z najmu w dwóch kolumnach: „całe mieszkanie” (jak dotąd) i „po podziale (2 × …)” z kosztem adaptacji i ROI (CALC-12); pod nią próba najmu wariantu podziału z edycją jak dla całego mieszkania (tabela, „edytuj z mapy”).
- Szczegóły: tabela „całe mieszkanie | po podziale na dwa” (najem, adaptacja z edycją, inwestycja, netto, ROI, „mało danych” przy próbie < `rental_match.min_samples`), sekcja `_split_rent.html` z próbą (wyklucz/przywróć, dodanie po linku), mapa `/properties/{id}/rentals/map?variant=split`. Lista: kolumna „ROI podział”, sortowanie `roi_split`, filtr `roi_split_min/max`. API: `?variant=split` przy `rental-map`, `rentals/link`, `DELETE`/`PATCH …/rentals/{id}`, `POST …/rentals`; szczegóły — `split_rentals`.
- Etap: E1.13 · Status: done (2026-12-17)

### WEB-18 — Edycja kosztu remontu i umeblowania
W sekcji kosztów na szczegółach pola edycji kwot remontu i umeblowania z wartością bieżącą i „przywróć wyliczenie” (CALC-10); API.
- Bez nadpisania pole zawiera wyliczoną kwotę (pełne złote); wysłanie jej bez zmian nie tworzy nadpisania. Zapis przez `POST /properties/{id}/edit` (pola `renovation_cost`, `furnishing_cost`); API: `PUT`/`DELETE /api/v1/properties/{id}/overrides/{renovation_cost|furnishing_cost}` lub `PATCH …/overrides`. W odpowiedzi szczegółów oba pola są na liście `fields`.
- Etap: E1.14 · Status: done (2026-12-16)

### WEB-19 — Dostęp z sieci lokalnej do testów
`serve --lan` (lub `web.host: lan`) nasłuchuje na adresie IP interfejsu LAN i wypisuje adresy do otwarcia z innych urządzeń; ostrzeżenie przy profilu sieci „Publiczna”. Filtr adresów klientów `web.allowed_networks` (domyślnie loopback i sieci prywatne) — inne dostają 403 (decyzja 0004). Skrypty Windows do reguły zapory tylko w profilu prywatnym i lokalnej podsieci (decyzja 0008).
- Klient, którego adres nie jest adresem IP (gniazdo uniksowe, klient testowy), jest przepuszczany — uvicorn przy TCP zawsze podaje IP. Adresy IPv4 zapisane jako IPv6 (`::ffff:a.b.c.d`) sprawdzane jako IPv4.
- Wybór adresu LAN: adres lokalny trasy do sieci prywatnej (gniazdo UDP bez wysyłania) i adresy nazwy hosta; pomijane loopback, link-local, 100.64.0.0/10 (VPN typu Tailscale); preferowane 192.168.x. Zły wybór (VPN) — `--host` jawnie.
- Etap: E1.15 · Status: done

### WEB-20 — Statystyki skanów per portal i wnioski
`/stats/scans` (link z „Statystyk” — nagłówek i sekcja „Ostatnie przebiegi”): tabela przebiegów skanu (data, wyzwalacz, stan, wycofany, czas) z wierszami per portal i profil — czas (wyniki / szczegóły), strony pobrane / zgłoszone i znacznik limitu, s/stronę, N F D S W P z udziałami % w N, podpowiedzi z rozbiciem D1/D2, S1/S2/S?, K, znaczniki wniosków i błędów; legenda. Filtry: portal, typ (sprzedaż/najem), ostatnie 30 dni / wszystkie. Przebiegi sprzed E1.16: jeden wiersz „wszystkie portale (dane zbiorcze)” z `job_run.summary["scan"]`, bez wniosków.
- Panel wniosków (`services/scan_stats.py`, ostatnie `scan_stats.lookback_runs` skanów każdej pary bez przebiegów trwających, anulowanych i wycofanych; progi w `scan_stats:`): 1) okno za krótkie (przerwa od poprzedniego udanego skanu > okno; nowe na brzegu okna), 2) okno za długie (D/(N-F) ≥ próg we wszystkich skanach i typowa przerwa < okno/2; propozycja ≈ 2 × przerwa z zaokrągleniem z hooka wtyczki `sent_max_age_days`, oszczędność czasu; profil bez okna — ile stron to tylko znane), 3) wynik obcięty limitem stron, 4) portal nic nie wnosi (W = 0 przez `no_new_runs` skanów sprzedaży albo S/(S+W) ≥ próg; okazje tylko w tym portalu), 5) filtr portalu nieskuteczny (F/N ≥ próg; portal z `local_filters_only` — Adresowo — informacja z dopiskiem „portal nie przyjmuje filtrów w adresie”, bez rady o przeniesieniu filtrów; okno wysłane do portalu szersze niż profilowe), 6) brak zmian cen przez `no_price_change_runs` skanów przy D1 ≥ `min_known_for_price_check`, 7) udział portalu w czasie vs w nowych, 8) blokada albo błędy w ≥ 2 skanach, 9) bilans się nie zgadza. Każdy wniosek: poziom (ostrzeżenie / informacja), tekst, liczby, propozycja zmiany w `config.yaml`.
- API: `GET /api/v1/stats/scans?portal=&transaction=&days=` (`days=0` — wszystkie; przebiegi, wiersze, wnioski, progi).
- Etap: E1.16 · Status: done (2026-12-17)

### WEB-21 — Lista zmian cen ze skanu
Liczba P (sprzedaż) to link do `/stats/scans/{id}/price-changes`: nieruchomość (link), dzielnica, portal, cena przed i po, różnica zł i %, zł/m² po. Źródło: `price_history` z `observed_at` = znacznik skanu, portal wiersza, bez pierwszej ceny nowych ogłoszeń; cena przed — poprzedni wpis historii. Lista jest wspólna dla profili z tym samym portalem. Najem nie ma historii czynszów — tylko liczba. API: `GET /api/v1/stats/scans/{id}/price-changes` (404 dla nieistniejącego ID).
- Etap: E1.16 · Status: done (2026-12-17)

### WEB-22 — Parametry kredytu
Sekcja „Kredyt” strony oferty (zgłoszenie użytkownika 2026-12-17):
- **Parametry tej oferty**: wkład własny %, oprocentowanie %, okres (lata), prowizja banku % — pola z wartością bieżącą; zapis = nadpisanie nieruchomości (WEB-05) i przeliczenie tej oferty; wpisanie wartości domyślnej albo „Przywróć domyślne” usuwa nadpisanie. Zakresy: wkład 0–100, oprocentowanie 0–30, okres 1–50 (całkowity), prowizja 0–10.
- **Domyślne dla wszystkich ofert** (zwijane): te same cztery parametry z `loan.*`; zapis do pliku konfiguracji (tekstowo, komentarze zostają; po zapisie kontrolne wczytanie, błąd → przywrócenie) i zadanie „Przelicz wszystko” (`recalc --all`); gdy zadanie nie może wystartować — parametry zapisane, komunikat. Oferty z nadpisaniem zachowują swoje wartości.
- API: `PATCH /api/v1/properties/{id}/overrides` z polami `loan_*`; `GET /api/v1/settings/loan`; `PUT /api/v1/settings/loan` (pominięte pole — bez zmian; odpowiedź: parametry, przebieg recalc albo powód braku). Strona: `POST /settings/loan`.
- Akceptacja: testy — zmiana wkładu oferty przelicza kredyt i wzór pokazuje „(ręcznie)”; wartość domyślna usuwa nadpisanie; zapis domyślnych zmienia plik i uruchamia recalc; niepoprawna wartość nie zmienia pliku.
- Etap: poprawka po E3.3 (2026-12-17) · Status: done (2026-12-17)
