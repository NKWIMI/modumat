"""Loads the material and system data and derives per-m2 metrics from the layers.

Every derived number can be traced back to a layer: mass = thickness x density (or the stated kg/m2),
carbon = mass x carbon factor, U-value = 1 / (surface resistances + sum of layer resistances).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"
SURFACE_RESISTANCE = 0.17  # Rsi + Rse for a wall, m2.K/W (ISO 6946 typical)


@dataclass
class LayerResult:
    material: str
    name: str
    mass_kg_m2: float
    carbon_kg_m2: float
    biogenic_kg_m2: float
    cost_usd_m2: float
    resistance: float | None  # m2.K/W, None for framing layers


@dataclass
class System:
    id: str
    type: str
    name: str
    fire_minutes: int
    lead_time_weeks: int
    factory_fit: int
    moisture_risk: int
    design_life_years: int
    availability: dict[str, float]
    acoustic_rw_db: int | None = None
    max_span_m: float | None = None
    layers: list[LayerResult] = field(default_factory=list)
    mass_kg_m2: float = 0.0
    carbon_kg_m2: float = 0.0
    biogenic_kg_m2: float = 0.0
    cost_usd_m2: float = 0.0
    recyclable_share: float = 0.0
    thickness_mm: float = 0.0
    u_value: float | None = None


def _load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def materials() -> dict:
    return _load("materials.json")["materials"]


@lru_cache(maxsize=1)
def regions() -> dict:
    return _load("regions.json")


@lru_cache(maxsize=1)
def component_types() -> dict:
    return _load("systems.json")["component_types"]


def build_system(raw: dict) -> System:
    mats = materials()
    s = System(**{k: raw.get(k) for k in (
        "id", "type", "name", "fire_minutes", "lead_time_weeks", "factory_fit", "moisture_risk",
        "design_life_years", "availability", "acoustic_rw_db", "max_span_m")})
    resistance_total = 0.0
    recyclable_mass = 0.0
    for layer in raw["layers"]:
        m = mats[layer["material"]]
        if "thickness_mm" in layer:
            t = layer["thickness_mm"] / 1000.0
            mass = t * m["density"]
            r = t / m["conductivity"] * layer.get("bridging", 1.0)
            resistance_total += r
            s.thickness_mm += layer["thickness_mm"]
        else:
            mass = layer["kg_m2"]
            r = None
        lr = LayerResult(layer["material"], m["name"], mass, mass * m["carbon"], mass * m["biogenic"],
                         mass * m["cost"], r)
        s.layers.append(lr)
        s.mass_kg_m2 += mass
        s.carbon_kg_m2 += lr.carbon_kg_m2
        s.biogenic_kg_m2 += lr.biogenic_kg_m2
        s.cost_usd_m2 += lr.cost_usd_m2
        recyclable_mass += mass * m["recyclable"]
    s.recyclable_share = recyclable_mass / s.mass_kg_m2 if s.mass_kg_m2 else 0.0
    if component_types()[s.type]["thermal"]:
        s.u_value = 1.0 / (SURFACE_RESISTANCE + resistance_total)
    return s


@lru_cache(maxsize=1)
def systems() -> tuple[System, ...]:
    return tuple(build_system(r) for r in _load("systems.json")["systems"])


def systems_of_type(component_type: str) -> list[System]:
    return [s for s in systems() if s.type == component_type]
