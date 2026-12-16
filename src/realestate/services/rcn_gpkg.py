"""Import paczki RCN w formacie GeoPackage (RCN-01, `rcn-sync --file`).

GeoPackage to baza SQLite: tabela obiektów z `gpkg_contents` (`data_type = 'features'`),
kolumna geometrii z `gpkg_geometry_columns`, geometria = nagłówek GPKG + WKB. Szukamy tabeli
lokali (kolumna `LOK_FUNKCJA`); pola mają te same nazwy co w WFS `ms:lokale`. Punkt w
EPSG:2180 (WKB: wschód, północ) przeliczany na WGS84; EPSG:4326 — bez przeliczenia.
"""

from __future__ import annotations

import sqlite3
import struct
from collections.abc import Iterator
from pathlib import Path

from realestate.geo.crs import puwg92_to_wgs84

from .rcn import RcnError, RcnRecord, record_from_props

_ENVELOPE_BYTES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


def parse_point(blob: bytes | None) -> tuple[float, float] | None:
    """Geometria GPKG → (x, y) punktu (pierwszy punkt wielopunktu); inna/pusta → None."""
    if not blob or len(blob) < 8 or blob[:2] != b"GP":
        return None
    flags = blob[3]
    if flags & 0b10000:  # pusta geometria
        return None
    env = _ENVELOPE_BYTES.get((flags >> 1) & 0b111)
    if env is None:
        return None
    return _wkb_point(blob[8 + env :])


def _wkb_point(wkb: bytes) -> tuple[float, float] | None:
    if len(wkb) < 5:
        return None
    bo = "<" if wkb[0] == 1 else ">"
    (gtype,) = struct.unpack(bo + "I", wkb[1:5])
    base = gtype & 0xFFFF
    base = base % 1000 if base < 4000 else base  # ISO Z/M/ZM: 1001, 2001, 3001
    if gtype & 0x20000000:  # EWKB z SRID
        wkb = wkb[:5] + wkb[9:]
    if base == 1:
        if len(wkb) < 21:
            return None
        x, y = struct.unpack(bo + "dd", wkb[5:21])
        return x, y
    if base == 4:  # MultiPoint: liczba, potem punkty jako osobne WKB
        (n,) = struct.unpack(bo + "I", wkb[5:9])
        return _wkb_point(wkb[9:]) if n else None
    return None


def _features_table(con: sqlite3.Connection) -> tuple[str, str, int]:
    """(tabela, kolumna geometrii, srs_id) tabeli lokali."""
    rows = con.execute(
        "SELECT c.table_name, g.column_name, g.srs_id FROM gpkg_contents c "
        "JOIN gpkg_geometry_columns g ON g.table_name = c.table_name "
        "WHERE c.data_type = 'features'"
    ).fetchall()
    for table, geom, srs in rows:
        cols = {r[1].upper() for r in con.execute(f'PRAGMA table_info("{table}")')}
        if "LOK_FUNKCJA" in cols:
            return table, geom, int(srs)
    raise RcnError("Plik GeoPackage nie zawiera tabeli lokali (kolumna LOK_FUNKCJA)")


def read_records(path: Path | str) -> Iterator[RcnRecord]:
    """Rekordy lokali z pliku (wszystkie — filtr powiatu, funkcji i okna przy zapisie)."""
    p = Path(path)
    if not p.is_file():
        raise RcnError(f"Brak pliku: {p}")
    try:
        con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as e:
        raise RcnError(f"Nie można otworzyć pliku {p}: {e}") from e
    try:
        try:
            table, geom, srs = _features_table(con)
        except sqlite3.DatabaseError as e:
            raise RcnError(f"{p} nie jest plikiem GeoPackage: {e}") from e
        if srs not in (2180, 4326):
            raise RcnError(f"Nieobsługiwany układ współrzędnych EPSG:{srs} (oczekiwano 2180)")
        cur = con.execute(f'SELECT * FROM "{table}"')
        names = [d[0] for d in cur.description]
        for row in cur:
            props = dict(zip(names, row, strict=True))
            xy = parse_point(props.pop(geom, None))
            point = None
            if xy is not None:
                point = puwg92_to_wgs84(*xy) if srs == 2180 else (xy[1], xy[0])
            yield record_from_props({k: _text(v) for k, v in props.items()}, point)
    finally:
        con.close()


def _text(v: object) -> str | None:
    return None if v is None or isinstance(v, bytes) else str(v)
