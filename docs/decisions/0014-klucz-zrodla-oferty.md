---
type: decision
id: "0014"
title: Klucz źródła oferty (source_ref) i scalanie po nim
date: 2026-12-17
status: accepted
---

# 0014 — Klucz źródła oferty

**Kontekst.** Oferty.net agreguje oferty z innych miejsc i podaje „Numer oferty” (`NET-…`). Plan E3.3 zakładał zapis kodu `NET-<portal>-<id>` jako klucza łączenia kopii. Rozpoznanie 2026-12-17 ([źródło](../sources/e33-recon-2026-12-17.md)) pokazało, że kod portalu (`NET-gratka-<id>`) mają tylko ogłoszenia prywatne; biura mają numery z własnych systemów CRM (`NET-102`, `NET-695`, `NET-OMS56148`). Krótkie numery powtarzają się między biurami. Adres miniatury (domy.pl, base64) zawiera jednak konto biura (`lexpartner`, `bned`), a deweloperzy mają stałe `NET-f-<id>`.

**Decyzja.**
1. `listing.source_ref` (DATA-14) ma postać `<źródło>:<identyfikator>`: `gratka:<id>`, `domy:<konto biura>:<numer CRM>`, `domy:f-<id>`. Sam numer CRM bez konta nie jest zapisywany.
2. Ten sam klucz to ta sama oferta. Przy skanie nowe ogłoszenie dołącza do nieruchomości najstarszego ogłoszenia z tym kluczem (ponowny eksport pod nowym ID → D2; inny portal → S1). Ogłoszenie z kluczem `gratka:<id>` dołącza też do oryginału `gratka/<id>`, gdy portal Gratka będzie skanowany (E3.5). Scalanie automatyczne (DATA-12) łączy nieruchomości z tym samym kluczem bez porównywania ceny i metrażu. Pary odrzucone lub rozdzielone ręcznie zostają osobno.
3. Bez dopasowania ogłoszenie jest zapisywane jako zwykłe. W przeciwieństwie do kopii OLX → Otodom portale źródłowe nie są jeszcze skanowane, więc pominięcie straciłoby oferty.

**Konsekwencje.** Ponowne eksporty biur pod nowym ID nie tworzą nowych nieruchomości, a statystyki E1.16 pokażą ich skalę (D2). Łączenie z Gratka/Morizon (E3.5, E3.6) wymaga, by te wtyczki zapisywały ten sam klucz — do sprawdzenia, czy pokazują numery CRM biur. Zmiana formatu adresów miniatur u portalu wyłączy klucz biur (pole puste), ale nie zepsuje skanu.
