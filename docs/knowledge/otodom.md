---
type: concept
title: Otodom — dane i zachowanie portalu
updated: 2026-12-14
sources: [../sources/research-2026-12-14.md]
---

# Otodom

Największy polski portal nieruchomości; sprzedaż i najem. Brak publicznego API — scraping. Należy do tej samej grupy co OLX; wiele ogłoszeń OLX to kopie z Otodom.

## Ustalenia (2026-12-14, próbka: 1 ogłoszenie biura z Warszawy)

- Strony to aplikacja Next.js — dane w JSON `__NEXT_DATA__` w HTML (łatwiejsze i stabilniejsze niż parsowanie HTML).
- **Telefon nie jest w danych strony**: `owner.phones`, `agency.phones`, `contactDetails.phones` = `[]`, `contactDetails.hasPhoneNumber: true`. Numer pojawia się dopiero po „pokaż numer” (osobne zapytanie).
- Dostępne bez dodatkowych zapytań: `agency.name`/`owner.name` (nazwa biura), adres i ID biura, `contactDetails.name` (agent), `type: "agency"`.
- Nie sprawdzono ogłoszenia prywatnego (wg zewnętrznych scraperów telefon prywatnych sprzedających bywa `null`).
- Portal stosuje ochronę antybotową — patrz [decyzja 0005](../decisions/0005-zasady-scrapingu.md).

## Do ustalenia w E1.2

- Format URL wyszukiwania i mapowanie kryteriów profilu na parametry.
- Endpoint „pokaż numer” i jego wymagania.
- Pola wyników wyszukiwania (czy jest piętro, czynsz, współrzędne).
- Jak wygląda baner cookies i strona wyzwania.
