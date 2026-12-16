---
type: concept
title: OLX — dane i zachowanie portalu
updated: 2026-12-14
sources: [../sources/research-2026-12-14.md]
---

# OLX

Etap E3.1. Dużo ofert prywatnych; część ogłoszeń nieruchomości to kopie z Otodom (przekierowanie) — SCAN-10.

## Ustalenia (2026-12-14, próbka: 1 ogłoszenie prywatne z Warszawy)

- Stan strony: `contact.phone: true`, bez numeru. Numer pobierany osobnym zapytaniem po „pokaż numer”.
- **Według użytkownika: „pokaż numer” na OLX nie wymaga logowania** (agent badawczy przypuszczał inaczej — niezweryfikowane; ustalić w E3.1; podejrzewany endpoint `/api/v1/offers/{id}/limited-phones/`).
- Obiekt `user`: `name` (imię), `company_name` (puste u prywatnych), `isBusiness`, `lastSeen`, `created`.
