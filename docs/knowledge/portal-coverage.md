---
type: concept
title: Pokrycie portali — ile nowych ofert wnoszą kolejne portale
updated: 2026-12-17
sources: [../sources/portal-coverage-2026-12/README.md, ../sources/e31-check-2026-12-16.md]
---

# Pokrycie portali (2026-12-16)

Pytanie: czy dodanie portalu da oferty, których baza (Otodom + OLX) nie ma — zwłaszcza okazje.
Jednorazowa próbka Adresowo.pl i Oferty.net (wariant A, bez zmian w `src/`), OLX jako
odniesienie. Dane i metoda: [źródło](../sources/portal-coverage-2026-12/README.md); kontrola
wyrywkowa: [kontrola.md](../sources/portal-coverage-2026-12/kontrola.md); decyzja:
[0011](../decisions/0011-wybor-portali.md) (proponowana).

## Najważniejsze ustalenie: okno czasowe bazy

Baza to wycinek ~2 tygodni wyznaczony profilami (`max_age_days` 14 dla Mokotowa/Woli/Ochoty,
2 dla całej Warszawy). Oferta z innego portalu „nieobecna w bazie” zwykle **jest na Otodom**,
tylko starsza niż okno — albo trafiła na drugi portal później i tam wygląda na nową. Bez
korekty odsetek unikalnych jest kilkukrotnie zawyżony (Adresowo, kryteria bez okna: 79 %
→ po weryfikacji na Otodom ~28 %). Dlatego wskaźnik główny liczony jest tylko dla ofert
w kryteriach **i** w oknie profilu, z korektą o odsetek „fałszywie unikalnych” znalezionych
wyszukiwaniem Otodom bez filtra wieku.

## Wskaźniki

| | Adresowo.pl | Oferty.net | OLX (odniesienie, baza) |
|---|---|---|---|
| ofert sprzedaży (licznik) / próbka | 3261 / 2432 (75 %) | 537 (7 dni, filtry) / 510 | 69 ogłoszeń w bazie |
| w kryteriach / w oknie | 851 / 30 | 340 / 200 (128 bez jednej inwestycji) | — |
| **% unikalnych w oknie, surowy** | 26,7 % [14–44] | 50,5 %; **22,7 %** [16–31] bez inwestycji 72 lokali | 7/69 = 10,1 % [5–20] |
| — prywatne | 21,4 % (3/14) | 2/3 | 7 (wszystkie unikalne to prywatne) |
| — biura | 31,2 % (5/16) | 20,8 % (25/120) | 0 (62 kopie Otodom) |
| fałszywie unikalne (są na Otodom) | **65 %** (11/17; z tą samą ulicą 41 %) | niezweryfikowane (blokada Otodom) | — |
| **% unikalnych w oknie, skorygowany** | **≈ 9 %** (9–16 % zależnie od ścisłości; przedział z małej próby ~2–26 %) | ≈ 8 % (zastępczo, odsetek z Adresowo; 8–13 %) | 1,5 % wobec 465 aktywnych |
| wskaźnik surowy (kryteria bez okna) | 78,8 % → skorygowany ≈ 28 % | 62,4 % (bez inwestycji 52 %) | — |
| unikalne wstępne okazje w oknie | 1 (niezweryfikowana; ta sama oferta jest też na Oferty.net, biuro) | 4 (niezweryfikowane, biura) | 1 (nieruchomość 426) |
| unikalne wstępne okazje bez okna | 99 (z 6 sprawdzonych 4 na Otodom; reszta to oferty sprzed 3–12 mies.) | 9 | — |
| najem: unikalne w próbce | 192/402 (48 %); licznik 1778 → szac. +850 ofert (+19 %) | 32/76 (42 %); 352 w 7 dniach → szac. +150 (+3 %) | 726 (+19 % do 3808 Otodom) |
| jakość danych | ulica 95 %, metraż w pełnych m², data i piętro tylko w ogłoszeniu (data względna), współrzędne przybliżone | ulica 87 %, piętro i data w wynikach, typ ogłoszeniodawcy, kod źródła | dzielnica, często bez ulicy |
| koszt techniczny | niski: HTTP, HTML; filtry tylko przez ajax zabroniony w `robots.txt` → cała lista (21 stron) dziennie + strony ogłoszeń dla dat | niski: HTTP, tabela, filtry i sortowanie wg daty w URL | wtyczka istnieje (E3.1) |

Samokontrola dopasowania: `duplikat` ≤ 10 % błędów, `unikalna` wobec bazy ≤ 10 %,
`prawdopodobny` — Adresowo w większości duplikaty (zaokrąglony metraż), Oferty.net w większości
inne lokale tej samej inwestycji. Szczegóły w źródle.

## Wnioski

- **Adresowo** — ~9 % nowych ofert w oknie (granica progu 10 %, mała próba: 30 ofert w oknie,
  3 zweryfikowane), żadnej potwierdzonej unikalnej okazji. Prywatni sprzedający z Adresowo
  w dużej części są też na Otodom (często wcześniej). Wyraźniejsza korzyść: **najem**
  (~+850 ofert, +19 %), ale też niezweryfikowana. Technicznie łatwy.
- **Oferty.net** — hipoteza „dubluje Otodom” potwierdzona dla biur (77 % ofert biur w oknie od
  razu dopasowanych, reszta niezweryfikowana); duży „unikalny” udział deweloperów to jedna
  inwestycja dodana hurtem. Agregator Grupy Morizon-Gratka — źródłem są Morizon/Gratka (E3.6,
  E3.7) i CRM biur.
- **Oferty.net — uzupełnienie 2026-12-17 (E3.3, [źródło](../sources/e33-recon-2026-12-17.md)):**
  kod Gratki mają tylko oferty prywatne (6 w 7 dniach w kryteriach), biura to eksport CRM przez
  domy.pl, deweloperzy 38 % ofert (jedna inwestycja 30+ lokali jednego dnia). Wkład mierzą
  statystyki E1.16; profile mogą pominąć deweloperów (`exclude_owner`).
- OLX (już zintegrowany) dał 1,5 % nowych nieruchomości i 1 okazję — rząd wielkości taki jak
  Adresowo po korekcie.

## Ograniczenia

Mała próba w oknie (Adresowo 30), weryfikacja na Otodom przerwana po 21 zapytaniach (blokada
AWS WAF — [otodom.md](otodom.md)), daty Adresowo szacowane z numeru ogłoszenia, okazje bez LLM
i RCN (rabat wobec mediany ofert z bazy, zaniżonej filtrami profili). Wyniki to jedna próbka
z 2026-12-16 — do potwierdzenia wtyczką zwiadowczą (decyzja 0011).

## Wdrożenie Adresowo (E3.2, 2026-12-17)

Adresowo zintegrowane (SCAN-12). Wkład oceniany na statystykach skanów (E1.16) po 2 tygodniach wg
[E3](../plans/E3.md) pkt 4. Uwaga dla oceny: F/N będzie wysokie z założenia (portal nie przyjmuje
filtrów w adresie — wniosek „filtered” ma poziom informacji z dopiskiem). Duplikaty z Otodom
przy metrażu zaokrąglonym: [decyzja 0013](../decisions/0013-scalanie-przy-metrazu-zaokraglonym.md);
po pobraniu szczegółów metraż jest dokładny. Pierwszy skan profilu Ochota (14 dni): 2 nowe z 111
([e32-check](../sources/e32-check-2026-12-17.md)).
