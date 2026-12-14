"""Zapisz przyciętą stronę portalu jako fixture testu (bez sieci w testach).

    uv run python scripts/capture_fixture.py URL NAZWA [--items 5]
    uv run python scripts/capture_fixture.py --from-json PLIK.json NAZWA   # bez sieci

`--from-json` — już pobrany `__NEXT_DATA__` (JSON), np. z weryfikacji na żywo, bez ponownego
zapytania do portalu.

Zapisuje `tests/fixtures/otodom/NAZWA.html` zawierający wyłącznie `<script id="__NEXT_DATA__">`:
wyniki wyszukiwania — pierwsze N pozycji, ogłoszenie — samo `ad`; bez zdjęć, z zanonimizowanymi
nazwiskami osób kontaktowych.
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?")
    ap.add_argument("name")
    ap.add_argument("--items", type=int, default=5)
    ap.add_argument("--from-json", type=Path, help="zapisany __NEXT_DATA__ zamiast pobierania")
    a = ap.parse_args()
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
