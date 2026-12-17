---
type: decision
id: "0010"
title: Telefony — z opisu i ręcznie; „pokaż numer” portali tylko bez zabezpieczeń
date: 2026-12-16
status: accepted
---

# 0010 — Telefony bez obchodzenia zabezpieczeń

**Kontekst.** SCAN-06 zakładał pobieranie numeru przez „pokaż numer”. Rozpoznanie 2026-12-16 ([źródło](../sources/olx-phones-2026-12-16.md)):
- **Otodom** — numer z GraphQL `POST /api/query` (`AdContactPhoneNumbers`) wymaga nagłówka `x-captcha-token` (reCAPTCHA Enterprise); bez ważnego tokenu (także z bezgłowej przeglądarki) odpowiedź „request was rejected by the captcha”.
- **OLX** — `GET /api/v1/offers/{id}/limited-phones/` działa z widocznej przeglądarki bez logowania, ale zwykłe zapytanie HTTP dostaje 403 CloudFront, a bezgłowa przeglądarka — 403 na całym serwisie.

**Decyzja.**
1. Nie pobieramy telefonów z Otodom ani OLX automatycznie — wymagałoby to rozwiązywania CAPTCHA lub ukrywania automatu ([decyzja 0005](0005-zasady-scrapingu.md)). Na serwerze docelowym (Linux, bez ekranu) widoczna przeglądarka i tak nie wchodzi w grę.
2. Telefon ogłoszenia pochodzi **z opisu** (numer komórkowy w tekście, bez dodatkowych zapytań) albo jest **wpisywany ręcznie** (strona szczegółów, API). Źródło w `listing.phone_source` (`description` / `portal` / `manual`); wpis ręczny wygrywa.
3. Interfejs wtyczki zachowuje opcjonalne `fetch_phone` z wyłącznikiem `scan.fetch_phones` — portal udostępniający numer bez zabezpieczeń (np. kolejne z E3.3–E3.9) może z niego skorzystać bez zmian w usłudze skanu.

**Konsekwencje.** Kandydaci do scalenia (DATA-07) opierają się głównie na biurze/agencie i telefonach z opisów; mniej par dla ogłoszeń prywatnych bez numeru w treści. Ręczne „pokaż numer” na stronie portalu pozostaje dla użytkownika jedną czynnością.

**Uzupełnienie 2026-12-17 (E3.3).** Oferty.net ma numer oferenta wprost w HTML strony ogłoszenia (ukryty tylko stylem, bez zapytania i bez CAPTCHA). Wtyczka bierze go ze strony, którą i tak pobiera (`ListingDetail.phone`, `phone_source = portal`; pierwszy numer, wpis ręczny wygrywa). Nie wymaga to `fetch_phone` ani dodatkowych zapytań, więc nie zależy od `scan.fetch_phones`.
