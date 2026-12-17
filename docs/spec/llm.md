---
type: spec
title: Analiza ogłoszeń przez LLM i geokodowanie
area: LLM, GEO
updated: 2026-12-15
---

# Analiza ogłoszeń przez LLM

### LLM-01 — Interfejs dostawców
Dostawca LLM za wspólnym interfejsem `extract(listing_text, known_fields)` (surowy obiekt JSON); walidację do `ListingFacts` i ponowienie robi wspólna funkcja `extract_facts`, więc każdy dostawca jest sprawdzany tak samo. Implementacje: `claude_cli` (Claude Code w trybie `claude -p`, wyjście JSON), `anthropic_api`, `google` (Gemini). Wybór w `llm.provider`, opcjonalny `llm.fallback_provider`.
- Akceptacja: testy kontraktowe z dostawcą podstawionym (fake); każda implementacja przechodzi ten sam test na nagranej odpowiedzi.
- Etap: E1.4 (`claude_cli` + interfejs), `anthropic_api` i `google` — E5 (decyzja użytkownika 2026-12-14; przeniesione z E4 przy zmianie numeracji 2026-12-16) · Status: in-progress (interfejs, `claude_cli` z modelem `llm.model` = `haiku`, atrapa: E1.4)

### LLM-02 — Wyciągane informacje
Jedno wywołanie na nieruchomość, odpowiedź jako JSON zgodny ze schematem:

| Pole | Wartości |
|---|---|
| `renovation` | `full` / `partial` / `ready` / `developer` (stan deweloperski) |
| `furnished` | `true` / `false` / `null` |
| `share_pct` | udział w % przy sprzedaży udziału (1/2 → 50), całość → 100 / `null` |
| `auction` | `true` — licytacja (komornicza, syndyk, przetarg), `false` — sprzedaż |
| `heating` | `urban` (miejskie) / `gas` / `electric` / `boiler_room` (kotłownia) / `tiled_stove` (piece kaflowe) / `heat_pump` / `other` / `null` |
| `street`, `building_no`, `district` | możliwie dokładnie, `null` gdy brak |
| `broker` | `true` (pośrednik) / `false` (bezpośrednio) |
| `broker_fee_pct` | liczba lub `null` |
| `monthly_admin_fee` | czynsz miesięczny, jeśli opisany |
| `key_money` | odstępne, jeśli wyszczególnione |
| `utilities` | opis/kwota opłat za media, jeśli opisane |
| `floor`, `rooms`, `market` | gdy brak w danych strony |
| `advertiser_name`, `agent_name` | oferent i osoba kontaktowa z treści (LLM-07) |
| `confidence` | 0–1 dla pól kluczowych |

Odpowiedź niezgodna ze schematem → jedno ponowienie, potem `llm_result.valid = false` i nieruchomość oznaczona do ręcznego uzupełnienia.
Pola uzupełniane zawsze z LLM: `renovation` (gdy LLM zwróci `null`, zostaje stan z portalu; rynek pierwotny: `full`/`partial` → `developer` — CALC-01), `furnished`, `broker_fee_pct`, `key_money`, `utilities`; `heating` — tylko gdy brak z portalu (DATA-09); `share_pct` (100 → `NULL`) i `auction` — zawsze z LLM (DATA-10, DATA-11); `broker` — z LLM, a gdy `null` — z ogłoszenia (`is_business`); `monthly_admin_fee`, `floor`, `rooms`, `market`, `street`, `district` — tylko gdy brak w danych strony; `building_no` — z LLM, gdy podany. Wynik (także błędny) w `llm_result` (`raw_json`, `valid`, `attempts`, `error`); stan nieruchomości `done` / `failed`.
Do LLM trafiają też znane dane z portalu: ogrzewanie oraz (przed pierwszą analizą) stan wykończenia.
- Akceptacja: walidacja schematu w teście; nagrane przykładowe odpowiedzi poprawne i błędne.
- Etap: E1.4, E1.8 (`heating`, reguła rynku pierwotnego), E1.9 (`share_pct`, `auction`) · Status: done (2026-12-15)

### LLM-03 — Kolejka i limit
Analizowane są nieruchomości wybrane wg LLM-06 (kolejka, okno czasowe), aktywne, z pobranym opisem ogłoszenia (bez opisu czekają na szczegóły ze skanu), **od najnowszych** (do 2026-12-15: najstarsze pierwsze), maks. `llm.max_per_run` (100) na przebieg; reszta czeka na następny przebieg. Ponowną analizę można wymusić z UI/CLI dla pojedynczej nieruchomości. Analiza pojedynczej nieruchomości, której aktywne ogłoszenia nie mają jeszcze szczegółów (opisu), najpierw pobiera ich strony (sieć) — nie czeka na skan z limitem `scan.max_details_per_run` (zgłoszenie 2026-12-17: błąd „brak opisu ogłoszenia” dla świeżej oferty Otodom).
- Akceptacja: przy 150 oczekujących przebieg analizuje 100, 50 pozostaje w kolejce; `analyze --property ID` dla oferty bez szczegółów pobiera stronę ogłoszenia i analizuje.
- Etap: E1.4 · Status: done (2026-12-14; CLI `analyze --property ID [--force]`; z UI — przycisk „wymuś analizę LLM”, E1.7)

