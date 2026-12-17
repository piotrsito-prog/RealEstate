---
type: spec
title: Skanowanie portali
area: SCAN
updated: 2026-12-17
---

# Skanowanie portali

Portale: **Otodom** (E1 — sprzedaż i najem), **OLX** (E3.1), kolejne jako wtyczki wg [planu E3](../plans/E3.md): Adresowo.pl (E3.2), Oferty.net (E3.3), refaktoryzacja wtyczek (E3.4), Gratka.pl (E3.5), Morizon (E3.6), Nieruchomosci-online.pl (E3.7), Domiporta.pl (E3.8), RynekPierwotny.pl (E3.9). Wiedza o portalach: [otodom.md](../knowledge/otodom.md), [olx.md](../knowledge/olx.md).

### SCAN-01 — Interfejs wtyczki portalu
Każdy portal to wtyczka o wspólnym interfejsie (`realestate.portals.base.Portal`): `search_urls(profile) -> list[str]`, `page_url(url, page)`, `parse_search(html) -> SearchPage[ListingSummary]`, `parse_detail(html) -> ListingDetail` oraz `page_marker` (znacznik strony z danymi). Wtyczka nie pobiera stron sama — robi to wspólny `Fetcher` (opóźnienia, ponowienia, blokady, Playwright), więc parsowanie testujemy na zapisanych stronach. Opcjonalnie `fetch_phone(listing, fetcher) -> str | None` — telefon z portalu (SCAN-06). Dodanie portalu nie wymaga zmian poza wtyczką i rejestracją (`register()`).
- Akceptacja: wtyczka testowa (fake) przechodzi przez tę samą usługę skanu co Otodom.
- Etap: E1.2, E3.1 · Status: done (2026-12-14; `fetch_phone`, `ListingSummary.detail`/`external_url` — 2026-12-16)

### SCAN-02 — Wyszukiwanie wg profilu
Skaner pobiera strony wyników dla każdego włączonego profilu, do `max_pages`, z kryteriami: cena całkowita, cena/m², metraż, liczba pokoi, data wystawienia (maks. wiek), obszar (miasto, dzielnice). Kryteria, których portal nie obsługuje w zapytaniu, są stosowane jako filtr po pobraniu.
- Akceptacja: test na zapisanych stronach HTML — ogłoszenia spoza kryteriów nie trafiają do bazy.
- Etap: E1.2 · Status: done (2026-12-14; Otodom: wszystkie kryteria w zapytaniu + filtr lokalny wszystkich kryteriów; wartość nieznana nie odrzuca ogłoszenia)

### SCAN-03 — Dane z wyników wyszukiwania
Z listy wyników (bez otwierania ogłoszenia), o ile portal je udostępnia: tytuł, lokalizacja, cena, cena/m², piętro, metraż, liczba pokoi, czynsz, data publikacji, nazwa biura, link.
- Akceptacja: parser zwraca te pola dla zapisanej strony wyników Otodom.
- Etap: E1.2 · Status: done (2026-12-14)

### SCAN-04 — Nowe vs znane ogłoszenia
Ogłoszenie identyfikowane jest przez (`portal`, `portal_id`). Nowe → tworzy `listing` i nową `property` (stan analizy: oczekuje). Znane → aktualizuje `last_seen_at`, cenę (DATA-03), aktywność (DATA-04).
- Akceptacja: dwukrotny skan tych samych danych nie tworzy duplikatów.
- Pozycje zastępcze w wynikach Otodom (od 2026-12-15: `id` ≥ 9 000 000 000 wspólny dla wszystkich stron, `dateCreated` 1999-…, `slug` za każdym razem innego ogłoszenia) są pomijane; prawdziwe ogłoszenie występuje w zwykłych wynikach. Wcześniej scalały różne ogłoszenia w jeden rekord (mieszana historia cen, adres z innej oferty).
- Etap: E1.2 · Status: done (2026-12-14)

### SCAN-05 — Szczegóły ogłoszenia
Dla nowych nieruchomości skaner otwiera ogłoszenie i uzupełnia brakujące dane podstawowe (piętro, liczba pokoi, liczba pięter, rynek, czynsz, rok budowy, ogrzewanie, współrzędne z portalu; stan wykończenia `construction_status`: `to_completion` → `developer`, `ready_to_use` → `ready`, `to_renovation` → rozstrzyga LLM — zapisywany przed analizą LLM albo gdy pole puste) oraz pobiera pełny opis do analizy LLM. Dane kontaktowe dostępne w danych strony (biuro, agent, czy firma) są zapisywane w `listing`. Surowe dane ogłoszenia (JSON) trafiają do `paths.snapshot_dir`. Kolejka: ogłoszenia z `details_fetched_at IS NULL`, najnowsze najpierw, maks. `scan.max_details_per_run` na przebieg; reszta czeka na kolejny przebieg. Ogłoszenie usunięte (404) → nieaktywne, bez ponowień. Nadpisania ręczne nie są zmieniane (DATA-02).
Dla danych zebranych wcześniej: `db refresh-details` uzupełnia puste ogrzewanie i stan z migawek, bez sieci.
- Akceptacja: test na zapisanej stronie ogłoszenia.
- Etap: E1.2, E1.8 (ogrzewanie, stan wykończenia) · Status: done (2026-12-15)

