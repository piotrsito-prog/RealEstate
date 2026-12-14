---
type: concept
title: Rejestr Cen Nieruchomości (RCN)
updated: 2026-12-14
sources: [../sources/research-2026-12-14.md]
---

# Rejestr Cen Nieruchomości

## Dostępność

- Od **13.02.2026** dane RCN z cenami są **bezpłatne** (nowelizacja Prawa geodezyjnego i kartograficznego z 26.09.2025, Dz.U. 2025 poz. 1542). Starsze strony GUGiK opisujące dostęp bez cen są nieaktualne.
- **WFS 2.0** (MapServer): `https://mapy.geoportal.gov.pl/wss/service/rcn` — warstwy `ms:lokale`, `ms:budynki`, `ms:dzialki`, `ms:powiaty`. Geoportal nazywa to rozwiązaniem „tymczasowym” — URL może się zmienić.
  - Stronicowanie `COUNT` + `STARTINDEX` (odpowiedź ma link `next`) — działa.
  - `CQL_FILTER=TERYT='1465'` — działa.
  - Filtr po `DOK_DATA` i `SORTBY` — **nie działały** → brak niezawodnego pobierania przyrostowego.
- **Paczki**: moduł „Pobierz dane” na geoportal.gov.pl — GeoParquet (kraj, województwa), GeoPackage (województwa, powiaty).
- KICN (agregacja WMS): `https://integracja.gugik.gov.pl/cgi-bin/KrajowaIntegracjaCenNieruchomosci`.
- **Warszawa jest w krajowym WFS** (TERYT `1465`) — zweryfikowane na rzeczywistych rekordach.
- Licencja: GetCapabilities — `Fees: none`, `AccessConstraints: None`; limitów nie udokumentowano.

## Pola `ms:lokale` (najważniejsze)

| Pole | Znaczenie |
|---|---|
| `TRAN_CENA_BRUTTO`, `NIER_CENA_BRUTTO`, `LOK_CENA_BRUTTO` (+ `*_VAT`) | ceny: transakcji / nieruchomości / lokalu |
| `DOK_DATA` | data aktu notarialnego |
| `TRAN_WERSJA_ID` | znacznik wczytania/wersji rekordu |
| `TRAN_RODZAJ_RYNKU` | np. `rynekPierwotny` (opcjonalne) |
| `TRAN_RODZAJ_TRANS` | np. `wolnyRynek` |
| `LOK_FUNKCJA` | `mieszkalna` |
| `LOK_POW_UZYT`, `LOK_POW_PRZYN` | powierzchnia użytkowa / przynależna |
| `LOK_LICZBA_IZB`, `LOK_NR_KOND` | izby, kondygnacja (opcjonalne) |
| `LOK_ADRES` | np. `MSC:Warszawa;UL:ulica Geodezyjna;NR_PORZ:60A` — bez numeru lokalu |
| `NIER_UDZIAL` | udział — pomijamy transakcje udziałów < 1 |
| `TERYT`, geometria | punkt w EPSG:2180 |

Strony transakcji: tylko typ (`osobaFizyczna`/`osobaPrawna`). `DOK_TWORCA` zawiera nazwisko notariusza — nie wykorzystujemy.

## Opóźnienie

W próbce z Warszawy akty z marca–kwietnia 2026 miały znacznik wczytania 2026-09-03/04 → **opóźnienie kilku miesięcy**, wsadowe ładowanie. Dlatego okno porównania to 24 miesiące, a UI informuje o opóźnieniu.
