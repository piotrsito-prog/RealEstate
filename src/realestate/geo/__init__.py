"""Geolokalizacja: odległości i geokodowanie Nominatim (GEO-01)."""

from .distance import haversine_m
from .nominatim import (
    GeocodeBudgetExceeded,
    Geocoder,
    GeocodeUnavailable,
    GeoResult,
)

__all__ = [
    "GeoResult",
    "GeocodeBudgetExceeded",
    "GeocodeUnavailable",
    "Geocoder",
    "haversine_m",
]
