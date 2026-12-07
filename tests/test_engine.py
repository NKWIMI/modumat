import pytest

from app.catalog import build_system, materials, systems, systems_of_type
from app.coordinator import recommend
from app.reasoning import compact_report, explain, rule_based_explanation, unverified_numbers
from app.schemas import ProjectRequest, Priorities


# ---------- catalog: every number traces back to the layers ----------

def test_every_system_has_positive_metrics():
    for s in systems():
        assert s.mass_kg_m2 > 0 and s.carbon_kg_m2 > 0 and s.cost_usd_m2 > 0
        assert 0 <= s.recyclable_share <= 1


def test_mass_and_carbon_follow_layers():
    raw = {"id": "T", "type": "wall_panel", "name": "test", "fire_minutes": 30, "lead_time_weeks": 1,
           "factory_fit": 3, "moisture_risk": 2, "design_life_years": 50, "availability": {"korea": 1},
           "layers": [{"material": "clt", "thickness_mm": 100}, {"material": "steel_lgs", "kg_m2": 10}]}
    s = build_system(raw)
    m = materials()
    assert s.mass_kg_m2 == pytest.approx(0.1 * m["clt"]["density"] + 10)
    assert s.carbon_kg_m2 == pytest.approx(0.1 * 470 * m["clt"]["carbon"] + 10 * m["steel_lgs"]["carbon"])
    assert s.biogenic_kg_m2 == pytest.approx(0.1 * 470 * m["clt"]["biogenic"])


def test_u_value_physics():
    raw = {"id": "T", "type": "wall_panel", "name": "t", "fire_minutes": 30, "lead_time_weeks": 1,
           "factory_fit": 3, "moisture_risk": 2, "design_life_years": 50, "availability": {"korea": 1},
           "layers": [{"material": "mineral_wool", "thickness_mm": 200}]}
    s = build_system(raw)
    assert s.u_value == pytest.approx(1 / (0.17 + 0.2 / 0.037), rel=1e-6)


def test_frames_have_no_u_value():
    assert all(s.u_value is None for s in systems_of_type("structural_frame"))


# ---------- agents and coordinator ----------

@pytest.mark.parametrize("ctype", ["wall_panel", "floor_slab", "roof_panel", "structural_frame"])
def test_default_projects_give_a_recommendation(ctype):
    r = recommend(ProjectRequest(component_type=ctype))
    assert r["status"] == "ok"
    assert r["winner"] == r["ranking"][0]["id"]
    assert r["winner"] not in r["vetoed"]
    assert set(r["pareto_front"]) <= {x["id"] for x in r["ranking"]}


def test_fire_requirement_vetoes_weak_systems():
    r = recommend(ProjectRequest(component_type="wall_panel", required_fire_minutes=60))
    for sid in ("W2", "W3"):
        assert any("fire" in v["reason"] for v in r["vetoed"][sid]["reasons"])
    assert r["candidates"][r["winner"]]["fire_minutes"] >= 60


def test_mass_limit_vetoes_heavy_concrete():
    r = recommend(ProjectRequest(component_type="wall_panel"))
    assert "W5" in r["vetoed"]
    assert r["vetoed"]["W5"]["reasons"][0]["agent"] == "Structural agent"


def test_span_check_for_floors():
    r = recommend(ProjectRequest(component_type="floor_slab", required_span_m=5.0, max_module_mass_t=40))
    assert any("span" in v["reason"] for v in r["vetoed"]["F3"]["reasons"])


def test_import_adds_cost_and_lead_time_in_drc():
    kr = recommend(ProjectRequest(component_type="wall_panel", region="korea", weeks_until_factory_start=30))
    drc = recommend(ProjectRequest(component_type="wall_panel", region="drc", weeks_until_factory_start=30))
    assert drc["candidates"]["W4"]["imported"] and not kr["candidates"]["W4"]["imported"]
    assert drc["candidates"]["W4"]["lead_time_weeks"] == kr["candidates"]["W4"]["lead_time_weeks"] + 6
    assert drc["candidates"]["W4"]["cost_usd_m2"] > kr["candidates"]["W4"]["cost_usd_m2"] * 1.35


def test_schedule_vetoes_slow_systems():
    r = recommend(ProjectRequest(component_type="floor_slab", weeks_until_factory_start=5, max_module_mass_t=40))
    assert any("weeks" in v["reason"] for v in r["vetoed"]["F1"]["reasons"])


def test_priorities_change_the_winner():
    carbon = recommend(ProjectRequest(component_type="structural_frame",
                                      priorities=Priorities(cost=0, carbon=5, weight=0, speed=0, durability=0, circularity=0)))
    weight = recommend(ProjectRequest(component_type="structural_frame",
                                      priorities=Priorities(cost=0, carbon=0, weight=5, speed=0, durability=0, circularity=0)))
    assert carbon["winner"] == "S3"   # glulam: lowest fossil carbon
    assert weight["winner"] == "S2"   # light-gauge steel: lightest


def test_negotiation_records_concessions():
    r = recommend(ProjectRequest(component_type="wall_panel"))
    for n in r["negotiation"]:
        assert n["agrees"] == (n["favourite"] == r["winner"])
        if n["agrees"]:
            assert n["concession_pct"] == 0


def test_no_feasible_option_reports_closest():
    r = recommend(ProjectRequest(component_type="wall_panel", required_fire_minutes=240))
    assert r["status"] == "no_feasible_option" and r["winner"] is None
    assert r["closest"] in r["candidates"] and "Closest" in r["message"]


def test_zero_priorities_fall_back_to_equal_weights():
    r = recommend(ProjectRequest(priorities=Priorities(cost=0, carbon=0, weight=0, speed=0, durability=0, circularity=0)))
    assert r["status"] == "ok" and set(r["weights"].values()) == {1.0}


# ---------- reasoning agent ----------

def test_rule_based_explanation_uses_real_numbers():
    r = recommend(ProjectRequest(component_type="wall_panel"))
    text = rule_based_explanation(r)
    assert r["winner"] in text
    assert unverified_numbers(text, compact_report(r)) == []


def test_checker_flags_invented_numbers():
    r = recommend(ProjectRequest(component_type="wall_panel"))
    assert unverified_numbers("It costs 12345 USD and saves 777 kg", compact_report(r)) == ["777", "12345"]


def test_explain_without_key_uses_rules(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = recommend(ProjectRequest())
    e = explain(r, use_llm=True)
    assert e["source"] == "rules" and e["text"]


def test_explain_uses_llm_when_available(monkeypatch):
    import app.reasoning as R
    r = recommend(ProjectRequest())
    monkeypatch.setattr(R, "llm_explanation", lambda result: {"source": "llm:test", "text": "ok", "unverified_numbers": []})
    assert explain(r)["source"] == "llm:test"
