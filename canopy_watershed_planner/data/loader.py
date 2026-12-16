"""Cached loaders for the strictly synthetic Veridian Valley datasets."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent


def _load_json(filename: str) -> dict[str, Any]:
    path = DATA_DIR / filename
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def load_parcels() -> list[dict[str, Any]]:
    """Return synthetic planting parcel records."""
    return list(_load_json("parcels.json")["parcels"])


@lru_cache(maxsize=1)
def load_species_catalog() -> dict[str, Any]:
    """Return synthetic native species records and prohibited invasive species list."""
    raw = _load_json("native_species.json")
    return {
        "species": list(raw["species"]),
        "prohibited_invasive_species": list(raw["prohibited_invasive_species"]),
    }


@lru_cache(maxsize=1)
def load_watershed_data() -> dict[str, Any]:
    """Return synthetic watershed reservoir, groundwater, and drought ordinance data."""
    return _load_json("watershed.json")


@lru_cache(maxsize=1)
def load_rebate_applications() -> list[dict[str, Any]]:
    """Return synthetic resident tree-planting rebate applications."""
    return list(_load_json("rebates.json")["applications"])
