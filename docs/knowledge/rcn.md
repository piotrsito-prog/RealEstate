---
type: concept
title: Rejestr Cen Nieruchomości (RCN)
updated: 2026-12-16
sources: [../sources/research-2026-12-14.md, ../sources/rcn-wfs-2026-12-16.md]
---

# Rejestr Cen Nieruchomości

## Dostępność

- Od **13.02.2026** dane RCN z cenami są **bezpłatne** (nowelizacja Prawa geodezyjnego i kartograficznego z 26.09.2025, Dz.U. 2025 poz. 1542). Starsze strony GUGiK opisujące dostęp bez cen są nieaktualne.
- **WFS 2.0** (MapServer): `https://mapy.geoportal.gov.pl/wss/service/rcn` — warstwy `ms:lokale`, `ms:budynki`, `ms:dzialki`, `ms:powiaty`. Geoportal nazywa to rozwiązaniem „tymczasowym” — URL może się zmienić.
  - Stronicowanie `COUNT` + `STARTINDEX` (odpowiedź ma link `next`) — działa.
  - ~~`CQL_FILTER=TERYT='1465'` — działa.~~ **Sprostowanie 2026-12-16:** `CQL_FILTER` jest przez serwer **ignorowany** (zapytanie `COUNT=2` z `CQL_FILTER` zwróciło rekordy z TERYT 1001 i 3203); wcześniejsze „działa” to najpewniej przypadek. Działa standardowy **`FILTER` z FES 2.0** (`<fes:Filter xmlns:fes="http://www.opengis.net/fes/2.0">`): `PropertyIsEqualTo` po `TERYT` i `LOK_FUNKCJA` oraz `PropertyIsGreaterThanOrEqualTo` po `DOK_DATA` (literał `RRRR-MM-DD`).
  - **Filtr po `DOK_DATA` działa przez FES** (2026-12-16) → `rcn-sync` pobiera tylko akty z ostatnich `rcn.sync_months` miesięcy (Warszawa, akty od 2024-12-01: 46 709 rekordów wg `RESULTTYPE=hits`).
  - **`SORTBY=gid ASC` działa** (2026-12-16), ale wtedy odpowiedź **nie ma linku `next`** — stronicujemy sami `STARTINDEX += COUNT` do strony niepełnej. Bez sortowania strony z przesunięciem nie mają gwarantowanej kolejności.
  - `numberMatched="unknown"` w zwykłych odpowiedziach; liczbę rekordów podaje `RESULTTYPE=hits`.
  - **Strony bywają krótsze niż `COUNT` także w środku** (2026-12-16, powiat 1418: `STARTINDEX` 0 / 1000 / 2000 → 961 / 832 / 938 rekordów z `SORTBY`, 949 / 944 / 935 bez) — serwer pomija część rekordów strony. Niepełna strona **nie** oznacza końca: `rcn-sync` najpierw pyta o `hits`, potem pobiera strony do tej liczby. Pierwsza synchronizacja kończąca się na pierwszej niepełnej stronie zebrała w powiatach ościennych tylko ~1000 rekordów na powiat (wykryte na danych, poprawione). Pominięte przez serwer rekordy giną także przy tej metodzie — liczba zapisanych bywa nieco mniejsza niż `hits`; powtarzające się rekordy na granicach stron są scalane po ID.
  - Format: tylko GML (`application/gml+xml; version=3.2`, `text/xml; subtype=gml/…`); `outputFormat=application/json` → `InvalidParameterValue`.
  - Strona `COUNT=1000` ≈ 2,5 MB, 3–4 s. Serwer bywa niestabilny: kilka razy „Server disconnected without sending a response” przy kolejnych zapytaniach — klient ponawia z rosnącym odstępem (`scan.max_retries`).
  - Geometria w GML: `<gml:pos>` w EPSG:2180 w kolejności osi **północ, wschód** (urn EPSG); w WKB GeoPackage — wschód, północ. Przeliczenie `pyproj` z `always_xy=True` (`geo/crs.py`).
  - Warstwa `ms:powiaty` ma tylko geometrię (bez kodu i nazwy) — nie nadaje się do weryfikacji TERYT.
