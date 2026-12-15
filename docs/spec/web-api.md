---
type: spec
title: CLI, strona WWW, REST API, zadania w tle
area: CLI, WEB, API, JOB
updated: 2026-12-15
---

# CLI

### CLI-01 — Komendy
| Komenda | Działanie |
|---|---|
| `scan [--profile NAME]` | skan sprzedaży i najmu wg profili |
| `analyze [--property ID] [--force]` | analiza LLM + geokodowanie: kolejka + okno czasowe (`--since`, `--since-hours`, `--queue-only`, `--include-analyzed`, `--all-pending`; LLM-06) |
| `recalc [--property ID \| --all]` | przeliczenie opłacalności (bez opcji = `--all`) |
| `rcn-sync [--file PATH]` | synchronizacja RCN (E2) |
| `report [--criteria FILE...] [--dry-run]` | raport e-mail (E2); `--dry-run` zapisuje HTML do pliku |
| `run` | całość: scan → analyze → recalc → report (kroki wykonują się mimo błędów poprzednich) |
| `serve` | strona WWW + API |
| `db upgrade` | migracje bazy (w transakcji; przerwana nie zostawia zmian) |
| `db refresh-details` | uzupełnienie ogrzewania i stanu wykończenia z migawek ogłoszeń (bez sieci) + przeliczenie |
| `browser-login [--portal NAME]` | widoczna przeglądarka z trwałym profilem (SCAN-09) |
| `backup` | kopia bazy (OPS-03) |
| `db upgrade` | migracje |

Kod wyjścia ≠ 0 przy błędzie; komendy działają bez interakcji (nadają się do crona).
- Etap: E1.1 (szkielet), kolejne komendy w swoich etapach · Status: in-progress (szkielet: E1.1; działają config check, db upgrade, backup; E1.2: scan (sprzedaż), browser-login; E1.3: scan (najem, lokalizacja ofert najmu); E1.4: analyze; E1.5: recalc, run bez raportu; scan i analyze przeliczają zmienione nieruchomości; E1.6: serve; E1.7: wszystkie przebiegi zapisują `job_run` pod blokadą, opcje globalne `--trigger cli|cron|web` i `--job-id`)

# Strona WWW

Strona renderowana po stronie serwera (FastAPI + szablony Jinja2, interakcje htmx bez CDN), korzysta z tej samej warstwy usług co API. Dostępna w sieci lokalnej, **bez logowania** ([decyzja 0004](../decisions/0004-lan-bez-logowania.md)); domyślnie nasłuch tylko na `127.0.0.1`, LAN przez `web.host` ([decyzja 0008](../decisions/0008-adres-nasluchu-serwera.md)).

### WEB-01 — Lista nieruchomości
Kolumny: adres (link do oryginalnego ogłoszenia), metraż, cena, koszt remontu, koszt pośrednika, PCC, cena końcowa/m² (inwestycja/metraż), całkowity koszt zakupu (inwestycja), roczny dochód z najmu (netto), ROI, cash-on-cash, rabat (RCN/oferty), flagi: nowa, okazja, obniżka, mało danych, założenie, kandydat do scalenia (kolor grupy), status.
- Etap: E1.6 · Status: done (2026-12-14; kolumna/flaga „kandydat do scalenia” — E3, rabat RCN — E2; „obniżka” = ostatnia zmiana ceny to spadek w ciągu `ui.price_drop_days`)

### WEB-02 — Filtry, sortowanie, zapisane kryteria
Filtrowanie po: profilu, dzielnicy, rynku (pierwotny / wtórny — nieznany liczony jako wtórny, jak w CALC-01), ogrzewaniu (DATA-09), cenie, cenie/m², metrażu, pokojach, ROI, rabacie, statusie, flagach, dacie pojawienia się, aktywności. Sortowanie po dowolnej kolumnie. Ostatnie kryteria są zapamiętywane. Kryteria można zapisać do pliku zewnętrznego (YAML, katalog `criteria/`) i wczytać; te same pliki definiują sekcje raportu (REP-02).
- Akceptacja: zapisany plik kryteriów wczytany ponownie daje tę samą listę.
- Etap: E1.6, E1.8.1 (rynek) · Status: done (2026-12-15; filtr „profil” = bieżące kryteria profilu na wartościach efektywnych; ostatnie kryteria w `criteria/.last.yaml`; plik: `name`, `filters`, `sort`, `order`)

### WEB-03 — Statusy
Zmiana statusu (`new/watched/contact/rejected`) i notatek bezpośrednio z listy i ze szczegółów.
- Etap: E1.6 · Status: done (2026-12-14; z listy — htmx; ze szczegółów — E1.7)

