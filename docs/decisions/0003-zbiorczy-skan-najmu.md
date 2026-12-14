---
type: decision
id: "0003"
title: Zbiorczy skan ofert najmu i lokalne dopasowanie
date: 2026-12-14
status: accepted
---

# 0003 — Zbiorczy skan najmu

**Kontekst.** Pierwotny plan: dla każdej oferty sprzedaży wyszukiwać podobne oferty najmu.

**Decyzja.** Cyklicznie zbierać wszystkie oferty najmu z obszaru do osobnej bazy; dopasowanie lokalne po współrzędnych (1 km), metrażu (±20 %) i pokojach (±1); mediana najmu. Ręczna korekta: wykluczenie dla nieruchomości, ignorowanie globalne, dodanie po linku.

**Uzasadnienie.** Mniej zapytań do portali, stabilniejsze średnie, relacja wiele-do-wielu powstaje automatycznie.

**Konsekwencje.** Wymagane geokodowanie ofert najmu; reguły aktywności ofert (RENT-02).
