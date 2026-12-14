"""Pobieranie stron portali: HTTP, Playwright, wykrywanie blokad (SCAN-07, SCAN-08, SCAN-09)."""

from .blocking import FetchError, NotFound, PortalBlocked, detect_block
from .http import Fetcher

__all__ = ["FetchError", "Fetcher", "NotFound", "PortalBlocked", "detect_block"]
