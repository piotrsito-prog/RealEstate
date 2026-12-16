"""Układy współrzędnych: PUWG 1992 (EPSG:2180, RCN) → WGS84 (RCN-01)."""

from __future__ import annotations

from functools import cache

from pyproj import Transformer


@cache
def _puwg92_to_wgs84() -> Transformer:
    # always_xy: wejście (wschód, północ), wyjście (długość, szerokość) — niezależnie od
    # kolejności osi w definicji EPSG (dla 2180 formalnie: północ, wschód)
    return Transformer.from_crs(2180, 4326, always_xy=True)


def puwg92_to_wgs84(easting: float, northing: float) -> tuple[float, float]:
    """Punkt EPSG:2180 → (lat, lon) WGS84."""
    lon, lat = _puwg92_to_wgs84().transform(easting, northing)
    return lat, lon
