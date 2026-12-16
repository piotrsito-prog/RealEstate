---
type: decision
id: "0012"
title: Automatyczne scalanie pewnych duplikatów
date: 2026-12-16
status: accepted
---

# 0012 — Automatyczne scalanie pewnych duplikatów

**Kontekst.** Część biur wystawia to samo mieszkanie codziennie pod nowym ID (Otodom). Lista puchnie od kopii, a ręczne scalanie każdej pary (decyzja [0006](0006-nieruchomosc-i-ogloszenia.md)) jest uciążliwe.

**Decyzja** (użytkownik, 2026-12-16, plan E1.10). Pary spełniające **pełną zgodność** — cena co do złotówki, dzielnica, metraż (±0,01 m²), cena/m² (zaokrąglona do 1 zł), pokoje i piętro (gdy znane po obu stronach) oraz wspólny oferent/agent (portal lub LLM-07) — są scalane **automatycznie, bez potwierdzenia**, do najstarszej nieruchomości grupy (DATA-12). Scalenie jest oznaczone jako automatyczne z powodami i można je rozdzielić; rozdzielona para nie jest scalana ponownie. Pozostali kandydaci (DATA-07) nadal wymagają decyzji ręcznej — decyzja 0006 obowiązuje dla nich bez zmian. Wyłącznik `merge.auto`.

**Konsekwencje.**
- Próba na kopii bazy (2026-12-16): 32 scalenia; większość to ponowne wystawienia z identycznym tytułem. W kilku grupach deweloperskich tytuły się różnią przy identycznej cenie, metrażu i piętrze — mogą to być różne lokale tej samej inwestycji (ryzyko znane z planu). Obserwować; rozdzielenie odwraca.
- Wycofanie przebiegu skanu (JOB-03) usuwa nowe ogłoszenia i nieruchomości, ale nie cofa scaleń nieruchomości istniejących wcześniej.
