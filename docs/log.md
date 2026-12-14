---
type: log
title: Dziennik zmian dokumentacji
---

# Dziennik

Najnowsze na górze. Format: `## RRRR-MM-DD — krok/kontekst`, potem lista zmian.

## 2026-12-14 — E1.2 plan
- Plan [E1.2](plans/E1.2.md) (draft): skan sprzedaży Otodom. Zweryfikowano na żywo (2 zapytania): HTTP 200 bez blokady, `__NEXT_DATA__` z `searchAds.items` i `ad`.
- Decyzje: własne Chromium Playwright; limit szczegółów 10 na przebieg (tymczasowo — sekcja „Do zmiany” w `index.md`).
- `.env` lokalnie z wartościami `????`; aplikacja traktuje `????` jak brak sekretu.

## 2026-12-14 — E1.1 szkielet (done)
- Zrealizowano plan [E1.1](plans/E1.1.md): pakiet `src/realestate`, konfiguracja, 14 tabel + migracja `0001`, CLI, kopie, logi, skrypt Harmonogramu zadań; 33 testy.
- Zmiana stosu: Python 3.12 → 3.14, uv (decyzja 0002 zaktualizowana).
- Statusy: done — CFG-01, CFG-03, DATA-01, DATA-08, OPS-03, OPS-04, DEV-01; in-progress — GEN-01, GEN-02, CFG-02, DATA-02, CLI-01, OPS-01.
- Spec `config.md`: nowe klucze `costs.broker_fee_vat_pct`, `geocode.user_agent`, `report.criteria_files`, `report.send_empty`, `paths.*`.
- Wiki: `architecture.md` (stan faktyczny), `tech-stack.md` (wersje), nowa strona `dev-environment.md`.

## 2026-12-14 — sesja wymagań („grilling”)
- Utworzono specyfikację `docs/spec/` (GEN, DATA, CFG, SCAN, RENT, LLM, GEO, CALC, RCN, CLI, WEB, API, JOB, REP, OPS, DEV) — wszystkie wymagania `planned`.
- Utworzono wiki: `knowledge/` (architektura, stos, Otodom, OLX, RCN, koszty i podatki, Claude bez okna, sposób pracy), `sources/research-2026-12-14.md`.
- Zapisano decyzje 0001–0006.
- Ustalono etapy E1.1–E1.7, E2–E5.