### SCAN-06 — Telefony
Telefon ogłoszenia sprzedaży (`listing.phone`, znormalizowany `+48XXXXXXXXX`, źródło w `listing.phone_source`):
1. **z opisu ogłoszenia** — numer komórkowy wyłuskany z tekstu (bez dodatkowych zapytań; wyłącznik `scan.phones_from_description`);
2. **z portalu** („pokaż numer”) — przez opcjonalne `Portal.fetch_phone`, tylko dla **nowych ogłoszeń sprzedaży**, które przeszły kryteria profilu, z opóźnieniem jak inne zapytania; wyłącznik `scan.fetch_phones`. Zabezpieczenia (CAPTCHA, blokada) nie są obchodzone — [decyzja 0010](../decisions/0010-telefony-bez-obchodzenia-zabezpieczen.md): Otodom i OLX nie udostępniają numeru bez nich, więc ich wtyczki nie pobierają telefonów;
3. **ręcznie** — na stronie szczegółów i przez API (`phone_source = manual`; wpis ręczny nie jest nadpisywany przez skan).
Dla ofert najmu telefony nie są pobierane.
- Akceptacja: przy `fetch_phones: false` nie jest wykonywane żadne zapytanie o telefon; numer z opisu trafia do ogłoszenia; ręczny wpis przez API.
- Etap: E3.1 · Status: done (2026-12-16; numery komórkowe z opisu, ręcznie na stronie i `PUT /api/v1/listings/{id}/phone`; `fetch_phone` sprawdzony wtyczką testową — Otodom/OLX go nie mają, decyzja 0010)

### SCAN-07 — Uprzejmość i odporność
Losowe opóźnienie `scan.delay_s` między zapytaniami do portalu; limit stron na profil; ponowienie przy błędzie przejściowym (maks. 3, z rosnącym odstępem). Najpierw zwykłe zapytanie HTTP; Playwright tylko gdy zwykłe zapytanie zostanie zablokowane lub strona wymaga JS.
- Akceptacja: test z podstawionym klientem — opóźnienia wywoływane między zapytaniami, Playwright uruchamiany tylko po blokadzie.
- Etap: E1.2 · Status: done (2026-12-14; ponowienia przy 5xx i błędach połączenia, odstęp 2 s, 4 s, 8 s; po blokadzie portal pobierany przeglądarką do końca przebiegu)

### SCAN-08 — Ekran zgody na cookies
W trybie Playwright skaner automatycznie akceptuje baner zgody na cookies, jeśli wystąpi.
- Akceptacja: test na zapisanej stronie z banerem (lub ręczna weryfikacja opisana w planie E1.2).
- Etap: E1.2 · Status: done (2026-12-14; zweryfikowane na żywo — przycisk OneTrust kliknięty, ciasteczka `OptanonConsent` zapisane w profilu)

### SCAN-09 — Cloudflare i CAPTCHA
Playwright używa **trwałego profilu przeglądarki** (zapamiętane ciasteczka). Wyzwanie Cloudflare przechodzone samoczynnie przez przeglądarkę jest akceptowalne. Gdy pojawi się CAPTCHA lub wyzwanie wymagające interakcji, skan danego portalu jest przerywany, a błąd trafia do historii przebiegu i do raportu. Komenda `browser-login` otwiera widoczną przeglądarkę z tym samym profilem, aby użytkownik raz przeszedł test ręcznie. **System nie rozwiązuje CAPTCHA automatycznie i nie używa technik ukrywania automatu** ([decyzja 0005](../decisions/0005-zasady-scrapingu.md)).
- Akceptacja: wykrycie strony CAPTCHA (zapisany HTML) przerywa skan portalu z błędem `blocked`, pozostałe portale/kroki działają dalej.
- Etap: E1.2 · Status: done (2026-12-14; zapis błędu do historii przebiegu — JOB, E1.6; do raportu — E4. Zablokowany portal nie dezaktywuje swoich ogłoszeń. Okno `browser-login` do sprawdzenia ręcznie przez użytkownika)

### SCAN-10 — OLX
Wtyczka OLX (sprzedaż i najem) wg SCAN-01..09. Dane z `window.__PRERENDERED_STATE__`; wyniki wyszukiwania zawierają pełne dane ogłoszenia, więc strona ogłoszenia nie jest otwierana. Ogłoszenia OLX będące kopią Otodom (`partner.code = otodom_pl`, link `externalUrl`) nie tworzą nowej nieruchomości: gdy ogłoszenie Otodom jest w bazie — ogłoszenie OLX jest dołączane do jego nieruchomości (to samo ogłoszenie, nie zgadywanie — DATA-07 nie dotyczy); gdy nie — pozycja jest pomijana (złapie ją skan Otodom). Kopie Otodom wśród ofert najmu są pomijane. Pozycje promowane to zwykłe ogłoszenia (stałe ID) — przechodzą przez filtr lokalny.
- Akceptacja: test na zapisanych stronach OLX (wyniki sprzedaży i najmu, ogłoszenie, kopia Otodom).
- Etap: E3.1 · Status: done (2026-12-16; bezgłowa przeglądarka blokowana na OLX — skan tylko przez HTTP; kopie rozpoznawane po kluczu `ID…` z linku Otodom)

