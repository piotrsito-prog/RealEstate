---
type: concept
title: Środowisko deweloperskie — pułapki i ustalenia
updated: 2026-12-15
---

# Środowisko deweloperskie (Windows 11)

Ustalenia z realizacji E1.1.

- **Narzędzia**: Python 3.14.7, uv 0.12.23. Docker nie jest zainstalowany lokalnie (potrzebny dopiero w E4).
- **Zmienne środowiska użytkownika**: w systemie ustawiona jest zmienna `GOOGLE_API_KEY`. `Secrets` (pydantic-settings) czyta środowisko **przed** `.env`, więc aplikacja ją widzi. Testy sekretów muszą czyścić zmienne (`monkeypatch.delenv` dla wszystkich pól `Secrets`).
- **Kodowanie w konsoli**: w PowerShell polskie znaki z CLI wyświetlają się poprawnie; w Git Bash (potok) pojawiają się krzaki — to tylko wyświetlanie, nie błąd aplikacji.
- **Zawieszone przebiegi pytest** (2026-12-14/15): kilka razy `uv run pytest` wisiał bez końca (także samo zbieranie testów). Przyczyna: katalog `%TEMP%\pytest-of-<użytkownik>\pytest-current` (punkt reparse tworzony przez pytest) został zablokowany po przerwanym przebiegu — „Access is denied” przy usuwaniu, także `rmdir`; dodatkowo `.pytest_cache` zgłasza `WinError 183`. Obejście do czasu restartu Windows: `python -m pytest -p no:cacheprovider --basetemp=<nowy katalog>` (unikalny przy każdym uruchomieniu) i `-o faulthandler_timeout=60` (zrzut stosu wiszącego testu). `timeout` z Git Bash nie zabija procesu Pythona uruchomionego przez `uv run` — wiszący przebieg trzeba zatrzymać osobno.
- **Kod uruchamiany z katalogu projektu** (2026-12-15): `uv run realestate …` i zadania z WWW ładują moduły z drzewa roboczego (instalacja edytowalna), część leniwie w trakcie przebiegu. Przełączenie gałęzi lub edycja plików przy działającym przebiegu → `ImportError` w połowie (przebieg #1). Zmiany przy działających zadaniach robić w osobnej kopii (`git worktree add …`), scalać po ich zakończeniu.
- **Znaki spoza cp1250 w komunikatach CLI wywracają program** (2026-12-14, E1.5): przy wyjściu przekierowanym Python używa cp1250 i `typer.echo("… −0")` (U+2212) rzuca `UnicodeEncodeError`. W tekstach wypisywanych (CLI, logi konsoli) tylko znaki z cp1250: polskie litery, „—”, „„”” są OK; **nie używać „−”, „→”, „≤”, „²”**. Docstringi i pliki z logami (UTF-8) — bez ograniczeń. Ręczna kontrola: `PYTHONIOENCODING=utf-8` przy wypisywaniu własnych skryptów.
- **Migracje SQLite na bazie z danymi** (2026-12-15, E1.8): migracja 0009 przechodziła na pustej bazie testowej, a na kopii bazy użytkownika wywracała się z błędem kluczy obcych. Przyczyna: nowa kolumna z CHECK wymusza przebudowę tabeli `property` (batch), a `DROP TABLE` przy `foreign_keys=ON` i powiązanych wierszach się nie udaje. Do tego pysqlite nie obejmuje DDL transakcją, więc baza zostawała w połowie (nowa tabela i `_alembic_tmp_property` przy starej wersji). Poprawka w `migrations/env.py`: jawne `BEGIN` i `foreign_keys=OFF` na czas migracji. Testy: migracja z danymi oraz przerwana migracja. **Każdą nową migrację sprawdzać na kopii prawdziwej bazy** (`sqlite3` backup API do scratchpadu).
- **Python `write_text` na Windows zapisuje CRLF**: przy edycji plików skryptem używać `write_bytes` albo `newline=""`. `.gitattributes` i tak normalizuje do LF przy commicie.
- **Skrypty PowerShell 5.1** z polskimi znakami muszą być zapisane jako **UTF-8 z BOM** — inaczej PS 5.1 czyta je jako ANSI.
- **Harmonogram zadań**: `New-ScheduledTaskTrigger` nie ma wyzwalacza miesięcznego; klasa CIM `MSFT_TaskMonthlyTrigger` ma pola `DaysOfMonth`/`MonthOfYear` typu UInt16 (nieintuicyjne) — dla zadań miesięcznych używamy `schtasks.exe /SC MONTHLY`.
- **Końce linii**: `.gitattributes` wymusza LF (pod serwer Linux), `.ps1` — CRLF. `core.autocrlf=true` na tej maszynie.
- **README.md** był w UTF-16 (utworzony przekierowaniem `>` w PowerShell) — przekonwertowany na UTF-8. Narzędzie Write zachowuje istniejące kodowanie pliku, więc przy takich plikach konwertować przez `iconv`.
