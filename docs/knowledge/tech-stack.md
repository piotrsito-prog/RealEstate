---
type: concept
title: Stos technologiczny
updated: 2026-12-14
---

# Stos technologiczny

| Obszar | Wybór | Dlaczego | Odrzucona alternatywa |
|---|---|---|---|
| Język | Python 3.14 | najlepszy ekosystem do scrapingu, danych geo i LLM; 3.14 już zainstalowany (zmiana z 3.12 w E1.1) | Node/TypeScript — słabsze biblioteki geo/danych |
| Środowisko / zależności | uv (`pyproject.toml` + `uv.lock`) | szybkie, plik blokady wersji, proste w Dockerze | pip + venv — brak blokady wersji |
| Baza | SQLite | jeden użytkownik, zero administracji, łatwe kopie | PostgreSQL — niepotrzebny teraz; droga otwarta dzięki SQLAlchemy |
| ORM / migracje | SQLAlchemy 2 + Alembic | przenośność bazy, wersjonowany schemat | surowe SQL — brak migracji |
| HTTP | httpx | async, HTTP/2, proste testy z podstawionym transportem | requests — brak async |
| Przeglądarka | Playwright (tylko przy blokadzie/JS), trwały profil | cookies, JS, ręczne `browser-login` | Selenium — cięższy; pełny headless dla wszystkiego — wolniej, łatwiej o blokadę |
| WWW + API | FastAPI + szablony Jinja2 | jedno źródło dla WWW i REST, automatyczny OpenAPI pod Androida | SPA (React) — więcej pracy dla jednej osoby |
| Geokodowanie | Nominatim (OSM) | darmowe, wymagane w planie | Google Geocoding — płatne |
| Geo-obliczenia | pyproj (EPSG:2180 → WGS84), haversine | RCN w układzie PL-1992 | PostGIS — przerost formy przy SQLite |
| RCN | WFS `mapy.geoportal.gov.pl/wss/service/rcn`; zapas: GeoPackage/GeoParquet | oficjalne, darmowe od 13.02.2026 | scraping portali Warszawy |
| LLM | `claude -p` (domyślnie), Anthropic API, Google Gemini — za interfejsem | subskrypcja Claude bez kosztów za token; zapasowi dostawcy | jeden dostawca na sztywno |
| Konfiguracja | YAML (`config.yaml`) + `.env`, walidacja pydantic | czytelna dla człowieka, walidacja typów | TOML/JSON — równoważne, YAML wygodniejszy dla list profili |
| E-mail | SMTP Gmail + hasło aplikacji | proste, bez OAuth | Gmail API — więcej konfiguracji |
| CLI | Typer | mało kodu, czytelna pomoc | argparse |
| Testy | pytest, nagrane odpowiedzi (fixtures) | testy bez sieci, deterministyczne | testy na żywych portalach |
| Wdrożenie | Docker Compose, cron | powtarzalne środowisko na serwerze Linux | systemd bez kontenera |
| Harmonogram dev | Harmonogram zadań Windows | środowisko testowe | — |

Wersje bibliotek ustala plan E1.1 i zapisuje tu po instalacji.