### SCAN-11 — Statystyka skanu per portal
Każdy skan zapisuje wiersz `scan_stat` na każdą parę (profil, portal): czasy (start, koniec, sekundy stron wyników, sekundy szczegółów i telefonów — najem: map ofert), strony (pobrane, zgłoszone przez portal, flaga limitu `max_pages`), liczniki, parametry (okno `max_age_days`, okno wysłane do portalu — hook wtyczki `sent_max_age_days`, `max_pages`), `published_at` najstarszego i najnowszego przyjętego ogłoszenia oraz najstarszego nowego, błędy, blokada; `job_run_id` przebiegu (NULL poza zadaniem).
- Liczniki: **N** pobrane ze stron wyników (wszystkie pozycje); **F** odrzucone filtrem profilu; **D** znane z tego samego portalu — D1 to samo ogłoszenie (`portal_id`, także drugie wystąpienie w tym skanie), D2 ponowne wystawienie scalone automatycznie (DATA-12) z ogłoszeniem tego samego portalu; **S** nieruchomość już z innego portalu — S1 kopia dołączona do oryginału (SCAN-10), S2 scalona automatycznie z ogłoszeniem innego portalu; S? — otwarty kandydat do scalenia z ogłoszeniem innego portalu (wliczony w W); **K** kopie bez oryginału (pominięte); **W** nowe nieruchomości; **P** ogłoszenia ze zmianą ceny (z wyników i ze stron ogłoszeń). Bilans **N = F + D + S + K + W**.
- Najem: D2, S2, S? puste (najem nie jest scalany); S = kopie z innego portalu pominięte; P = zmiany czynszu.
- Szczegóły, telefony i mapy ofert są per portal — liczone w wierszu pierwszego profilu z tym portalem. Przy kilku profilach z tym samym portalem ogłoszenie liczy się w każdym wierszu (w drugim jako D1).
- Przerwanie przebiegu (JOB-03) zapisuje wiersze do ostatniego punktu kontrolnego. Wycofanie przebiegu nie usuwa wierszy (ekran: „wycofany”, poza wnioskami). Wiersze są migawką z chwili skanu — późniejsze ręczne scal/rozdziel ich nie zmienia. `job_run.summary["scan"]` zostaje zbiorczy.
- Akceptacja: testy serwisu skanu na fixtures (dwa portale z kopią OLX, ponowny skan ze zmianą ceny, D2, S2, S?, limit stron, przerwanie, bilans).
- Etap: E1.16 · Status: done (2026-12-17)

### SCAN-12 — Adresowo.pl
Wtyczka Adresowo (sprzedaż i najem) wg SCAN-01..09. HTML renderowany na serwerze; w adresie tylko dzielnica, pokoje i rynek pierwotny (filtry ceny i metrażu są wyłącznie w ścieżce `/offer-list/ajax/` zabronionej w `robots.txt` — filtr lokalny). Limit 21 stron listy; koniec poznawany po braku następnej strony lub powtórzeniu ID. Szczegóły z JSON-LD strony ogłoszenia (piętro, ulica, współrzędne przybliżone, opis, biuro); data publikacji względna, dla ofert starszych niż tydzień szacowana z ID. Metraż w wynikach zaokrąglony do pełnych m² (scalanie: DATA-12, decyzja 0013). Telefon nie jest pobierany (decyzja 0010).
- Akceptacja: testy na zapisanych stronach Adresowo (wyniki sprzedaży i najmu, ogłoszenia, powtórzona strona 1, ukryta reCAPTCHA).
- Etap: E3.2 · Status: planned ([plan](../plans/E3.2.md))

### SCAN-13 — Oferty.net
Wtyczka Oferty.net (sprzedaż i najem) wg SCAN-01..09. Filtry ceny, metrażu i wieku w adresie, sortowanie wg daty dodania; pozycje wyróżnione nie wpływają na koniec stronicowania; pokoje i cena/m² filtrowane lokalnie. Szczegóły ze strony ogłoszenia (pola strukturalne, opis, współrzędne z dokładnością — zapisywane od dokładności „ulica”). Kod źródła oferty (`NET-gratka-…`) zapisywany jako `listing.source_ref` (DATA-14).
- Akceptacja: testy na zapisanych stronach Oferty.net (wyniki z wyróżnionymi, krawędź okna, najem, ogłoszenia z różną dokładnością współrzędnych).
- Etap: E3.3 · Status: planned ([plan](../plans/E3.3.md))
