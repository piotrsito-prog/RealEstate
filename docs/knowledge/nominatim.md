---
type: concept
title: Nominatim (OpenStreetMap) — geokodowanie
updated: 2026-12-14
sources: [../sources/otodom-rent-nominatim-2026-12-14.md]
---

# Nominatim

Darmowe geokodowanie OpenStreetMap: `https://nominatim.openstreetmap.org/search`. Kod: `src/realestate/geo/nominatim.py` (GEO-01).

## Zasady korzystania (polityka publicznego serwera)
- Maks. **1 zapytanie/s** (`geocode.min_interval_s`, min. 1), identyfikujący **User-Agent** bez danych osobowych (`geocode.user_agent`), wyniki przechowywane lokalnie (`geocode_cache`), bez masowego pobierania.
- Przy HTTP 429/5xx lub błędzie sieci geokodowanie jest przerywane do następnego przebiegu (`GeocodeUnavailable`).

## Zapytania (zweryfikowane 2026-12-14, 21 zapytań)
- Strukturalne: `street=<numer> <ulica>`, `city=Warszawa`, `countrycodes=pl`, `format=jsonv2`, `addressdetails=1`, `limit=5`.
- Dzielnica: zapytanie swobodne `q=<dzielnica>, Warszawa` → `addresstype: suburb`, `type: administrative`.
- Budynek znaleziony → wynik ma `address.house_number` (np. `33A Jana Kazimierza` → `category: building`). Sama ulica → `category: highway`, `address.road`, bez numeru.
- Brak wyniku → `[]` (także zapisywany w pamięci — bez ponawiania).
- `address.suburb` = dzielnica Warszawy w tej samej pisowni co Otodom (`Wola`, `Mokotów`, `Śródmieście`, `Praga-Południe`).

## Pułapki
- **Powtarzające się nazwy ulic**: „Tadeusza Rejtana” bez dzielnicy → ulica w Wesołej, 13,8 km od właściwej na Mokotowie. Dlatego `limit=5` i wybór wyniku z `address.suburb` = dzielnica ogłoszenia (`within_district`). Klucz pamięci zawiera dzielnicę.
- **Długie ulice** (Grochowska, Modlińska, Puławska) przy precyzji `street` — punkt to jeden odcinek ulicy, może być kilka km od mieszkania.
- Prefiksy „ul.” z portali są usuwane przed zapytaniem (`split_street`); „al.” → „aleja”, „pl.” → „plac”.

## Skuteczność (próba 2026-12-14)
16/16 ulic z ogłoszeń najmu znalezionych (1 z numerem budynku → `building`, 15 → `street`).
