---
type: decision
id: "0006"
title: Nieruchomość z wieloma ogłoszeniami, scalanie tylko ręczne
date: 2026-12-14
status: accepted
---

# 0006 — Nieruchomość i ogłoszenia

**Decyzja.** Model `property` (mieszkanie) ↔ wiele `listing` (ogłoszeń z różnych portali / ponownych wystawień). Analiza, nadpisania, status, dopasowania najmu — na nieruchomości.

Deduplikacja: system wskazuje kandydatów (telefon lub biuro/agent + metraż ±0,5 m², cena ±3 %, pokoje, piętro, ≤ 150 m), grupy oznaczone kolorem z powodami. **Scalenie zawsze ręcznie.** Telefony pobierane tylko dla nowych ogłoszeń sprzedaży (wyłącznik w konfiguracji).

**Uzasadnienie.** Błędne automatyczne scalenie psuje analizę i jest trudne do wykrycia; przy jednym użytkowniku ręczne zatwierdzenie jest tanie.

**Uzupełnienie 2026-12-16.** Pewne duplikaty (pełna zgodność danych i oferenta/agenta) są scalane automatycznie — [decyzja 0012](0012-automatyczne-scalanie-duplikatow.md). Pozostali kandydaci — nadal ręcznie.