### WEB-04 — Szczegóły nieruchomości
Wszystkie dane z WEB-01, rozbicie kosztów i przychodu (ze wzorami — WEB-13), scenariusz kredytowy, próba ofert do rabatu (CALC-09), przycisk „Pokaż na mapie OSM” (WEB-12), wszystkie ogłoszenia nieruchomości (portal, link, historia cen, biuro/agent, telefon), powiązane oferty najmu (ID, link, adres, cena, czynsz, odległość, status wykluczenia), porównanie RCN (E2), kandydaci do scalenia (E3), surowy wynik LLM.
- Etap: E1.7 · Status: done (2026-12-15; porównanie RCN — E2, kandydaci do scalenia — E3, telefony — E3)

### WEB-05 — Edycja i przeliczenie
Edycja każdego pola wejściowego analizy (jako nadpisanie, DATA-02), wykluczanie/ignorowanie/dodawanie ofert najmu (RENT-05), przycisk „przelicz” (pojedyncza) i „wymuś ponowną analizę LLM”. Wynik przeliczenia widoczny od razu.
- Akceptacja: zmiana stanu remontu na ekranie zmienia ROI po przeliczeniu.
- Etap: E1.7 · Status: done (2026-12-15; puste pole = wartość ze skanu/LLM, zmiana adresu → geokodowanie, wpisane współrzędne = lokalizacja ręczna; „wymuś analizę” = zadanie w tle)

### WEB-06 — Scalanie
Grupy kandydatów oznaczone kolorem z powodami; akcje: „scal”, „to nie duplikat”, „rozdziel” (dla scalonej nieruchomości).
- Etap: E3 · Status: planned

### WEB-07 — Uruchamianie zadań
Panel zadań: uruchomienie `scan`, `analyze`, `recalc --all`, `rcn-sync`, `report`, `run`; podgląd postępu i logu bieżącego przebiegu; historia przebiegów z błędami.
- Etap: E1.7 · Status: done (2026-12-15; `rcn-sync` i `report` — przyciski nieaktywne do E2; zadanie = osobny proces CLI `--job-id`)

### WEB-11 — Zaznaczanie ofert do analizy LLM
Na liście nieruchomości: pole wyboru przy każdej pozycji, akcje „dodaj zaznaczone”, „dodaj całą stronę”, „dodaj wszystkie wyniki wyszukiwania” do kolejki analizy LLM (z opcją „także już przeanalizowane”), „usuń zaznaczone z kolejki”, „analizuj kolejkę teraz”; flaga i filtr „w kolejce LLM”. API: `GET|POST|DELETE /api/v1/llm-queue`. Reguły: LLM-06.
- Etap: E1.7.3 · Status: done (2026-12-15; komunikat po akcji — jednorazowe ciasteczko, bo parametry listy to wyłącznie kryteria)

### WEB-12 — Mapa i oferty najmu z mapy
Na szczegółach: „Pokaż na mapie OSM” — openstreetmap.org z pinezką w nowej karcie; przy „Oferty najmu” przycisk „Dodaj oferty najmu z mapy” — strona z mapą (Leaflet) wyśrodkowaną na mieszkaniu, okręgami 1, 2, 3 km i maksymalnym `rental_match.map_radius_m` (4000 m), warstwą komunikacji miejskiej (ÖPNVKarte) i OSM do wyboru, wszystkimi ofertami najmu liczącymi się do średniej (RENT-02) w promieniu maksymalnym z lokalizacją `building`/`street` (kolor wg stanu: w porównaniu / wykluczona / pasuje metrażem i pokojami / nie pasuje). Dodawanie do porównania i usuwanie z dymka oferty, wiersza tabeli i zaznaczonych hurtem (RENT-05); po zmianie odświeżone stany, mediana najmu i ROI. Bez lokalizacji przyciski nieaktywne. API: `GET /api/v1/properties/{id}/rental-map`, `POST .../rentals/link`, `DELETE .../rentals/{rental_id}`.
- Akceptacja: dodanie oferty z mapy zmienia medianę najmu i ROI; oferty poza promieniem i z lokalizacją tylko do dzielnicy nie są pokazywane.
- Etap: E1.8 · Status: done (2026-12-15; kafelki ładuje przeglądarka z internetu — decyzja 0009; oferty z lokalizacją do dzielnicy tylko policzone)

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
- Etap: E1.6–E1.7 (bieżąco), E5 (kompletność pod Androida) · Status: in-progress (E1.6–E1.7: każda akcja strony ma endpoint — test `test_every_page_action_has_api_endpoint`; kompletność pod Androida — E5)

### API-02 — Gotowość na uwierzytelnienie
Bez logowania teraz; API zaprojektowane tak, by dało się dodać token (middleware) bez zmian w endpointach. Dostęp spoza domu (VPN, np. Tailscale + token) — wymaganie przyszłe.
- Etap: E5 · Status: planned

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
