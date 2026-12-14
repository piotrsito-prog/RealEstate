---
type: decision
id: "0007"
title: Lokalizacja ofert najmu — Nominatim, mapa portalu, dzielnica bez dopasowania
date: 2026-12-14
status: accepted
---

# 0007 — Lokalizacja ofert najmu

**Kontekst.** Wyniki najmu Otodom nie zawierają współrzędnych; ulica jest w ok. 90 % ofert, prawie zawsze bez numeru. Ok. 8 % ofert nie podaje ulicy. Dopasowanie do nieruchomości działa w promieniu 1 km (RENT-03).

**Decyzja** (użytkownik przy planowaniu E1.3: „spróbuj zlokalizować na mapie oferty”).
1. Ulica (+ numer) → Nominatim, wynik z dzielnicy ogłoszenia.
2. Brak ulicy lub ulica nieznaleziona → otwarcie strony oferty i pinezka z mapy portalu (`ad.location.coordinates`), gdy promień przybliżenia (`mapDetails.radius`) ≤ 500 m.
3. W pozostałych przypadkach środek dzielnicy (`district`) — oferta zostaje w bazie, ale **nie jest dopasowywana**.

**Alternatywy.** Dopasowywanie po środku dzielnicy — odrzucone (oferty z drugiego końca dzielnicy w medianie). Otwieranie strony każdej oferty najmu — odrzucone (setki zapytań dziennie do portalu bez potrzeby).

**Konsekwencje.** Dodatkowe zapytania do Otodom tylko dla ofert bez ulicy (limit `scan.max_rental_details_per_run`); precyzja zapisywana w `rental.geo_precision`.
