---
type: decision
id: "0011"
title: Wybór kolejnych portali — próg nowych ofert, wtyczka zwiadowcza, E3.2 później
date: 2026-12-16
status: accepted
---

# 0011 — Wybór kolejnych portali

**Kontekst.** Plan E3.3–E3.9 zakładał siedem kolejnych portali. OLX (E3.1) dał 7 nowych
nieruchomości z 69 ogłoszeń (1,5 % aktywnych) i 1 okazję. Jednorazowa próbka 2026-12-16
([portal-coverage.md](../knowledge/portal-coverage.md),
[źródło](../sources/portal-coverage-2026-12/README.md)) dla Adresowo.pl i Oferty.net:
- Adresowo: 26,7 % unikalnych w oknie bazy surowo, **≈ 9 % po weryfikacji na Otodom**
  (65 % „unikalnych” jest na Otodom, tylko starszych); 0 potwierdzonych unikalnych okazji
  w oknie; najem — szacunkowo +850 ofert (+19 %), niezweryfikowane.
- Oferty.net: 22,7 % unikalnych w oknie surowo (bez jednej inwestycji deweloperskiej dodanej
  hurtem), **≈ 8 % po korekcie zastępczej** (weryfikacja na Otodom przerwana blokadą);
  4 niezweryfikowane unikalne okazje; agregator Grupy Morizon-Gratka (źródła: Morizon, Gratka,
  CRM biur).

**Decyzja (proponowana).**
1. **Progi** dla każdego kandydata (wskaźnik = oferty w kryteriach profili i w oknie czasowym
   bazy, nieobecne w bazie, skorygowane o weryfikację na Otodom bez filtra wieku):
   - ≥ 10 % unikalnych **lub** ≥ 3 unikalne wstępne okazje (potwierdzone) → integracja
     (pełna wtyczka, scalanie, kandydaci DATA-07);
   - 5–10 % → **wtyczka zwiadowcza na 2 tygodnie** (wariant B): dzienny skan bez wpływu na
     listę i raport — tylko zapis ofert i ich klasyfikacji wobec bazy, potem ponowna ocena;
   - < 5 % → odłożyć (skreślić z planu do następnego przeglądu).
2. **Adresowo** — wtyczka zwiadowcza (≈ 9 %, granica progu, mała próba); obserwować osobno
   najem (cel: czy +19 % ofert najmu jest realne po deduplikacji).
3. **Oferty.net** — **odłożyć** do ponownej weryfikacji (25 zapytań Otodom z
   `oferty-net-verify-ids.txt`, po zdjęciu blokady); przy ≥ 5 % po weryfikacji — wtyczka
   zwiadowcza. Przed nią rozważyć źródła: Morizon (E3.6) i Gratka (E3.7) — ta sama grupa, ten
   sam materiał z pierwszej ręki.
4. Pozostałe portale (Nieruchomosci-online, Domiporta, RynekPierwotny, Morizon, Gratka) —
   przed integracją taka sama próbka (`scripts/portal_coverage.py` jako wzór).
5. **E3.2 (refaktoryzacja pod kolejne portale) — odłożyć** do pierwszej decyzji „integracja”.
   Wtyczka zwiadowcza mieści się w obecnym interfejsie `Portal` (OLX dodano bez refaktoryzacji);
   refaktoryzacja ma sens dopiero przy ≥ 2 nowych portalach w pełnej integracji. Następny krok:
   E4 (raport e-mail).

**Uzasadnienie.** Główny zysk z portalu to oferty, których nie ma na Otodom; próbka pokazuje,
że bez korekty okna czasowego wynik jest kilkukrotnie zawyżony, a po korekcie oba portale są
w okolicy 10 %, z dużą niepewnością. Tani pomiar ciągły (2 tygodnie) rozstrzygnie lepiej niż
kolejna jednorazowa próbka; pełna integracja kosztuje utrzymanie parsera i scalanie.

**Konsekwencje.** Plan E3.3–E3.9 w `docs/index.md` pozostaje do czasu przyjęcia decyzji
(użytkownik). Weryfikacja na Otodom wykonywana wyszukiwaniami z wąskimi filtrami wywołała
blokadę AWS WAF po 21 zapytaniach — przyszłe pomiary: mniej zapytań, większe odstępy,
weryfikacja rozłożona na dni.

**Uzupełnienie 2026-12-17 (decyzja użytkownika).** Kolejność integracji: **Adresowo (E3.2), Oferty.net (E3.3)**, refaktoryzacja (E3.4), potem Gratka, Morizon, Nieruchomosci-online, Domiporta, RynekPierwotny ([plan zbiorczy E3](../plans/E3.md)). Zmiany względem wersji proponowanej:
- Oferty.net nie jest odkładane — integrowane po Adresowo; ponowna weryfikacja na Otodom zbędna.
- „Wtyczkę zwiadowczą” zastępuje pełna wtyczka + **statystyki skanów per portal** (E1.16, SCAN-11/WEB-20): udział nowych, kopii, okazje tylko z portalu. Progi z pkt 1 stosowane po 2 tygodniach dziennych skanów; poniżej 5 % i bez okazji — portal usuwany z profili (wtyczka zostaje).
- Pkt 5 bez zmian co do istoty: refaktoryzacja po dwóch nowych portalach (E3.4).

**Uzupełnienie 2026-12-17 (E3.2).** Adresowo zintegrowane jako wtyczka (SCAN-12). Ocena wkładu po 2 tygodniach wg [E3](../plans/E3.md) pkt 4 na statystykach skanów (E1.16). Scalanie z metrażem zaokrąglonym: [0013](0013-scalanie-przy-metrazu-zaokraglonym.md).

**Uzupełnienie 2026-12-17 (E3.3).** Oferty.net zintegrowane jako wtyczka (SCAN-13). Rozpoznanie: wyróżnione tylko na stronie 1, filtr dzielnic działa, deweloperzy to 38 % ofert w 7 dniach (jedna inwestycja dodała 30+ lokali jednego dnia). Decyzja użytkownika: profil może wykluczyć typ ogłoszeniodawcy (`exclude_owner`, domyślnie nic). Klucz łączenia kopii z Gratka/Morizon: [0014](0014-klucz-zrodla-oferty.md). Ocena wkładu — po 2 tygodniach na statystykach E1.16.
