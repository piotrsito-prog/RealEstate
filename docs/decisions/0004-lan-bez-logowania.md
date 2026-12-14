---
type: decision
id: "0004"
title: Serwer tylko w sieci lokalnej, bez logowania
date: 2026-12-14
status: accepted
---

# 0004 — LAN bez logowania

**Decyzja.** Strona WWW i API dostępne tylko w sieci lokalnej, bez uwierzytelniania.

**Konsekwencje.** Aplikacja Android działa tylko w domowej sieci. Dostęp spoza domu (VPN, np. Tailscale + token API) — wymaganie przyszłe; API projektowane tak, by token dało się dodać bez zmian endpointów (API-02). Serwer nie może być wystawiony do internetu w tej konfiguracji.
