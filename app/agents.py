"""Specialist agents. Each agent looks at the candidate systems from one point of view.

An agent can VETO a system (a hard constraint it cannot accept, with the reason) and MEASURES
one or more criteria (a number per system, plus whether lower or higher is better).
Agents never see each other's results; the coordinator combines them.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .catalog import System, component_types, regions
from .schemas import ProjectRequest


@dataclass
class Criterion:
    key: str             # matches a priority name
    label: str
    unit: str
    lower_is_better: bool
    values: dict[str, float]


@dataclass
class AgentReport:
    agent: str
    role: str
    vetoes: dict[str, list[str]] = field(default_factory=dict)
    criteria: list[Criterion] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def veto(self, system_id: str, reason: str) -> None:
        self.vetoes.setdefault(system_id, []).append(reason)


# ---------- shared project geometry ----------

def component_area_m2(req: ProjectRequest) -> float:
    """Area of this component in one module (walls net of 15% openings)."""
    if req.component_type == "wall_panel":
        return 2 * (req.module_length_m + req.module_width_m) * req.module_height_m * 0.85
    return req.module_length_m * req.module_width_m


def is_imported(system: System, region: str) -> bool:
    return system.availability.get(region, 0.0) < regions()["import_threshold"]


def regional_cost_m2(system: System, region: str) -> float:
    r = regions()
    cost = system.cost_usd_m2 * r["regions"][region]["cost_factor"]
    if is_imported(system, region):
        cost *= 1 + r["import_cost_uplift"]
    return cost


def effective_lead_weeks(system: System, region: str) -> int:
    extra = regions()["import_extra_weeks"] if is_imported(system, region) else 0
    return system.lead_time_weeks + extra


# ---------- agents ----------

def cost_agent(req: ProjectRequest, cands: list[System]) -> AgentReport:
    rep = AgentReport("Cost agent", "Keeps the material budget low for the chosen region")
    area = component_area_m2(req)
    vals = {}
    for s in cands:
        c = regional_cost_m2(s, req.region)
        vals[s.id] = round(c, 1)
        if req.max_cost_usd_m2 and c > req.max_cost_usd_m2:
            rep.veto(s.id, f"material cost {c:.0f} USD/m2 exceeds the budget of {req.max_cost_usd_m2:.0f} USD/m2")
        if is_imported(s, req.region):
            rep.notes.append(f"{s.id} would be imported into {regions()['regions'][req.region]['label']}: "
                             f"+{regions()['import_cost_uplift']:.0%} cost included")
    rep.criteria.append(Criterion("cost", "Material cost", "USD/m2", True, vals))
    rep.notes.append(f"Component area per module: {area:.1f} m2. Costs are indicative material costs, not installed prices.")
    return rep


def sustainability_agent(req: ProjectRequest, cands: list[System]) -> AgentReport:
    rep = AgentReport("Sustainability agent", "Minimises embodied carbon and maximises end-of-life recovery")
    carbon, circ = {}, {}
    for s in cands:
        carbon[s.id] = round(s.carbon_kg_m2, 1)
        circ[s.id] = round(s.recyclable_share * 100, 0)
        if req.max_carbon_kg_m2 and s.carbon_kg_m2 > req.max_carbon_kg_m2:
            rep.veto(s.id, f"embodied carbon {s.carbon_kg_m2:.0f} kgCO2e/m2 exceeds the cap of {req.max_carbon_kg_m2:.0f}")
        if s.biogenic_kg_m2 > 0:
            rep.notes.append(f"{s.id} stores about {s.biogenic_kg_m2:.0f} kgCO2/m2 of biogenic carbon in timber "
                             "(reported separately, not subtracted)")
    rep.criteria.append(Criterion("carbon", "Embodied carbon (A1-A3)", "kgCO2e/m2", True, carbon))
    rep.criteria.append(Criterion("circularity", "Recoverable at end of life", "% of mass", False, circ))
    return rep


def structural_agent(req: ProjectRequest, cands: list[System]) -> AgentReport:
    rep = AgentReport("Structural agent", "Keeps each module liftable and transportable and checks spans")
    ctype = component_types()[req.component_type]
    area = component_area_m2(req)
    budget_kg = req.max_module_mass_t * 1000 * ctype["mass_budget_share"]
    span = req.required_span_m or req.module_width_m
    vals = {}
    for s in cands:
        mass = s.mass_kg_m2 * area
        vals[s.id] = round(mass, 0)
        if mass > budget_kg:
            rep.veto(s.id, f"adds {mass / 1000:.1f} t per module, above its {budget_kg / 1000:.1f} t share "
                           f"({ctype['mass_budget_share']:.0%}) of the {req.max_module_mass_t:.0f} t module limit")
        if ctype["span"] and s.max_span_m is not None and span > s.max_span_m:
            rep.veto(s.id, f"spans up to {s.max_span_m} m, but {span} m is required")
    rep.criteria.append(Criterion("weight", "Mass added to one module", "kg/module", True, vals))
    rep.notes.append(f"Mass budget for this component: {budget_kg / 1000:.1f} t per module.")
    return rep


def compliance_agent(req: ProjectRequest, cands: list[System]) -> AgentReport:
    rep = AgentReport("Compliance & durability agent", "Checks fire, thermal and acoustic targets and long-term durability")
    ctype = component_types()[req.component_type]
    dur = {}
    for s in cands:
        if s.fire_minutes < req.required_fire_minutes:
            rep.veto(s.id, f"fire resistance about {s.fire_minutes} min, {req.required_fire_minutes} min required")
        if ctype["thermal"] and req.max_u_value and s.u_value is not None and s.u_value > req.max_u_value:
            rep.veto(s.id, f"U-value {s.u_value:.3f} W/m2K is above the limit of {req.max_u_value} W/m2K")
        if req.min_acoustic_rw_db and s.acoustic_rw_db is not None and s.acoustic_rw_db < req.min_acoustic_rw_db:
            rep.veto(s.id, f"sound insulation Rw {s.acoustic_rw_db} dB, {req.min_acoustic_rw_db} dB required")
        # durability index 0-100: design life (60%) and low moisture risk (40%)
        dur[s.id] = round(0.6 * min(s.design_life_years, 100) + 0.4 * (5 - s.moisture_risk) / 4 * 100, 0)
    rep.criteria.append(Criterion("durability", "Durability index", "points out of 100", False, dur))
    rep.notes.append("Fire, acoustic and U-values are typical figures for these build-ups, not certified test results.")
    return rep


def supply_chain_agent(req: ProjectRequest, cands: list[System]) -> AgentReport:
    rep = AgentReport("Supply-chain agent", "Makes sure materials arrive before factory production starts")
    speed = {}
    for s in cands:
        weeks = effective_lead_weeks(s, req.region)
        if weeks > req.weeks_until_factory_start:
            rep.veto(s.id, f"needs about {weeks} weeks to arrive in "
                           f"{regions()['regions'][req.region]['label']}, only {req.weeks_until_factory_start} available")
        # speed index 0-100: lead time (70%) and how well the system suits factory production (30%)
        speed[s.id] = round(0.7 * max(0.0, 100 - weeks * 5) + 0.3 * s.factory_fit / 5 * 100, 0)
    rep.criteria.append(Criterion("speed", "Speed index (lead time + factory fit)", "points out of 100", False, speed))
    return rep


AGENTS = (cost_agent, sustainability_agent, structural_agent, compliance_agent, supply_chain_agent)
