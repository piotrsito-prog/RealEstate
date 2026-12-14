---
type: spec
title: Raport e-mail
area: REP
updated: 2026-12-14
---

# Raport e-mail

### REP-01 — Wysyłka
Raport HTML wysyłany przez SMTP Gmail (`smtp.gmail.com:587`, STARTTLS) z hasłem aplikacji z `.env`. Odbiorcy w `report.recipients`. Udana wysyłka zapisuje `report_sent`. `--dry-run` zapisuje HTML do pliku bez wysyłki.
- Akceptacja: test z podstawionym serwerem SMTP.
- Etap: E2 · Status: planned

### REP-02 — Układ raportu
Kolejność sekcji:
1. **Okazje** — na samej górze: nieruchomości z flagą „okazja”, nowe lub ze zmianą od ostatniego raportu, sortowane wg ROI.
2. **Sekcja na każdy plik kryteriów** (`--criteria` lub `report.criteria_files`): nowe nieruchomości od ostatniego raportu (DATA-06) + top N (`report.top_n`) wg ROI.
3. **Obniżki cen** od ostatniego raportu.
4. **Nowe transakcje RCN w pobliżu obserwowanych ofert** (status `watched`/`contact`, promień wg RCN-03) — po synchronizacji RCN.
5. **Błędy i ostrzeżenia** — blokady portali (CAPTCHA), błędy LLM/uwierzytelnienia, zbliżający się koniec ważności tokena, nieudane kopie.

Każda pozycja: adres jako link do ogłoszenia, metraż, cena, inwestycja, ROI, rabat, flagi; link do szczegółów na lokalnej stronie WWW. Bez danych kontaktowych (GEN-03). Odrzucone pominięte.
- Akceptacja: test renderowania na danych przykładowych — kolejność sekcji jak wyżej.
- Etap: E2 · Status: planned

### REP-03 — Brak treści
Gdy nie ma nowych pozycji ani błędów, raport jest wysyłany z krótką informacją „brak nowości” (konfigurowalne: `report.send_empty`, domyślnie `true`).
- Etap: E2 · Status: planned
