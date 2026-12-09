import base64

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


PNG_1PX = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
           "hKmMIQAAAABJRU5ErkJggg==")


def test_extract_needs_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = client.post("/api/extract", json={"images": [{"media_type": "image/png", "data": PNG_1PX}]})
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.json()["detail"]


def test_extract_rejects_bad_input(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    assert client.post("/api/extract", json={"images": []}).status_code == 422
    assert client.post("/api/extract", json={"images": [{"media_type": "image/tiff", "data": PNG_1PX}]}).status_code == 422
    r = client.post("/api/extract", json={"images": [{"media_type": "image/png", "data": "not base64!"}]})
    assert r.status_code == 422


def test_extract_validates_model_fields(monkeypatch):
    import json

    import httpx

    from app import vision

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    answer = {"fields": {**{k: None for k in vision.FIELDS}, "module_length_m": 9.6, "required_fire_minutes": 60,
                         "max_module_mass_t": 500},
              "evidence": [{"field": "module_length_m", "source": "9600 mm on plan"},
                           {"field": "max_module_mass_t", "source": "crane 500 t"}],
              "summary": "Floor plan of a two-module unit."}
    sent = {}

    def fake_post(url, **kw):
        sent.update(kw["json"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(answer)}]})

    monkeypatch.setattr(vision.httpx, "post", fake_post)
    r = client.post("/api/extract", json={"images": [{"name": "plan.png", "media_type": "image/png", "data": PNG_1PX}]})
    assert r.status_code == 200
    d = r.json()
    assert d["fields"] == {"module_length_m": 9.6, "required_fire_minutes": 60}
    assert d["rejected"] == ["max_module_mass_t = 500"]
    assert [e["field"] for e in d["evidence"]] == ["module_length_m"]
    assert sent["messages"][0]["content"][0]["type"] == "image"


def test_password_protection(monkeypatch):
    import base64
    monkeypatch.setenv("MODUMAT_PASSWORD", "s3cret")
    c = TestClient(app)
    assert c.get("/health").status_code == 200
    assert c.get("/api/options").status_code == 401            # API: plain 401, no browser pop-up
    assert "www-authenticate" not in c.get("/api/options").headers
    r = c.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/"
    assert c.get("/login").status_code == 200 and "Access password" in c.get("/login").text
    good = "Basic " + base64.b64encode(b"modumat:s3cret").decode()
    bad = "Basic " + base64.b64encode(b"modumat:nope").decode()
    assert c.get("/api/options", headers={"authorization": bad}).status_code == 401
    assert c.get("/api/options", headers={"authorization": good}).status_code == 200


def test_sign_in_once_with_cookie(monkeypatch):
    monkeypatch.setenv("MODUMAT_PASSWORD", "s3cret")
    c = TestClient(app)
    form = {"content-type": "application/x-www-form-urlencoded"}
    r = c.post("/login", content="password=wrong&next=%2F", headers=form, follow_redirects=False)
    assert r.status_code == 303 and "error=1" in r.headers["location"] and "modumat_session" not in r.cookies
    r = c.post("/login", content="password=s3cret&remember=off&remember=on&next=%2Fdocs", headers=form,
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/docs"
    assert "Max-Age=2592000" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
    assert c.get("/api/options").status_code == 200           # cookie remembered: no password again
    assert c.get("/api/options").json()["protected"] is True
    c.get("/logout")
    assert c.get("/api/options").status_code == 401


def test_sign_in_rejects_open_redirect(monkeypatch):
    monkeypatch.setenv("MODUMAT_PASSWORD", "s3cret")
    r = TestClient(app).post("/login", content="password=s3cret&next=%2F%2Fevil.example",
                             headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    assert r.headers["location"] == "/"


def _login(c, password, ip="203.0.113.7"):
    return c.post("/login", content=f"password={password}&next=%2F", follow_redirects=False,
                  headers={"content-type": "application/x-www-form-urlencoded", "x-forwarded-for": ip})


def test_backslash_redirect_is_rejected(monkeypatch):
    monkeypatch.setenv("MODUMAT_PASSWORD", "s3cret")
    r = TestClient(app).post("/login", content="password=s3cret&next=%2F%5Cevil.example",
                             headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_non_ascii_password_is_compared_not_crashed(monkeypatch):
    monkeypatch.setenv("MODUMAT_PASSWORD", "모듈-été")
    c = TestClient(app)
    assert "error=1" in _login(c, "비밀번호", ip="203.0.113.1").headers["location"]
    r = _login(c, "%EB%AA%A8%EB%93%88-%C3%A9t%C3%A9", ip="203.0.113.1")
    assert r.headers["location"] == "/" and "modumat_session" in r.cookies
    auth = "Basic " + base64.b64encode("modumat:모듈-été".encode()).decode()
    assert TestClient(app).get("/api/options", headers={"authorization": auth}).status_code == 200


def test_sign_in_pauses_after_repeated_wrong_passwords(monkeypatch):
    from app import main
    monkeypatch.setenv("MODUMAT_PASSWORD", "s3cret")
    main._failures.clear()
    c = TestClient(app)
    for _ in range(main.LOGIN_MAX_FAILURES):
        assert "error=1" in _login(c, "wrong").headers["location"]
    r = _login(c, "s3cret")                       # even the right password waits
    assert "error=locked" in r.headers["location"] and "modumat_session" not in r.cookies
    assert _login(c, "s3cret", ip="198.51.100.2").headers["location"] == "/"   # other clients unaffected
    monkeypatch.setattr(main.time, "time", lambda: 1e12)                       # 15 minutes later
    assert _login(c, "s3cret").headers["location"] == "/"
