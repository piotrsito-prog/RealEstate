---
type: decision
id: "0009"
title: Mapa z bibliotekami w repo, kafelki z publicznych serwerów OSM
date: 2026-12-15
status: accepted
---

# 0009 — Kafelki mapy z internetu

**Kontekst.** Użytkownik chce mapy na stronie szczegółów (E1.8, WEB-12): lokalizacja mieszkania, okręgi 1–3 km, komunikacja miejska, oferty najmu w promieniu 4 km. Strona działa w LAN bez CDN (htmx w repo, E1.6). Własny serwer kafelków to osobna usługa i dane rzędu gigabajtów.

**Decyzja.**
- Biblioteka Leaflet 1.9.4 w repo (`web/static/leaflet/`), bez CDN.
- Kafelki ładuje **przeglądarka** z publicznych serwerów:
  - ÖPNVKarte (`tile.memomaps.de`) — domyślna warstwa, bo pokazuje linie i przystanki komunikacji miejskiej;
  - OpenStreetMap (`tile.openstreetmap.org`) — do wyboru.
- Atrybucje zgodne z licencjami (CC-BY-SA, ODbL).
- „Pokaż na mapie OSM” otwiera openstreetmap.org w nowej karcie.
- Serwer aplikacji nie pobiera kafelków i nie wysyła żadnych danych.

**Konsekwencje.**
- Bez internetu mapa nie ma tła. Znaczniki, okręgi i tabela działają, bo dane są lokalne.
- Serwery kafelków widzą adres IP przeglądarki i oglądany obszar (okolica oferty, nie dane z bazy). Dla jednego użytkownika i publicznych ogłoszeń to akceptowalne.
- **Uzupełnienie (2026-12-15, E1.9):** punkty okolicy (przystanki, sklepy, usługi — WEB-14) pobiera przeglądarka z **Overpass API** (`overpass-api.de`) jednym zapytaniem na wejście na mapę, z buforem w `sessionStorage` (zasady Overpass: umiarkowany ruch). Serwer Overpass widzi współrzędne oglądanej oferty — tak samo jak serwery kafelków.
- Ruch jest mały: jeden użytkownik, kafelki w pamięci przeglądarki. Zasady użycia kafelków OSMF (atrybucja, umiarkowany ruch) są spełnione. Przy większym ruchu (np. Android w E5) trzeba wrócić do tematu: własny serwer kafelków albo dostawca z kluczem.
