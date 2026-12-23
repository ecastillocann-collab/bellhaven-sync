"""Address, name, and care-type normalization used by the matcher."""
from __future__ import annotations

import re

STREET_TOKENS = {
    "street": "st", "st": "st",
    "avenue": "ave", "ave": "ave", "av": "ave",
    "road": "rd", "rd": "rd",
    "boulevard": "blvd", "blvd": "blvd",
    "lane": "ln", "ln": "ln",
    "drive": "dr", "dr": "dr",
    "pike": "pike", "pk": "pike",
    "court": "ct", "ct": "ct",
    "place": "pl", "pl": "pl",
    "circle": "cir", "cir": "cir",
    "highway": "hwy", "hwy": "hwy",
    "parkway": "pkwy", "pkwy": "pkwy",
    "terrace": "ter", "ter": "ter",
    "trail": "trl", "trl": "trl",
    "way": "way",
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
    "n": "n", "s": "s", "e": "e", "w": "w", "ne": "ne", "nw": "nw", "se": "se", "sw": "sw",
}

PO_BOX_RE = re.compile(r"^\s*(p\.?\s*o\.?\s*box|post\s+office\s+box)\b", re.I)

CARE_TYPE_MAP = {
    "short-term rehabilitation & nursing": "Skilled Nursing",
    "short-term rehabilitation and nursing": "Skilled Nursing",
    "short-term rehab & nursing": "Skilled Nursing",
    "skilled nursing": "Skilled Nursing",
    "memory support": "Memory Care",
    "memory care": "Memory Care",
    "assisted living": "Assisted Living",
    "independent living": "Independent Living",
}


def is_po_box(street: str) -> bool:
    return bool(PO_BOX_RE.match(street or ""))


def normalize_street(street: str) -> str:
    s = (street or "").lower().replace(".", " ").replace(",", " ").replace("#", " ")
    tokens = [STREET_TOKENS.get(t, t) for t in s.split()]
    return " ".join(tokens)


def normalize_city(city: str) -> str:
    return " ".join((city or "").lower().replace(".", "").split())


def normalize_state(state: str) -> str:
    return (state or "").strip().upper()


def normalize_zip(z: str) -> str:
    digits = re.sub(r"\D", "", z or "")
    return digits[:5]


def normalize_name(name: str) -> str:
    s = (name or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def normalize_phone(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")[-10:]


def map_care_type(offering: str) -> str:
    return CARE_TYPE_MAP.get((offering or "").strip().lower(), offering)


def mapped_care_types(offerings: list[str]) -> set[str]:
    return {map_care_type(o) for o in offerings if o}
