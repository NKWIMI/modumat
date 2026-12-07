"""Live end-to-end test: talks to a real running ModuMat server over HTTP.

By default it starts the app with uvicorn on a free local port, in private-demo mode (password on),
so it also checks the password protection. To test a deployed demo instead, set:

    MODUMAT_LIVE_URL=https://your-demo.onrender.com
    MODUMAT_LIVE_PASSWORD=...        (and MODUMAT_LIVE_USER if not "modumat")

Run only these tests with:  pytest -m live
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.live

ROOT = Path(__file__).resolve().parent.parent
LOCAL_PASSWORD = "live-test-password"
COMPONENTS = ["wall_panel", "floor_slab", "roof_panel", "structural_frame"]
REGIONS = ["korea", "drc", "europe", "north_america"]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_until_up(url: str, proc: subprocess.Popen | None = None, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"server exited early:\n{proc.stdout.read() if proc.stdout else ''}")
        try:
            if httpx.get(f"{url}/health", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"server at {url} did not answer /health within {timeout:.0f} s")


@pytest.fixture(scope="module")
def live():
    """Yields (base_url, auth or None, is_local)."""
    remote = os.getenv("MODUMAT_LIVE_URL")
    if remote:
        url = remote.rstrip("/")
        pw = os.getenv("MODUMAT_LIVE_PASSWORD")
        auth = (os.getenv("MODUMAT_LIVE_USER", "modumat"), pw) if pw else None
        _wait_until_up(url, timeout=120)  # free hosting tiers may need to wake up
        yield url, auth, False
        return
    port = _free_port()
    env = {**os.environ, "MODUMAT_PASSWORD": LOCAL_PASSWORD, "MODUMAT_USER": "modumat",
           "ANTHROPIC_API_KEY": ""}  # empty: never call the real LLM from tests (also beats .env)
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                             "--port", str(port)], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    url = f"http://127.0.0.1:{port}"
    try:
        _wait_until_up(url, proc)
        yield url, ("modumat", LOCAL_PASSWORD), True
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="module")
def http(live):
    url, auth, _ = live
    with httpx.Client(base_url=url, auth=auth, timeout=60, follow_redirects=True) as c:
        yield c


def test_health_is_open(live):
    url, _, local = live
    r = httpx.get(f"{url}/health", timeout=30)
    assert r.status_code == 200 and r.json()["status"] == "ok"
    if local:
        assert r.json()["protected"] is True and r.json()["llm_enabled"] is False


def test_password_is_required(live):
    url, auth, _ = live
    if auth is None:
        pytest.skip("target is not password-protected")
    for path in ("/api/options", "/docs"):
        assert httpx.get(url + path, timeout=30).status_code == 401, path
    r = httpx.get(url + "/", headers={"accept": "text/html"}, timeout=30, follow_redirects=True)  # -> sign-in page
    assert r.status_code == 200 and "Access password" in r.text and str(r.url).startswith(url + "/login")
    assert httpx.get(url + "/", auth=(auth[0], "wrong-password"), timeout=30).status_code == 401


def test_sign_in_once_and_stay_signed_in(live):
    url, auth, _ = live
    if auth is None:
        pytest.skip("target is not password-protected")
    with httpx.Client(base_url=url, timeout=60, follow_redirects=True) as c:
        r = c.post("/login", data={"password": auth[1], "remember": "on", "next": "/"})
        assert r.status_code == 200 and "Reference images" in r.text      # landed on the app
        assert c.get("/api/options").status_code == 200                   # cookie: no password needed
        c.get("/logout")
        assert c.get("/api/options").status_code == 401


def test_page_loads_with_all_features(http):
    r = http.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    for marker in ("ModuMat", "Reference images", "Read requirements from images", "Export report",
                   "function buildReport", "/api/recommend", "/api/extract"):
        assert marker in r.text, marker


def test_page_script_is_valid_javascript(http):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = re.search(r"<script>(.*)</script>", http.get("/").text, re.S).group(1)
    compile_js = "new (require('vm').Script)(require('fs').readFileSync(0, 'utf8'), {filename: 'index.html'})"
    res = subprocess.run([node, "-e", compile_js], input=script, capture_output=True, text=True, encoding="utf-8")
    assert res.returncode == 0, res.stderr


def test_options(http):
    o = http.get("/api/options").json()
    assert sorted(o["component_types"]) == sorted(COMPONENTS)
    assert sorted(o["regions"]) == sorted(REGIONS)


@pytest.mark.parametrize("component", COMPONENTS)
@pytest.mark.parametrize("region", REGIONS)
def test_recommend_every_component_and_region(http, component, region):
    r = http.post("/api/recommend", json={"component_type": component, "region": region, "use_llm": False})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["explanation"]["text"]
    if d["status"] == "ok":
        assert d["winner"] in d["candidates"]
        assert [x["id"] for x in d["ranking"]][0] == d["winner"]
        assert all(0 <= x["score"] <= 100 for x in d["ranking"])
    else:
        assert d["message"]


def test_impossible_project_is_explained(http):
    d = http.post("/api/recommend", json={"required_fire_minutes": 240, "max_cost_usd_m2": 1,
                                          "use_llm": False}).json()
    assert d["status"] != "ok" and d["message"]


def test_extract_rejects_bad_images(http):
    r = http.post("/api/extract", json={"images": [{"media_type": "image/tiff", "data": "AAAA"}]})
    assert r.status_code == 422


def test_extract_without_key_says_so(live, http):
    if not live[2]:
        pytest.skip("only checked on the local server, which has no API key")
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    r = http.post("/api/extract", json={"images": [{"media_type": "image/png", "data": png}]})
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.json()["detail"]
