---
type: spec
title: Analiza ogłoszeń przez LLM i geokodowanie
area: LLM, GEO
updated: 2026-12-14
---

# Analiza ogłoszeń przez LLM

### LLM-01 — Interfejs dostawców
Dostawca LLM za wspólnym interfejsem `extract(listing_text, known_fields) -> ListingFacts`. Implementacje: `claude_cli` (Claude Code w trybie `claude -p`, wyjście JSON), `anthropic_api`, `google` (Gemini). Wybór w `llm.provider`, opcjonalny `llm.fallback_provider`.
- Akceptacja: testy kontraktowe z dostawcą podstawionym (fake); każda implementacja przechodzi ten sam test na nagranej odpowiedzi.
- Etap: E1.4 (`claude_cli` + interfejs), dalsze dostawcy E1.4/E4 · Status: planned

### LLM-02 — Wyciągane informacje
Jedno wywołanie na nieruchomość, odpowiedź jako JSON zgodny ze schematem:

| Pole | Wartości |
|---|---|
| `renovation` | `full` / `partial` / `ready` / `developer` (stan deweloperski) |
| `furnished` | `true` / `false` / `null` |
| `street`, `building_no`, `district` | możliwie dokładnie, `null` gdy brak |
| `broker` | `true` (pośrednik) / `false` (bezpośrednio) |
| `broker_fee_pct` | liczba lub `null` |
| `monthly_admin_fee` | czynsz miesięczny, jeśli opisany |
| `key_money` | odstępne, jeśli wyszczególnione |
| `utilities` | opis/kwota opłat za media, jeśli opisane |
| `floor`, `rooms`, `market` | gdy brak w danych strony |
| `confidence` | 0–1 dla pól kluczowych |

Odpowiedź niezgodna ze schematem → jedno ponowienie, potem `llm_result.valid = false` i nieruchomość oznaczona do ręcznego uzupełnienia.
- Akceptacja: walidacja schematu w teście; nagrane przykładowe odpowiedzi poprawne i błędne.
- Etap: E1.4 · Status: planned

### LLM-03 — Kolejka i limit
Analizowane są nieruchomości w stanie „oczekuje”, najstarsze pierwsze, maks. `llm.max_per_run` (100) na przebieg; reszta czeka na następny przebieg. Ponowną analizę można wymusić z UI/CLI dla pojedynczej nieruchomości.
- Akceptacja: przy 150 oczekujących przebieg analizuje 100, 50 pozostaje w kolejce.
- Etap: E1.4 · Status: planned

### LLM-04 — Przełączanie i błędy uwierzytelnienia
Błąd uwierzytelnienia lub niedostępność dostawcy głównego → przełączenie na `fallback_provider` (jeśli skonfigurowany). Błąd trafia do historii przebiegu i do raportu. Dla `claude_cli` system wykrywa zbliżający się koniec ważności tokena (jeśli da się ustalić) i ostrzega w raporcie 30 dni wcześniej. Wiedza: [claude-headless.md](../knowledge/claude-headless.md).
- Akceptacja: test z dostawcą zwracającym 401 — użyty zapasowy, błąd w logu przebiegu.
- Etap: E1.4 (przełączanie), E4 (token na serwerze) · Status: planned

### LLM-05 — Nadpisania mają pierwszeństwo
Wynik LLM nie zmienia pól z ręcznym nadpisaniem (DATA-02).
- Etap: E1.4 · Status: planned

# Geokodowanie

### GEO-01 — Współrzędne z OpenStreetMap
Adres (ulica + numer, inaczej ulica, inaczej dzielnica) geokodowany przez Nominatim, maks. 1 zapytanie/s, z identyfikującym nagłówkiem User-Agent (nazwa aplikacji, bez danych osobowych) i pamięcią podręczną `geocode_cache`. Zapisywana precyzja: `building` / `street` / `district`. Jeśli portal podaje współrzędne, są używane jako pierwsze, a Nominatim weryfikuje/doprecyzowuje.
Gdy w mieście jest kilka ulic o tej samej nazwie, wybierany jest wynik z dzielnicy podanej w ogłoszeniu (do 5 kandydatów, porównanie z `address.suburb`). Puste wyniki też trafiają do `geocode_cache`. Wiedza: [nominatim.md](../knowledge/nominatim.md).
- Akceptacja: drugie zapytanie o ten sam adres nie wywołuje sieci; test precyzji na nagranych odpowiedziach.
- Etap: E1.3 (geokoder, oferty najmu), E1.4 (nieruchomości) · Status: in-progress (geokoder i oferty najmu: E1.3)

### GEO-02 — Brak współrzędnych
Nieruchomość bez współrzędnych nie jest dopasowywana do najmu ani RCN; ma flagę „brak lokalizacji” do ręcznego uzupełnienia (adres lub współrzędne na ekranie edycji).
- Etap: E1.4 (flaga), E1.5 (pomijanie w dopasowaniu), E1.7 (edycja) · Status: planned
