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
"""

from __future__ import annotations

import argparse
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?")
    ap.add_argument("name")
    ap.add_argument("--items", type=int, default=5)
    ap.add_argument("--from-json", type=Path, help="zapisany __NEXT_DATA__ zamiast pobierania")
    ap.add_argument("--portal", choices=["otodom", "olx"], default="otodom")
    ap.add_argument("--from-html", type=Path, help="OLX: zapisana strona zamiast pobierania")
    ap.add_argument("--ids", help="OLX: ID ogłoszeń z wyników (po przecinku)")
    a = ap.parse_args()
    if a.portal == "olx":
        return olx_main(a)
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
