"""Polskie etykiety wartości wyliczeniowych (interfejs, wzory, tekst dla LLM)."""

from __future__ import annotations

RENOVATION_LABELS = {
    "full": "do remontu",
    "partial": "do odświeżenia",
    "ready": "do zamieszkania",
    "developer": "stan deweloperski",
}
MARKET_LABELS = {"secondary": "wtórny", "primary": "pierwotny"}
HEATING_LABELS = {
    "urban": "miejskie",
    "gas": "gazowe",
    "electric": "elektryczne",
    "boiler_room": "kotłownia",
    "tiled_stove": "piece kaflowe",
    "heat_pump": "pompa ciepła",
    "other": "inne",
}
SPLIT_LABELS = {"yes": "tak", "no": "nie", "uncertain": "niepewne"}  # CALC-11
