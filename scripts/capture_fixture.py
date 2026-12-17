"""Zapisz przyciętą stronę portalu jako fixture testu (bez sieci w testach).

    uv run python scripts/capture_fixture.py URL NAZWA [--items 5]
    uv run python scripts/capture_fixture.py --from-json PLIK.json NAZWA   # bez sieci
    uv run python scripts/capture_fixture.py --portal olx URL NAZWA [--ids 1,2,3]
    uv run python scripts/capture_fixture.py --portal olx --from-html PLIK.html NAZWA

`--from-json` — już pobrany `__NEXT_DATA__` (JSON), np. z weryfikacji na żywo, bez ponownego
zapytania do portalu.

Zapisuje `tests/fixtures/otodom/NAZWA.html` zawierający wyłącznie `<script id="__NEXT_DATA__">`:
wyniki wyszukiwania — pierwsze N pozycji, ogłoszenie — samo `ad`; bez zdjęć, z zanonimizowanymi
nazwiskami osób kontaktowych.

OLX (`--portal olx`): `tests/fixtures/olx/NAZWA.html` z samym `window.__PRERENDERED_STATE__`
(wyniki — wybrane `--ids` albo pierwsze N pozycji, ogłoszenie — `ad.ad`); bez zdjęć, osoby
prywatne i numery telefonów w opisach zastąpione fikcyjnymi.

Adresowo (`--portal adresowo [--from-html PLIK] [--ids …]`): `tests/fixtures/adresowo/NAZWA.html`
— wyniki: `canonical`, licznik `re.totalOffers`, wybrane karty (bez zdjęć, opis skrócony),
link `pagination-next`; ogłoszenie: JSON-LD (opis skrócony), nagłówek `#offer-navigation`,
bloki „Opłaty/Kaucja/Oferta dodana”, nazwa biura. Zawsze z ukrytym `g-recaptcha` (jak portal).

Oferty.net (`--portal oferty_net [--from-html PLIK] [--ids …]`):
`tests/fixtures/oferty_net/NAZWA.html` — wyniki: `canonical`, `rel=next`, licznik „Znaleziono”,
pole `ps_transaction`, wybrane wiersze `tr.property` (bez `onclick`); ogłoszenie: nagłówek,
parametry, opis (skrócony), `baseParam`, mapa, `new Advert(…)`, karta oferenta z fikcyjną osobą
i numerami.
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import sys
from pathlib import Path

from realestate.config import Scan
from realestate.fetch import Fetcher

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "otodom"
NEXT_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
DROP_KEYS = {"images", "photos", "image", "videos", "seo", "breadcrumbs", "links", "adverts"}


def _strip(obj: object) -> object:
    if isinstance(obj, dict):
        out = {k: _strip(v) for k, v in obj.items() if k not in DROP_KEYS}
        if "contacts" in out and isinstance(out["contacts"], list):
            out["contacts"] = [{**c, "name": "Jan Testowy"} for c in out["contacts"]]
        if isinstance(out.get("advertOwner"), dict) and out["advertOwner"].get("name"):
            out["advertOwner"]["name"] = "Jan Testowy"
        return out
    if isinstance(obj, list):
        return [_strip(v) for v in obj]
    return obj


def trim(data: dict, items: int) -> dict:
    pp = data["props"]["pageProps"]
    if pp.get("ad"):
        ad = _strip(pp["ad"])
        cd = ad.get("contactDetails") or {}
        if cd.get("name"):
            cd["name"] = "Jan Testowy"
        if (ad.get("owner") or {}).get("name") and ad.get("advertiserType") == "private":
            ad["owner"]["name"] = "Jan Testowy"
        keep = {"ad": ad}
    else:
        sa = pp["data"]["searchAds"]
        keep = {
            "data": {
                "searchAds": {
                    "items": [_strip(i) for i in sa["items"][:items]],
                    "pagination": sa["pagination"],
                }
            }
        }
    return {"props": {"pageProps": keep}, "page": data.get("page")}


# --- OLX ----------------------------------------------------------------------------

OLX_OUT = ROOT / "tests" / "fixtures" / "olx"
OLX_DROP = {"photos", "photosSet", "safedeal", "shop", "delivery", "about", "uuid", "logo",
            "photo", "bannerDesktopURL", "logo_ad_page", "paramsMetadata",
            "payAndShip"}  # fmt: skip
FAKE_PHONE = "600 100 200"
PHONE_RE = re.compile(r"(?:\+48[\s-]?)?\d{3}[\s-]?\d{3}[\s-]?\d{3}")


def _olx_ad(ad: dict) -> dict:
    ad = {k: v for k, v in ad.items() if k not in OLX_DROP}
    ad["user"] = {k: v for k, v in (ad.get("user") or {}).items() if k not in OLX_DROP}
    company = ad["user"].get("company_name")
    names = {n for n in (ad["user"].get("name"), (ad.get("contact") or {}).get("name"))
             if n and n != company}  # fmt: skip
    if ad.get("description"):
        for n in names:  # osoby kontaktowe także w treści
            ad["description"] = ad["description"].replace(n, "Jan Testowy")
    if not ad.get("isBusiness"):
        ad["user"]["name"] = "Jan Testowy"
        ad["contact"] = {**(ad.get("contact") or {}), "name": "Jan Testowy"}
    else:  # biuro: nazwa firmy zostaje, osoba kontaktowa — fikcyjna
        for obj in (ad["user"], ad.get("contact") or {}):
            if obj.get("name") and obj["name"] != company:
                obj["name"] = "Anna Agentka"
    if ad.get("description"):
        ad["description"] = PHONE_RE.sub(FAKE_PHONE, ad["description"])
    return ad


def olx_trim(data: dict, items: int, ids: set[int]) -> dict:
    if "ad" in data and isinstance(data["ad"], dict) and "ad" in data["ad"]:
        return {"ad": {"ad": _olx_ad(data["ad"]["ad"])}}
    lst = data["listing"]["listing"]
    ads = [a for a in lst["ads"] if a["id"] in ids] if ids else lst["ads"][:items]
    keep = {k: lst.get(k) for k in ("pageNumber", "totalElements", "visibleElements",
                                     "totalPages", "params", "categoryId")}  # fmt: skip
    keep["ads"] = [_olx_ad(a) for a in ads]
    keep["metaData"] = {"promoted": lst.get("metaData", {}).get("promoted", [])}
    return {"listing": {"listing": keep}}


def olx_main(a: argparse.Namespace) -> int:
    from realestate.portals.olx import state

    if a.from_html is not None:
        html = a.from_html.read_text(encoding="utf-8")
    else:
        with Fetcher(Scan()) as f:
            html = f.get(a.url, portal="olx", expect="__PRERENDERED_STATE__")
    ids = {int(x) for x in a.ids.split(",")} if a.ids else set()
    data = olx_trim(state(html), a.items, ids)
    OLX_OUT.mkdir(parents=True, exist_ok=True)
    body = json.dumps(json.dumps(data, ensure_ascii=False), ensure_ascii=False)
    out = OLX_OUT / f"{a.name}.html"
    out.write_text(
        f"<!DOCTYPE html><html><head></head><body><script>\n"
        f"window.__PRERENDERED_STATE__= {body};\nwindow.__TAURUS__= [];\n</script></body></html>\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{out} ({out.stat().st_size} B)")
    return 0


# --- Adresowo -------------------------------------------------------------------------

ADRESOWO_OUT = ROOT / "tests" / "fixtures" / "adresowo"
RECAPTCHA = '<div class="g-recaptcha" data-sitekey="fixture" data-badge="inline"></div>'


def _short(text: str, n: int = 300) -> str:
    text = PHONE_RE.sub(FAKE_PHONE, text)
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def adresowo_trim(html: str, items: int, ids: set[str]) -> str:
    from selectolax.lexbor import LexborHTMLParser

    t = LexborHTMLParser(html)
    for n in t.css("svg, picture source, style"):
        n.decompose()
    canon = t.css_first('link[rel="canonical"]')
    head = canon.html if canon is not None else ""
    cards = t.css("div[data-offer-card]")
    detail = canon is not None and "/o/" in (canon.attributes.get("href") or "")
    if not detail:
        keep = [c for c in cards if c.attributes.get("data-id") in ids] if ids else cards[:items]

        def short_p(m: re.Match[str]) -> str:
            text = html_lib.escape(_short(html_lib.unescape(m.group(2)).strip()), quote=False)
            return f"{m.group(1)}{text}{m.group(3)}"

        total = re.search(r"re\.totalOffers\s*=\s*\d+;", html)
        nxt = t.css_first('a[data-track="pagination-next"]')
        body = "\n".join([
            f"<script>{total.group(0) if total else ''}</script>", RECAPTCHA,
            *(re.sub(r"(<p[^>]*>)([^<]{200,})(</p>)", short_p, c.html or "") for c in keep),
            nxt.html if nxt is not None else "",
        ])  # fmt: skip
        return f"<!DOCTYPE html><html><head>{head}</head><body>\n{body}\n</body></html>\n"
    lds = []
    for sc in t.css('script[type="application/ld+json"]'):
        data = json.loads(sc.text())
        for node in data.get("@graph") or []:
            if node.get("@type") == "Place" and node.get("description"):
                node["description"] = _short(node["description"], 400)
        lds.append(json.dumps(data, ensure_ascii=False, indent=1))
    hdr = t.css_first("header#offer-navigation")
    facts = [
        li.html or "" for li in t.css("li")
        if re.match(r"^\s*(Opłaty|Kaucja|Oferta)", li.text(separator=" ", strip=True))
        and len(li.text()) < 200
    ]  # fmt: skip
    link = t.css_first('a[href^="/biuro-nieruchomosci/firma/"]')
    agency = f"<p>Twoja wiadomość trafi do biura nieruchomości: {link.html}</p>" if link else ""
    seller = ""
    for marker in ("Ogłoszenie biura nieruchomości", "Oferta bezpośrednio od właściciela"):
        if marker in t.body.text():
            seller = f"<p>{marker}</p>"
    body = "\n".join([
        *(f'<script type="application/ld+json">{x}</script>' for x in lds),
        hdr.html if hdr is not None else "", RECAPTCHA, "<ul>", *facts, "</ul>", seller, agency,
    ])  # fmt: skip
    return f"<!DOCTYPE html><html><head>{head}</head><body>\n{body}\n</body></html>\n"


def adresowo_main(a: argparse.Namespace) -> int:
    if a.from_html is not None:
        html = a.from_html.read_text(encoding="utf-8")
    else:
        detail = "/o/" in a.url
        with Fetcher(Scan()) as f:
            html = f.get(a.url, portal="adresowo",
                         expect="GeoCoordinates" if detail else "data-offer-card")  # fmt: skip
    ids = set(a.ids.split(",")) if a.ids else set()
    ADRESOWO_OUT.mkdir(parents=True, exist_ok=True)
    out = ADRESOWO_OUT / f"{a.name}.html"
    out.write_text(adresowo_trim(html, a.items, ids), encoding="utf-8", newline="\n")
    print(f"{out} ({out.stat().st_size} B)")
    return 0


# --- Oferty.net -----------------------------------------------------------------------

OFERTY_OUT = ROOT / "tests" / "fixtures" / "oferty_net"


def oferty_trim(html: str, items: int, ids: set[str]) -> str:
    from selectolax.lexbor import LexborHTMLParser

    t = LexborHTMLParser(html)
    canon = t.css_first('link[rel="canonical"]')
    nxt = t.css_first('link[rel="next"]')
    head = "".join(x.html or "" for x in (canon, nxt) if x is not None)
    marker = '<select name="ps[transaction]" id="ps_transaction"></select>'
    if t.css_first("div.baseParam") is None:
        rows = t.css("tr.property")
        if ids:
            rows = [r for r in rows if (r.attributes.get("id") or "")[3:] in ids]
        else:
            rows = rows[:items]
        for r in rows:
            if "onclick" in r.attrs:
                del r.attrs["onclick"]
        total = re.search(r"Znaleziono\s*<b>[^<]*</b>\s*ofert", html)
        body = "\n".join([
            marker, f"<div>{total.group(0) if total else ''}</div>", "<table><tbody>",
            *(r.html or "" for r in rows), "</tbody></table>",
        ])  # fmt: skip
        return f"<!DOCTYPE html><html><head>{head}</head><body>\n{body}\n</body></html>\n"
    desc = t.css_first("#description")
    if desc is not None:
        text = html_lib.escape(_short(desc.text(separator=" ", strip=True), 400), quote=False)
        desc_html = f'<div class="description" id="description"><p>{text}</p></div>'
    else:
        desc_html = ""
    private = re.search(r"new Advert\('\d+',\s*'[a-z]+',\s*'dodane", html) is not None
    card = ""
    company = t.css_first("span.propertyCompanyName")
    if company is not None:
        card += company.html or ""
    if t.css_first("span.propertyName") is not None:
        card += f'<span class="propertyName">{"Jan" if private else "Anna Agentka"}</span>'
    phones = t.css_first("span.propertyCompanyPhones span.visible-contact")
    if phones is not None:
        n = max(1, len(re.findall(r"<br", phones.html or "")))
        fake = ["+48 600 100 200", "22 100 20 30"][:n]
        lines = "".join(f'<span class="phonesIcon"></span>{x}<br>' for x in fake)
        card += ('<span class="propertyCompanyPhones"><span class="visible-contact">'
                 f"{lines}</span></span>")  # fmt: skip
    advert = re.search(r"new Advert\('\d+',\s*'[a-z]+',\s*'[^']+'", html)
    mp = t.css_first("#property-map")
    keep = [t.css_first(sel) for sel in ("div.header", "div.param")]
    for dl in keep[1].css("script") if keep[1] is not None else []:
        dl.decompose()
    base = t.css_first("div.baseParam")
    body = "\n".join([
        *(x.html or "" for x in keep if x is not None), desc_html, base.html or "",
        f'<div class="ownerInformationCard">{card}</div>',
        (mp.html or "") if mp is not None else "",
        f"<script>var advert = {advert.group(0)}, '');</script>" if advert else "",
    ])  # fmt: skip
    return f"<!DOCTYPE html><html><head>{head}</head><body>\n{body}\n</body></html>\n"


def oferty_main(a: argparse.Namespace) -> int:
    if a.from_html is not None:
        html = a.from_html.read_text(encoding="utf-8")
    else:
        detail = "/szukaj" not in a.url
        expect = 'class="baseParam"' if detail else 'id="ps_transaction"'
        with Fetcher(Scan()) as f:
            html = f.get(a.url, portal="oferty_net", expect=expect)
    ids = set(a.ids.split(",")) if a.ids else set()
    OFERTY_OUT.mkdir(parents=True, exist_ok=True)
    out = OFERTY_OUT / f"{a.name}.html"
    out.write_text(oferty_trim(html, a.items, ids), encoding="utf-8", newline="\n")
    print(f"{out} ({out.stat().st_size} B)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?")
    ap.add_argument("name")
    ap.add_argument("--items", type=int, default=5)
    ap.add_argument("--from-json", type=Path, help="zapisany __NEXT_DATA__ zamiast pobierania")
    ap.add_argument("--portal", choices=["otodom", "olx", "adresowo", "oferty_net"],
                    default="otodom")  # fmt: skip
    ap.add_argument("--from-html", type=Path, help="OLX/Adresowo: zapisana strona")
    ap.add_argument("--ids", help="OLX/Adresowo: ID ogłoszeń z wyników (po przecinku)")
    a = ap.parse_args()
    if a.portal == "olx":
        return olx_main(a)
    if a.portal == "adresowo":
        return adresowo_main(a)
    if a.portal == "oferty_net":
        return oferty_main(a)
    if a.from_json is not None:
        raw = a.from_json.read_text(encoding="utf-8")
    else:
        if not a.url:
            ap.error("podaj URL albo --from-json")
        with Fetcher(Scan()) as f:
            html = f.get(a.url, portal="otodom", expect="__NEXT_DATA__")
        m = NEXT_RE.search(html)
        if not m:
            print("brak __NEXT_DATA__", file=sys.stderr)
            return 1
        raw = m.group(1)
    data = trim(json.loads(raw), a.items)
    OUT.mkdir(parents=True, exist_ok=True)
    body = json.dumps(data, ensure_ascii=False, indent=1)
    out = OUT / f"{a.name}.html"
    out.write_text(
        f'<!DOCTYPE html><html><head></head><body><script id="__NEXT_DATA__" '
        f'type="application/json">{body}</script></body></html>\n',
        encoding="utf-8",
        newline="\n",
    )
    print(f"{out} ({out.stat().st_size} B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
