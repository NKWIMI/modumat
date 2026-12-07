"""The coordinator turns the agents' reports into one recommendation.

1. Any agent's veto removes a system (with the reason kept for the explanation).
2. Each criterion is scaled 0-1 across the remaining systems (1 = best).
3. Scores are weighted by the project's priorities.
4. For each agent we record its favourite and how much the winner concedes on its criterion.
5. A sensitivity check tells whether the winner changes if one priority is doubled or ignored.
"""
from __future__ import annotations

from .agents import AGENTS, AgentReport, Criterion, component_area_m2, effective_lead_weeks, is_imported, regional_cost_m2
from .catalog import System, component_types, regions, systems_of_type
from .schemas import CRITERIA, ProjectRequest


def _normalise(c: Criterion, ids: list[str]) -> dict[str, float]:
    vals = [c.values[i] for i in ids]
    lo, hi = min(vals), max(vals)
    if hi == lo:
        return {i: 1.0 for i in ids}
    return {i: ((hi - c.values[i]) if c.lower_is_better else (c.values[i] - lo)) / (hi - lo) for i in ids}


def _rank(norm: dict[str, dict[str, float]], weights: dict[str, float], ids: list[str]) -> list[tuple[str, float]]:
    total = sum(weights.values()) or 1.0
    scored = [(i, sum(weights[k] * norm[k][i] for k in norm) / total) for i in ids]
    return sorted(scored, key=lambda x: (-x[1], x[0]))


def _pareto(ids: list[str], crits: dict[str, Criterion]) -> list[str]:
    keys = ["cost", "carbon", "weight", "speed"]

    def better_or_equal(a, b, k):
        c = crits[k]
        return c.values[a] <= c.values[b] if c.lower_is_better else c.values[a] >= c.values[b]

    front = []
    for a in ids:
        dominated = any(
            all(better_or_equal(b, a, k) for k in keys) and any(not better_or_equal(a, b, k) for k in keys)
            for b in ids if b != a)
        if not dominated:
            front.append(a)
    return front


def system_card(s: System, req: ProjectRequest) -> dict:
    area = component_area_m2(req)
    return {
        "id": s.id, "name": s.name,
        "cost_usd_m2": round(regional_cost_m2(s, req.region), 1),
        "carbon_kg_m2": round(s.carbon_kg_m2, 1),
        "biogenic_kg_m2": round(s.biogenic_kg_m2, 1),
        "mass_kg_m2": round(s.mass_kg_m2, 1),
        "mass_per_module_kg": round(s.mass_kg_m2 * area),
        "carbon_per_module_kg": round(s.carbon_kg_m2 * area),
        "cost_per_module_usd": round(regional_cost_m2(s, req.region) * area),
        "u_value": round(s.u_value, 3) if s.u_value is not None else None,
        "fire_minutes": s.fire_minutes,
        "acoustic_rw_db": s.acoustic_rw_db,
        "max_span_m": s.max_span_m,
        "lead_time_weeks": effective_lead_weeks(s, req.region),
        "imported": is_imported(s, req.region),
        "recyclable_pct": round(s.recyclable_share * 100),
        "thickness_mm": round(s.thickness_mm),
        "layers": [{"material": l.name, "mass_kg_m2": round(l.mass_kg_m2, 1),
                    "carbon_kg_m2": round(l.carbon_kg_m2, 1)} for l in s.layers],
    }


def recommend(req: ProjectRequest) -> dict:
    cands = systems_of_type(req.component_type)
    reports: list[AgentReport] = [agent(req, cands) for agent in AGENTS]
    crits = {c.key: c for r in reports for c in r.criteria}

    vetoes: dict[str, list[dict]] = {}
    for r in reports:
        for sid, reasons in r.vetoes.items():
            vetoes.setdefault(sid, []).extend({"agent": r.agent, "reason": x} for x in reasons)
    feasible = [s.id for s in cands if s.id not in vetoes]
    by_id = {s.id: s for s in cands}

    result = {
        "project": req.model_dump(),
        "component_label": component_types()[req.component_type]["label"],
        "region_label": regions()["regions"][req.region]["label"],
        "component_area_m2": round(component_area_m2(req), 1),
        "agents": [{"agent": r.agent, "role": r.role, "vetoes": r.vetoes, "notes": sorted(set(r.notes)),
                    "criteria": [{"key": c.key, "label": c.label, "unit": c.unit,
                                  "lower_is_better": c.lower_is_better, "values": c.values} for c in r.criteria]}
                   for r in reports],
        "vetoed": {sid: {"name": by_id[sid].name, "reasons": v} for sid, v in vetoes.items()},
        "candidates": {s.id: system_card(s, req) for s in cands},
    }

    if not feasible:
        closest = sorted(cands, key=lambda s: (len(vetoes[s.id]), s.id))[0]
        result.update(status="no_feasible_option", ranking=[], winner=None, closest=closest.id,
                      message=(f"No {result['component_label'].lower()} meets every requirement. "
                               f"Closest: {closest.id} ({closest.name}), blocked by "
                               + "; ".join(v["reason"] for v in vetoes[closest.id]) + "."))
        return result

    weights = {k: getattr(req.priorities, k) for k in CRITERIA}
    if sum(weights.values()) == 0:
        weights = {k: 1.0 for k in CRITERIA}
    norm = {k: _normalise(crits[k], feasible) for k in CRITERIA}
    ranking = _rank(norm, weights, feasible)
    winner = ranking[0][0]
    total_w = sum(weights.values())

    contributions = {k: round(weights[k] * norm[k][winner] / total_w, 3) for k in CRITERIA}
    negotiation = []
    for r in reports:
        for c in r.criteria:
            fav = min(feasible, key=lambda i: (c.values[i], i)) if c.lower_is_better \
                else max(feasible, key=lambda i: (c.values[i], i))
            w, f = c.values[winner], c.values[fav]
            if fav == winner or w == f:
                concession = 0.0
            else:
                concession = round(abs(w - f) / (abs(f) if f else 1) * 100, 1)
            negotiation.append({"agent": r.agent, "criterion": c.key, "label": c.label, "unit": c.unit,
                                "favourite": fav, "favourite_value": f, "winner_value": w,
                                "agrees": fav == winner, "concession_pct": concession,
                                "weight": weights[c.key]})

    sensitivity = []
    for k in CRITERIA:
        for label, factor in (("doubled", 2.0), ("ignored", 0.0)):
            if weights[k] == 0 and factor == 0.0:
                continue
            w2 = dict(weights)
            w2[k] = weights[k] * factor if weights[k] else (1.0 if factor else 0.0)
            new_winner = _rank(norm, w2, feasible)[0][0]
            if new_winner != winner:
                sensitivity.append({"criterion": k, "change": label, "new_winner": new_winner})

    result.update(
        status="ok",
        ranking=[{"id": i, "name": by_id[i].name, "score": round(sc * 100, 1),
                  "scores": {k: round(norm[k][i] * 100) for k in CRITERIA}} for i, sc in ranking],
        winner=winner,
        runner_up=ranking[1][0] if len(ranking) > 1 else None,
        weights=weights,
        contributions=contributions,
        negotiation=negotiation,
        pareto_front=_pareto(feasible, crits),
        sensitivity=sensitivity,
        robust=not sensitivity,
    )
    return result
