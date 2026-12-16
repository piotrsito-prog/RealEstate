"""Instrukcja i tekst dla LLM (LLM-02)."""

from __future__ import annotations

from typing import Any

MAX_DESCRIPTION_CHARS = 12_000

SYSTEM_PROMPT = """Jesteś asystentem analizującym polskie ogłoszenia sprzedaży mieszkań w Warszawie.
Z treści ogłoszenia wyciągnij fakty i zwróć wyłącznie obiekt JSON zgodny ze schematem.
Zasady:
- Nie zgaduj: gdy informacji nie ma w ogłoszeniu ani w znanych danych, wpisz null.
- renovation: "full" — wymaga generalnego remontu; "partial" — do odświeżenia lub
  częściowego remontu; "ready" — do zamieszkania / po remoncie; "developer" — stan
  deweloperski (do wykończenia). Rynek pierwotny: "developer", chyba że ogłoszenie mówi
  o wykończeniu pod klucz ("ready").
- share_pct: gdy ogłoszenie dotyczy sprzedaży udziału we współwłasności (np. „1/2 udziału”,
  „udział 1/3”), podaj udział w procentach (1/2 → 50, 1/3 → 33.33); sprzedaż całości → 100.
- auction: true, gdy to licytacja (komornicza, syndyka, przetarg, „cena wywoławcza”);
  zwykła sprzedaż → false.
- heating: rodzaj ogrzewania — "urban" (miejskie, sieciowe, MPEC/Veolia), "gas" (gazowe,
  piec/kocioł gazowy), "electric", "boiler_room" (kotłownia osiedlowa lub w budynku),
  "tiled_stove" (piece kaflowe), "heat_pump" (pompa ciepła), "other"; null, gdy nie podano.
- furnished: true, gdy mieszkanie jest sprzedawane z meblami (kuchnia w zabudowie to za mało).
- broker: true, gdy ogłasza biuro/pośrednik (także gdy ogłoszenie jest od firmy), false —
  bezpośrednio od właściciela; prowizja tylko, gdy jest podana liczbowo (w procentach; kwotę
  przelicz na % ceny).
- monthly_admin_fee: czynsz administracyjny (do wspólnoty/spółdzielni) w zł miesięcznie.
- key_money: odstępne (dodatkowa opłata za np. miejsce postojowe lub wyposażenie) w zł.
- utilities: krótki opis opłat za media, jeśli opisane.
- street, building_no, district: adres możliwie dokładnie; ulica bez „ul.”, numer bez numeru lokalu.
- floor, rooms, market: tylko gdy brak w znanych danych albo ogłoszenie podaje je inaczej.
- advertiser_name: nazwa biura nieruchomości (z nazwy firmy, stopki lub podpisu) albo osoby
  ogłaszającej; agent_name: imię i nazwisko osoby kontaktowej (agenta). Tylko gdy wprost
  w treści — nie zgaduj, nie wpisuj numeru telefonu ani adresu e-mail.
- confidence: pewność 0–1 dla renovation, furnished, broker, building_no.
"""

KNOWN_LABELS = {
    "price": "cena [zł]",
    "area_m2": "metraż [m²]",
    "rooms": "pokoje",
    "floor": "piętro",
    "floors_total": "liczba pięter",
    "market": "rynek",
    "monthly_admin_fee": "czynsz [zł/mies.]",
    "renovation": "stan wykończenia (portal)",
    "heating": "ogrzewanie",
    "build_year": "rok budowy",
    "street": "ulica",
    "building_no": "numer budynku",
    "district": "dzielnica",
    "advertiser": "ogłoszeniodawca",
}


def build_text(title: str | None, description: str | None, known: dict[str, Any]) -> str:
    """Treść przekazywana modelowi: znane dane + tytuł + opis (obcięty)."""
    lines = ["Znane dane z portalu:"]
    for key, label in KNOWN_LABELS.items():
        v = known.get(key)
        if v is not None and v != "":
            lines.append(f"- {label}: {v}")
    desc = (description or "").strip()
    if len(desc) > MAX_DESCRIPTION_CHARS:
        desc = desc[:MAX_DESCRIPTION_CHARS] + " […]"
    lines += ["", f"Tytuł: {title or ''}", "", "Opis ogłoszenia:", desc]
    return "\n".join(lines)
