from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_index_page():
    r = client.get("/")
    assert r.status_code == 200 and "ModuMat" in r.text


def test_options_and_catalog():
    o = client.get("/api/options").json()
    assert "wall_panel" in o["component_types"] and "drc" in o["regions"]
    c = client.get("/api/catalog").json()
    assert len(c["systems"]) == 17 and "clt" in c["materials"]


def test_recommend_endpoint(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = client.post("/api/recommend", json={"component_type": "roof_panel", "region": "europe"})
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "ok" and d["explanation"]["source"] == "rules"
    assert d["winner"] in d["candidates"]


def test_invalid_input_is_rejected():
    r = client.post("/api/recommend", json={"component_type": "window", "module_length_m": -1})
    assert r.status_code == 422