### LLM-06 — Wybór ofert do analizy
Analiza LLM nie obejmuje automatycznie wszystkich ofert (zgłoszenie użytkownika 2026-12-15 — racjonalizacja kosztu i czasu):
- **Kolejka do analizy**: użytkownik zaznacza oferty na liście (pojedynczo, całą bieżącą stronę albo wszystkie wyniki wyszukiwania) — trafiają do kolejki (`property.llm_queued_at`). Domyślnie już przeanalizowane są pomijane przy dodawaniu; opcja „także już przeanalizowane” dodaje je (ponowna analiza). Kolejkę można opróżniać (usuń zaznaczone).
- **Analiza** bierze najpierw kolejkę, potem — opcjonalnie — nieprzeanalizowane oferty z okna czasowego „od” (data publikacji na portalu, gdy brak — pierwszego zobaczenia), **od najnowszych**; limit `llm.max_per_run`. Opcja „także już przeanalizowane” rozszerza okno o przeanalizowane. Pozycja kolejki jest zdejmowana po próbie analizy (poprawnej lub nie).
- **Panel zadań**: „Analiza LLM” z polem „od” z dokładnością do godziny (domyślnie teraz − 1 dzień, czas lokalny), „tylko kolejka”, „także już przeanalizowane”.
- **Automat** (`run`, cron, `analyze` bez opcji): kolejka + oferty z ostatnich `llm.auto_since_hours` (24) godzin.
- Akceptacja: testy — kolejka analizowana pierwsza; okno czasowe od najnowszych; przeanalizowane pomijane bez opcji; dodanie strony / wszystkich wyników do kolejki.
- Etap: E1.7.3 · Status: done (2026-12-15; data publikacji = najwcześniejsze `published_at` ogłoszeń, inaczej `first_seen_at`; CLI `analyze --since/--since-hours/--queue-only/--include-analyzed/--all-pending`)

### LLM-04 — Przełączanie i błędy uwierzytelnienia
Błąd uwierzytelnienia lub niedostępność dostawcy głównego → przełączenie na `fallback_provider` (jeśli skonfigurowany). Błąd trafia do historii przebiegu i do raportu. Dla `claude_cli` system wykrywa zbliżający się koniec ważności tokena (jeśli da się ustalić) i ostrzega w raporcie 30 dni wcześniej. Wiedza: [claude-headless.md](../knowledge/claude-headless.md).
- Akceptacja: test z dostawcą zwracającym 401 — użyty zapasowy, błąd w logu przebiegu.
- Etap: E1.4 (przełączanie), E5 (token na serwerze) · Status: in-progress (przełączanie i ostrzeżenie o tokenie: E1.4; błędy w historii przebiegu `job_run`: E1.7; raport — E4; serwer — E5)

### LLM-05 — Nadpisania mają pierwszeństwo
Wynik LLM nie zmienia pól z ręcznym nadpisaniem (DATA-02).
- Etap: E1.4 · Status: done (2026-12-14; LLM zapisuje kolumny, nadpisanie wygrywa w wartości efektywnej)

# Geokodowanie

### GEO-01 — Współrzędne z OpenStreetMap
Adres (ulica + numer, inaczej ulica, inaczej dzielnica) geokodowany przez Nominatim, maks. 1 zapytanie/s, z identyfikującym nagłówkiem User-Agent (nazwa aplikacji, bez danych osobowych) i pamięcią podręczną `geocode_cache`. Zapisywana precyzja: `building` / `street` / `district`. Jeśli portal podaje współrzędne, są używane jako pierwsze, a Nominatim weryfikuje/doprecyzowuje.
Gdy w mieście jest kilka ulic o tej samej nazwie, wybierany jest wynik z dzielnicy podanej w ogłoszeniu (do 5 kandydatów, porównanie z `address.suburb`). Puste wyniki też trafiają do `geocode_cache`. Wiedza: [nominatim.md](../knowledge/nominatim.md).
- Akceptacja: drugie zapytanie o ten sam adres nie wywołuje sieci; test precyzji na nagranych odpowiedziach.
Nieruchomości (w `analyze`, po LLM): ulica + numer → Nominatim; budynek w promieniu 1 km od pinezki portalu (lub bez pinezki) → `building`; inaczej pinezka portalu → `street`; bez pinezki: ulica → `street`, dzielnica → `district`. Ręcznie wpisane współrzędne nie są geokodowane. Kolejka: `property.geocoded_at IS NULL` (przeanalizowane).
- Etap: E1.3 (geokoder, oferty najmu), E1.4 (nieruchomości) · Status: done (2026-12-14)