- **Paczki**: moduł „Pobierz dane” na geoportal.gov.pl — GeoParquet (kraj, województwa), GeoPackage (województwa, powiaty). Aplikacja importuje tylko **GeoPackage** (`rcn-sync --file`; decyzja użytkownika 2026-12-16 — dane te same, bez zależności pyarrow). Struktura prawdziwej paczki niezweryfikowana: import szuka tabeli obiektów z kolumną `LOK_FUNKCJA` i oczekuje nazw pól jak w WFS.
- KICN (agregacja WMS): `https://integracja.gugik.gov.pl/cgi-bin/KrajowaIntegracjaCenNieruchomosci`.
- **Warszawa jest w krajowym WFS** (TERYT `1465`) — zweryfikowane na rzeczywistych rekordach.
- **Powiaty ościenne** (2026-12-16, liczba aktów od 2024-12-01 i miejscowości/współrzędne z rekordów): 1405 grodziski (1 191; Grodzisk Mazowiecki), 1408 legionowski (2 794; punkt ~52,40° N 20,93° E — Jabłonna), 1412 miński (1 422; Mińsk Mazowiecki, Dębe Wielkie), 1414 nowodworski (1 404; ~52,42° N 20,70° E), 1417 otwocki (801; ~52,19° N 21,30° E), 1418 piaseczyński (5 836; Józefosław, Wólka Kosowska), 1421 pruszkowski (4 078; Pruszków, Falenty Nowe), 1432 warszawski zachodni (1 913; Ożarów Mazowiecki, Dziekanów Leśny), 1434 wołomiński (3 572; Wołomin, Ząbki).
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
| `NIER_UDZIAL` | udział, tekst `1/2`, `315/900` — pomijamy transakcje udziałów < 1 |
| `TERYT`, `GEOMETRIA` | powiat; punkt w EPSG:2180 (budynek) |
| `TRAN_PRZESTRZEN_NAZW`, `TRAN_LOKALNY_ID_IIP` | przestrzeń nazw (np. `PL.PZGiK.5346.RCN` — Warszawa) i ID transakcji (UUID) |
| `LOK_ID_LOKALU` | ID lokalu, np. `146505_8.0715.1029_BUD.1_LOK` |
| `gid` | numer wiersza serwera — nie jest stabilnym ID |

**ID rekordu w aplikacji** (2026-12-16): `<numer przestrzeni nazw>:<TRAN_LOKALNY_ID_IIP>:<LOK_ID_LOKALU>`, np. `5346:618dc76c-…:146505_8.0715.1029_BUD.1_LOK` (zastępczo `gid…`, gdy brak ID lokalu; `/` → `_`; dłuższe niż 100 znaków → skrót SHA-1). W próbce 1000 rekordów z Warszawy para (IIP, ID lokalu) była unikalna, a każda transakcja miała jeden lokal mieszkalny.

**Cena/m²** (RCN-03): `LOK_CENA_BRUTTO / LOK_POW_UZYT`; bez ceny lokalu (2 na 1000 w próbce) — `NIER_CENA_BRUTTO` lub `TRAN_CENA_BRUTTO`, ale tylko gdy transakcja ma jeden lokal mieszkalny (inaczej cena dotyczy kilku lokali). `NIER_CENA_BRUTTO` bywa `0` = brak.

**Rodzaj transakcji** `TRAN_RODZAJ_TRANS`: `wolnyRynek` (998/1000 w próbce), `sprzedazZBonifikata`, `sprzedazBezprzetargowa`… — do porównania tylko wolny rynek (`rcn.transaction_types`). Rynek: ~50 % pierwotny, ~50 % wtórny w próbce. Ceny/m² (lokal): 1. percentyl ~5 600, mediana ~15 700, 99. percentyl ~35 800 zł/m².

Strony transakcji: tylko typ (`osobaFizyczna`/`osobaPrawna`). `DOK_TWORCA` zawiera nazwisko notariusza — nie wykorzystujemy.

## Opóźnienie

W próbce z Warszawy akty z marca–kwietnia 2026 miały znacznik wczytania 2026-09-03/04 → **opóźnienie kilku miesięcy**, wsadowe ładowanie. Dlatego okno porównania to 24 miesiące, a UI informuje o opóźnieniu.
