---
type: spec
title: Przegląd, zakres i konwencje
area: GEN
updated: 2026-12-14
---

# Przegląd

## Cel

Narzędzie dla jednego użytkownika (inwestora prywatnego), które:

1. cyklicznie skanuje portale ogłoszeniowe w poszukiwaniu ofert sprzedaży mieszkań według nazwanych profili wyszukiwania (domyślnie Warszawa),
2. uzupełnia dane ofert (treść ogłoszenia, LLM, geokodowanie),
3. zbiera oferty najmu i na ich podstawie szacuje przychód z wynajmu,
4. liczy roczny zwrot z inwestycji (bez kredytu i w scenariuszu kredytowym),
5. porównuje cenę z transakcjami z Rejestru Cen Nieruchomości i z innymi ofertami,
6. prezentuje wyniki na lokalnej stronie WWW i przez REST API, umożliwia edycję i przeliczenie,
7. wysyła raport e-mail z najlepszymi i najnowszymi okazjami.

## Poza zakresem

- Aplikacja Android (wymagamy tylko kompletnego API — E6).
- Wielu użytkowników, konta, logowanie (patrz [decyzja 0004](../decisions/0004-lan-bez-logowania.md)).
- Automatyczne rozwiązywanie CAPTCHA i ukrywanie automatu przed zabezpieczeniami portali (patrz [decyzja 0005](../decisions/0005-zasady-scrapingu.md)).
- Publikowanie lub udostępnianie zebranych danych osobom trzecim.

## Słownik

| Termin | Znaczenie |
|---|---|
| **Nieruchomość** (`property`) | Fizyczne mieszkanie. Ma jedno lub wiele ogłoszeń. Analiza, nadpisania, status i dopasowania najmu dotyczą nieruchomości. |
| **Ogłoszenie** (`listing`) | Pojedyncza oferta sprzedaży na portalu: portal, ID, link, cena, data. |
| **Oferta najmu** (`rental`) | Ogłoszenie wynajmu mieszkania, zbierane zbiorczo. |
| **Profil skanowania** | Nazwany zestaw kryteriów i obszaru, wg którego skanujemy portal. |
| **Kryteria widoku** | Zapisany (do pliku) filtr i sortowanie listy; używany też jako sekcja raportu. |
| **Nadpisanie** (`override`) | Ręczna wartość pola, która ma pierwszeństwo przed danymi ze skanu i LLM. |
| **Przebieg** (`job run`) | Jedno wykonanie zadania (`scan`, `analyze`, `report`, `rcn-sync`, `run`). |
| **RCN** | Rejestr Cen Nieruchomości (GUGiK), źródło cen transakcyjnych. |
| **ROI** | Roczny zwrot z inwestycji netto bez kredytu, wzór w [analysis.md](analysis.md). |
| **Okazja** | Nieruchomość z rabatem ≥ progu względem mediany (transakcyjnej lub ofertowej). |

## Konwencje wymagań

Każde wymaganie ma postać:

```
### PREFIX-NN — tytuł
Opis wymagania.
- Akceptacja: sprawdzalne kryterium.
- Etap: E1.x · Status: planned | in-progress | done
```

Prefiksy: `GEN`, `DATA`, `CFG`, `SCAN`, `RENT`, `LLM`, `GEO`, `CALC`, `RCN`, `CLI`, `WEB`, `API`, `JOB`, `REP`, `OPS`, `DEV`.

Status aktualizuje Claude Code na koniec kroku. Zmiana treści wymagania w trakcie realizacji = zmiana w tym katalogu + wpis w [log.md](../log.md) (a przy istotnej zmianie — nowy zapis w `decisions/`).

Identyfikatory w kodzie, bazie, CLI i API są po angielsku; dokumentacja po polsku.

## Wymagania ogólne

### GEN-01 — Jedna warstwa logiki
Cała logika biznesowa jest w warstwie usług, z której korzystają CLI, strona WWW i REST API. Żaden interfejs nie implementuje logiki samodzielnie.
- Akceptacja: każda operacja dostępna w CLI ma odpowiednik w API wywołujący tę samą funkcję usługi.
- Etap: E1.1 · Status: in-progress (warstwa `services/` i zasada od E1.1; E1.6: strona i API wołają te same usługi — test mapy akcji strony na API; E1.7: scan/analyze/recalc/run przez `/api/v1/jobs`; backup, rcn-sync, report — E2/E4)

### GEN-02 — Niezależność od systemu operacyjnego
Aplikacja działa na Windows 11 (rozwój, testy) i Linux (serwer). Ścieżki, harmonogram i sekrety nie zależą od systemu.
- Akceptacja: testy przechodzą na Windows i w kontenerze Linux.
- Etap: E1.1 (Windows), E5 (Linux) · Status: in-progress (Windows: E1.1; Linux: E5)

### GEN-03 — Prywatność danych
Dane osobowe (imiona agentów, telefony) są przechowywane wyłącznie lokalnie, na użytek własny. Raport e-mail nie zawiera telefonów.
- Akceptacja: szablon raportu nie zawiera pól kontaktowych.
- Etap: E4 · Status: planned
