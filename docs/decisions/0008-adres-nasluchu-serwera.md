---
type: decision
id: "0008"
title: Serwer WWW domyślnie tylko lokalnie, LAN z konfiguracji
date: 2026-12-14
status: accepted
---

# 0008 — Adres nasłuchu serwera

**Kontekst.** Strona i API nie mają logowania ([decyzja 0004](0004-lan-bez-logowania.md)). Rozwój odbywa się na laptopie, który bywa podłączany do różnych sieci.

**Decyzja** (użytkownik przy planowaniu E1.6). `serve` domyślnie nasłuchuje na `127.0.0.1` (`web.host`). Dostęp z innych urządzeń w sieci domowej włącza się świadomie: `web.host: 0.0.0.0` w `config.yaml` albo `serve --host 0.0.0.0`. W kontenerze na serwerze (E4) — `0.0.0.0`.

**Konsekwencje.** Na laptopie dane nie są wystawione w obcych sieciach; telefon/Android w domu wymaga zmiany konfiguracji lub serwera (E5).

**Uzupełnienie 2026-12-16 (E1.15, WEB-19).** Tryb testów z sieci domowej: `serve --lan` (albo `web.host: lan`) nasłuchuje tylko na adresie IPv4 interfejsu LAN (nie `0.0.0.0`), wypisuje adres i ostrzega przy profilu sieci Windows „Publiczna”. Niezależnie od adresu nasłuchu działa filtr klientów `web.allowed_networks` (domyślnie loopback i sieci prywatne) — inne adresy dostają 403. Zaporę Windows otwiera skrypt `scripts/windows/allow-lan.ps1` uruchamiany ręcznie przez administratora: reguła tylko dla profilu **Prywatna** i `RemoteAddress LocalSubnet`; profilu Publiczna nie zmieniamy — w obcych sieciach zapora nadal blokuje.
