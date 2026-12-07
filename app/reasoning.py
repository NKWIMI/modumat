"""Reasoning agent: turns the coordinator's numbers into an explanation a project team can act on.

If ANTHROPIC_API_KEY is set, a Claude model writes the explanation from the agents' reports only.
A checker then lists any number in the text that does not appear in the reports, so invented
figures are flagged. Without a key (or if the call fails), a rule-based explanation is used.
"""
from __future__ import annotations

import json
import os
import re

import httpx

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"

SYSTEM_PROMPT = """You are the reasoning agent of a decision-support tool for off-site (modular) construction.
Five specialist agents (cost, sustainability, structural, compliance & durability, supply chain) have
evaluated candidate component systems. You receive their reports as JSON.

Write a short recommendation for a project manager and a factory engineer, in plain English:
1. Recommendation: the winning system and the one main reason.
2. Why: the 2-4 numbers that decide it, compared with the runner-up.
3. Trade-offs: which agents had to concede and by how much (use the negotiation data).
4. Rejected options: one line each with the veto reason.
5. Check before deciding: what is uncertain (indicative data, sensitivity results) and what to verify.

Rules: use ONLY numbers that appear in the JSON, with their units. Do not invent standards, prices,
products or certifications. If the winner is not robust, say so clearly. Maximum 220 words."""


def _numbers_in(obj) -> set[float]:
    found: set[float] = set()
    if isinstance(obj, dict):
        for v in obj.values():
            found |= _numbers_in(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= _numbers_in(v)
    elif isinstance(obj, bool):
        pass
    elif isinstance(obj, (int, float)):
        found.add(round(float(obj), 1))
    elif isinstance(obj, str):
        found |= {round(float(x), 1) for x in re.findall(r"\d+(?:\.\d+)?", obj)}
    return found


def unverified_numbers(text: str, report: dict) -> list[str]:
    """Numbers in the explanation that cannot be found in the report (rounding tolerated)."""
    known = _numbers_in(report)
    bad = []
    for tok in re.findall(r"\d+(?:\.\d+)?", text):
        v = float(tok)
        if v <= 5 and "." not in tok:  # list numbering, small counts
            continue
        if not any(abs(v - k) <= max(0.051, 0.01 * abs(k)) for k in known):
            bad.append(tok)
    return sorted(set(bad), key=float)


def compact_report(result: dict) -> dict:
    """The part of the result the reasoning agent needs (keeps the prompt small)."""
    keep = {k: result.get(k) for k in ("component_label", "region_label", "status", "message", "winner",
                                       "runner_up", "ranking", "weights", "contributions", "negotiation",
                                       "vetoed", "pareto_front", "sensitivity", "robust")}
    ids = [r["id"] for r in result.get("ranking", [])][:3]
    keep["top_systems"] = {i: {k: v for k, v in result["candidates"][i].items() if k != "layers"} for i in ids}
    keep["requirements"] = {k: result["project"][k] for k in (
        "required_fire_minutes", "max_u_value", "max_module_mass_t", "weeks_until_factory_start", "region")}
    return keep


def rule_based_explanation(result: dict) -> str:
    if result["status"] != "ok":
        return result["message"] + " Relax that requirement or choose another region, schedule or module size."
    c = result["candidates"]
    w, ru = result["winner"], result.get("runner_up")
    win = c[w]
    if len(result["ranking"]) == 1:
        lines = [f"Recommendation: {w} – {win['name']}. It is the only option that meets every requirement."]
    else:
        top = max(result["contributions"].items(), key=lambda kv: kv[1])[0]
        lines = [f"Recommendation: {w} – {win['name']}. It scores best overall, driven mainly by {top}."]
    if ru:
        r = c[ru]
        lines.append(
            f"Compared with {ru} ({r['name']}): {win['cost_usd_m2']} vs {r['cost_usd_m2']} USD/m2, "
            f"{win['carbon_kg_m2']} vs {r['carbon_kg_m2']} kgCO2e/m2, "
            f"{win['mass_per_module_kg']} vs {r['mass_per_module_kg']} kg per module, "
            f"{win['lead_time_weeks']} vs {r['lead_time_weeks']} weeks lead time.")
    concessions = [n for n in result["negotiation"] if not n["agrees"] and n["weight"] > 0]
    if concessions:
        lines.append("Trade-offs: " + "; ".join(
            f"{n['agent']} preferred {n['favourite']} ({n['label'].lower()} {n['favourite_value']} vs "
            f"{n['winner_value']} {n['unit']})" for n in concessions) + ".")
    for sid, v in result["vetoed"].items():
        lines.append(f"Rejected {sid} ({v['name']}): {v['reasons'][0]['reason']}.")
    if result["robust"]:
        lines.append("The choice is robust: doubling or ignoring any single priority does not change it.")
    else:
        lines.append("Not robust: " + "; ".join(
            f"if {s['criterion']} is {s['change']}, {s['new_winner']} wins" for s in result["sensitivity"]) + ".")
    lines.append("Data are indicative (typical values, not certified ratings or supplier quotes): "
                 "confirm fire, thermal and cost figures with suppliers before deciding.")
    return "\n".join(lines)


def llm_explanation(result: dict, timeout: float = 40.0) -> dict | None:
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    model = os.getenv("MODUMAT_LLM_MODEL", DEFAULT_MODEL)
    report = compact_report(result)
    try:
        resp = httpx.post(API_URL, timeout=timeout, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model, "max_tokens": 700, "system": SYSTEM_PROMPT,
                  "messages": [{"role": "user", "content": json.dumps(report, ensure_ascii=False)}]})
        resp.raise_for_status()
        text = "".join(b.get("text", "") for b in resp.json().get("content", []) if b.get("type") == "text").strip()
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    if not text:
        return None
    return {"source": f"llm:{model}", "text": text, "unverified_numbers": unverified_numbers(text, report)}


def explain(result: dict, use_llm: bool = True) -> dict:
    if use_llm:
        out = llm_explanation(result)
        if out:
            return out
    text = rule_based_explanation(result)
    return {"source": "rules", "text": text, "unverified_numbers": []}
