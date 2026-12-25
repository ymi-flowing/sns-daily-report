"""The nine properties and the names each one goes by (data in properties.json)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).resolve().parent / "properties.json"


@dataclass(frozen=True)
class Property:
    code: str
    name: str
    region: str
    resman_names: tuple[str, ...]
    picker_label: str
    eq_name: str
    capex_column: str


def load_properties() -> dict[str, Property]:
    """Properties keyed by code, in the order of the file."""
    rows = json.loads(DATA.read_text(encoding="utf-8"))
    return {r["code"]: Property(**{**r, "resman_names": tuple(r["resman_names"])}) for r in rows}


def _normal(text: str) -> str:
    return " ".join(text.split()).casefold()


def matches_name(prop: Property, text: str) -> bool:
    """True if text is one of the property's ResMan names, ignoring case and extra spaces."""
    return _normal(text) in {_normal(n) for n in prop.resman_names}
