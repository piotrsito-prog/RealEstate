---
type: decision
id: "0005"
title: Zasady scrapingu — uprzejmość, cookies, Cloudflare, bez łamania zabezpieczeń
date: 2026-12-14
status: accepted
---

# 0005 — Zasady scrapingu

**Kontekst.** Portale nie mają publicznego API; regulaminy zwykle zakazują automatycznego pobierania; Otodom ma ochronę antybotową. Użytek prywatny, mała częstotliwość.

**Decyzja.**
- Losowe opóźnienia 2–5 s, limity stron, mała częstotliwość (raz dziennie).
- Najpierw zwykłe HTTP; Playwright z **trwałym profilem** tylko przy blokadzie/JS.
- Baner cookies — akceptowany automatycznie.
- Wyzwanie Cloudflare przechodzone samoczynnie przez przeglądarkę — akceptowalne.
- **CAPTCHA / wyzwanie wymagające interakcji → przerwanie skanu portalu i zgłoszenie w raporcie.** Ręczne przejście przez `browser-login`.
- **Nie stosujemy**: automatycznego rozwiązywania CAPTCHA, wtyczek „stealth”, rotacji proxy ani innych technik ukrywania automatu.

**Uzasadnienie.** Łamanie zabezpieczeń narusza regulaminy i prowadzi do eskalacji blokad; przy jednym użytkowniku ręczne odblokowanie raz na jakiś czas jest wystarczające.