### GEO-02 — Brak współrzędnych
Nieruchomość bez współrzędnych nie jest dopasowywana do najmu ani RCN; ma flagę „brak lokalizacji” do ręcznego uzupełnienia (adres lub współrzędne na ekranie edycji).
- Etap: E1.4 (flaga), E1.5 (pomijanie w dopasowaniu), E1.7 (edycja) · Status: done (2026-12-15)

### LLM-07 — Oferent i agent z treści ogłoszenia
Analiza LLM zwraca też `advertiser_name` (biuro lub osoba ogłaszająca) i `agent_name` (osoba kontaktowa) z treści i podpisu ogłoszenia. Zapis w nieruchomości; dane z portalu (`listing.agency_name`, `agent_name`) mają pierwszeństwo, LLM uzupełnia braki. Używane przez DATA-12.
- Kolumny `property.advertiser_name`, `property.agent_name` (migracja 0013); zapisywane tylko, gdy żadne ogłoszenie nieruchomości nie ma odpowiednio `agency_name` / `agent_name`. Model nie wpisuje telefonu ani e-maila.
- Etap: E1.10 · Status: done (2026-12-16)

### LLM-08 — Analiza rzutu mieszkania (potencjał podziału)
Dla mieszkań o metrażu `split.area_min_m2`–`split.area_max_m2` (domyślnie 45–80 m²) z rzutem w ogłoszeniu (Otodom: `floorPlans` / `images[].isFloorPlan`) obrazek rzutu jest pobierany (decyzja 0005) i oceniany przez model z widzeniem (`claude -p` z odczytem tylko pliku rzutu, model `llm.floorplan_model`). Wynik: położenie wejścia, łazienki i WC, czy łazienka/WC jest naprzeciw wejścia mniej więcej centralnie, potencjał podziału (tak/nie/niepewne), uzasadnienie, pewność. Uruchamianie: analiza zbiorcza ze strony zadań — checkbox „analizuj rzut”, domyślnie zaznaczony; CLI `analyze --floorplan/--no-floorplan` i `analyze-floorplan [--property ID] [--force]`; analiza z ekranu oferty — checkbox, domyślnie niezaznaczony.
- Realizacja: `claude -p --tools Read --allowedTools Read` w katalogu tymczasowym z kopią obrazka (`plan.<ext>`), wynik `--json-schema`, jedno ponowienie przy niezgodnym JSON. Obraz w pamięci podręcznej `data/floorplans/{portal}/{portal_id}.{ext}`; odstęp między pobraniami jak w skanie. Obraz niebędący rzutem (wizualizacja 3D, zdjęcie) → „niepewne” z dopiskiem „to nie rzut”. Brak rzutu → ocena zapisana bez wyniku („brak rzutu w ogłoszeniu”), nie wraca przy kolejnych przebiegach (z `--force` — tak).
- Kolejność w `analyze`: po analizie treści, tylko dla przeanalizowanych w tym przebiegu (`split.floorplan_in_analyze`, domyślnie tak; z `--property` — tylko z `--floorplan`); `run` (cron) — jak konfiguracja. `analyze-floorplan --all-pending` — nieocenione aktywne od najnowszych; limit `llm.max_per_run` wywołań modelu.
- Zapis: `property.split_potential`, `split_reason`, `split_checked_at`, `split_floorplan_url`, `split_raw` (surowy wynik, model, liczba prób) — migracja 0014; bez wpisu w `llm_result` (sekcja „Wynik analizy LLM” zostaje dla treści).
- Próba: [floorplan-trial-2026-12-16.md](../sources/floorplan-trial-2026-12-16.md).
- Etap: E1.12 · Status: done (2026-12-16)

### GEO-03 — Lokalizacja poprawiona na mapie
Na mapie oferty (przycisk „Pokaż lokalizację lub zmień na mapie”) znacznik można przeciągnąć i zapisać: współrzędne jako nadpisanie ręczne (DATA-02, lokalizacja ręczna), przeliczenie dopasowań najmu, RCN i analizy (CALC-08). „Przywróć z geokodowania” usuwa nadpisanie.
- Lokalizacja ręczna = nadpisane obie współrzędne (bez nowej wartości `geo_precision`, bez migracji); na mapach precyzja `manual`. Przywrócenie nie geokoduje ponownie — wracają współrzędne zapisane w kolumnach `property.lat/lon`. Walidacja: ±0,5° od centrum Warszawy (zamiana szerokości i długości, upuszczenie znacznika daleko) → 422.
- Bez lokalizacji mapa otwiera się ze znacznikiem w centrum Warszawy w trybie edycji.
- Akceptacja: test — przesunięcie o ok. 5 km usuwa oferty najmu z próby, przywrócenie je przywraca.
- Etap: E1.11 · Status: done (2026-12-16)
