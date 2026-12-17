"""Osiedla i obszary MSI Warszawy → dzielnica (SCAN-12).

Adresowo (i Oferty.net) podają często osiedle zamiast dzielnicy („Warszawa Tarchomin”,
„Warszawa Gocław”). Nazwy z Miejskiego Systemu Informacji i potoczne; porównanie bez polskich
znaków i wielkości liter (`fold`), zawsze całymi frazami. Nazwa nieznana → None (dzielnicę
uzupełni geokodowanie ulicy).
"""

from __future__ import annotations

import re

from .base import fold

DISTRICTS = (
    "Bemowo", "Białołęka", "Bielany", "Mokotów", "Ochota", "Praga-Południe", "Praga-Północ",
    "Rembertów", "Śródmieście", "Targówek", "Ursus", "Ursynów", "Wawer", "Wesoła", "Wilanów",
    "Włochy", "Wola", "Żoliborz",
)  # fmt: skip

AREAS: dict[str, tuple[str, ...]] = {
    "Bemowo": ("Boernerowo", "Chrzanów", "Fort Radiowo", "Górce", "Groty", "Jelonki",
               "Jelonki Południowe", "Jelonki Północne", "Lotnisko", "Bemowo-Lotnisko",
               "Fort Bema", "Szeligi"),
    "Białołęka": ("Annopol", "Białołęka Dworska", "Brzeziny", "Choszczówka",
                  "Dąbrówka Szlachecka", "Grodzisk", "Henryków", "Kobiałka", "Marywil",
                  "Nowodwory", "Piekiełko", "Szamocin", "Tarchomin", "Żerań"),
    "Bielany": ("Chomiczówka", "Huta", "Las Bielański", "Marymont-Kaskada", "Marymont-Ruda",
                "Młociny", "Piaski", "Placówka", "Radiowo", "Ruda", "Słodowiec",
                "Stare Bielany", "Wawrzyszew", "Wólka Węglowa", "Wrzeciono"),
    "Mokotów": ("Augustówka", "Czerniaków", "Ksawerów", "Sadyba", "Siekierki", "Sielce",
                "Służew", "Służewiec", "Służewiec Przemysłowy", "Stary Służew", "Stary Mokotów",
                "Górny Mokotów", "Dolny Mokotów", "Stegny", "Wierzbno", "Wyględów",
                "Królikarnia", "Mordor"),
    "Ochota": ("Filtry", "Rakowiec", "Stara Ochota", "Szczęśliwice"),
    "Praga-Południe": ("Gocław", "Gocławek", "Grochów", "Kamionek", "Saska Kępa",
                       "Olszynka Grochowska", "Przyczółek Grochowski", "Praga Południe"),
    "Praga-Północ": ("Nowa Praga", "Stara Praga", "Pelcowizna", "Szmulowizna", "Praga",
                     "Praga Północ"),
    "Rembertów": ("Kawęczyn-Wygoda", "Wygoda", "Nowy Rembertów", "Stary Rembertów"),
    "Śródmieście": ("Muranów", "Nowe Miasto", "Stare Miasto", "Powiśle", "Solec", "Ujazdów",
                    "Śródmieście Północne", "Śródmieście Południowe", "Centrum"),
    "Targówek": ("Bródno", "Bródno-Podgrodzie", "Elsnerów", "Targówek Fabryczny",
                 "Targówek Mieszkaniowy", "Nowy Targówek", "Utrata", "Zacisze"),
    "Ursus": ("Czechowice", "Gołąbki", "Niedźwiadek", "Skorosze", "Szamoty", "Ursus Północny",
              "Ursus-Północny"),
    "Ursynów": ("Dąbrówka", "Grabów", "Imielin", "Jeziorki", "Jeziorki Północne",
                "Jeziorki Południowe", "Kabaty", "Natolin", "Pyry", "Skarpa Powsińska",
                "Stokłosy", "Wyczółki", "Ursynów Północny", "Ursynów-Centrum",
                "Ursynów Centrum", "Wolica"),
    "Wawer": ("Aleksandrów", "Anin", "Falenica", "Las", "Marysin Wawerski", "Miedzeszyn",
              "Międzylesie", "Nadwiśle", "Radość", "Sadul", "Zerzeń"),
    "Wesoła": ("Groszówka", "Plac Wojska Polskiego", "Stara Miłosna", "Wesoła-Centrum",
               "Zielona", "Grzybowa", "Wola Grzybowska"),
    "Wilanów": ("Błonia Wilanowskie", "Kępa Zawadowska", "Powsin", "Powsinek", "Zawady",
                "Wilanów Niski", "Wilanów Wysoki", "Wilanów Królewski", "Miasteczko Wilanów"),
    "Włochy": ("Nowe Włochy", "Stare Włochy", "Okęcie", "Opacz Wielka", "Opacz", "Paluch",
               "Raków", "Salomea", "Załuski"),
    "Wola": ("Czyste", "Koło", "Mirów", "Młynów", "Nowolipki", "Odolany", "Powązki",
             "Ulrychów", "Wola Park"),
    "Żoliborz": ("Sady Żoliborskie", "Stary Żoliborz", "Marymont-Potok", "Żoliborz Dziennikarski",
                 "Żoliborz Oficerski", "Żoliborz Artystyczny"),
}  # fmt: skip


def _key(name: str) -> str:
    return re.sub(r"[\s-]+", " ", fold(name)).strip()


_INDEX: dict[str, str] = {}
for _d in DISTRICTS:
    _INDEX[_key(_d)] = _d
for _d, _names in AREAS.items():
    for _n in _names:
        _INDEX.setdefault(_key(_n), _d)


def district_of(name: str | None) -> str | None:
    """„Warszawa Tarchomin” / „Gocław” / „Mokotów, Stegny” → dzielnica albo None."""
    if not name:
        return None
    s = re.sub(r"^\s*Warszawa\b[,\s]*", "", name).strip(" ,")
    if not s:
        return None
    hit = _INDEX.get(_key(s))
    if hit:
        return hit
    for part in re.split(r"[,/]", s):
        hit = _INDEX.get(_key(part))
        if hit:
            return hit
    return None


def district_of_slug(url: str | None) -> str | None:
    """Dzielnica z adresu ogłoszenia: `/o/mieszkanie-warszawa-saska-kepa-ul-…` → Praga-Południe
    (najdłuższa pasująca fraza po „warszawa-”)."""
    m = re.search(r"warszawa-([a-z0-9-]+)", url or "")
    if not m:
        return None
    words = m.group(1).split("-")
    for n in range(min(len(words), 4), 0, -1):
        hit = _INDEX.get(" ".join(words[:n]))
        if hit:
            return hit
    return None
