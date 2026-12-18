---
type: decision
id: "0015"
title: Przychód z najmu — najem z czynszem minus czynsz nieruchomości
date: 2026-12-17
status: accepted
---

# 0015 — Najem z czynszem minus czynsz nieruchomości

**Kontekst.** Do 2026-12-17 przychód z najmu (CALC-02, RENT-04) był medianą samych cen najmu z ogłoszeń, bez czynszu administracyjnego, a czynsz analizowanej nieruchomości nie wchodził do rachunku (założenie: czynsz płaci najemca). Ogłoszenia najmu podają czynsz osobno albo wcale, a czynsze różnych budynków bardzo się różnią. Mieszkanie z wysokim czynszem wyglądało więc tak samo opłacalnie jak to z niskim. Użytkownik zdecydował: porównywać najem z czynszem, a od niego odejmować czynsz analizowanej nieruchomości. Dla podziału: 2 × mediana z czynszem − czynsz całego mieszkania.

Dane w bazie 2026-12-17: czynsz ma 4371 z 6503 aktywnych ofert najmu (Adresowo nie podaje go wcale, Otodom 164 razy 0 zł) i 387 z 637 aktywnych nieruchomości (jedna z błędną wartością 575 000 zł). Mediana ok. 20 zł/m² (najem) i 18 zł/m² (sprzedaż).

**Decyzja.**
1. Najem z czynszem oferty najmu = najem + czynsz z ogłoszenia. Brak, 0 zł albo powyżej `income.admin_fee_max_per_m2` (60 zł/m²): czynsz szacowany = metraż × stawka. Stawka to mediana czynsz/metraż ofert próby (całe + podział) ze znanym czynszem, co najmniej 3; inaczej `income.admin_fee_per_m2_default` (18 zł/m²). Takie oferty są oznaczone na listach najmu („~… szac.”).
2. Czynsz nieruchomości: nadpisanie ręczne albo wartość z ogłoszenia/LLM. Brak lub nierealny: szacunek tą samą stawką, z założeniem `admin_fee_estimated` i polem do wpisania na stronie oferty.
3. Przychód miesięczny = mediana z czynszem − czynsz nieruchomości. Podział: 2 × mediana z czynszem (próba ok. połowy metrażu) − czynsz całego mieszkania. Pustostan i ryczałt jak dotąd od tej kwoty.

**Konsekwencje.** ROI, cash flow i cash-on-cash zależą od czynszu budynku. Podział zyskuje względem całego mieszkania, bo czynsz odejmuje się raz, a dolicza dwa razy. Szacunki dotyczą ok. 1/3 próby najmu i 40 % nieruchomości, więc wynik jest tak dobry, jak stawka zł/m². Wpisanie czynszu ręcznie usuwa szacunek. Uproszczenie: w czasie pustostanu czynsz płaci właściciel, ale wzór pomniejsza o pustostan całą kwotę.
