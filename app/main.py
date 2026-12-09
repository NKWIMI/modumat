"""ModuMat web API and user interface."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import parse_qs, quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .catalog import component_types, materials, regions, systems
from .coordinator import recommend
from .reasoning import explain
from .schemas import ExtractRequest, ProjectRequest
from .vision import extract_requirements

STATIC = Path(__file__).parent / "static"


def _load_dotenv(path: Path = Path(__file__).parent.parent / ".env") -> None:
    """Read KEY=VALUE lines from .env without overriding real environment variables."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()

app = FastAPI(title="ModuMat", version=__version__,
              description="Multi-agent, explainable material recommendation for off-site (modular) construction")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

OPEN_PATHS = {"/health", "/login", "/logout"}  # /health stays open for the hosting platform's check
SESSION_COOKIE = "modumat_session"
SESSION_DAYS = 30


LOGIN_MAX_FAILURES = 5        # wrong passwords allowed per client ...
LOGIN_WINDOW_S = 15 * 60      # ... within this many seconds, then sign-in pauses for that client
_failures: dict[str, deque] = defaultdict(deque)
_failures_lock = threading.Lock()


def _same(given: str, expected: str) -> bool:
    """Constant-time comparison that also accepts non-ASCII text (accents, Korean, ...)."""
    return secrets.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def _recent_failures(ip: str, now: float) -> deque:
    q = _failures[ip]
    while q and now - q[0] > LOGIN_WINDOW_S:
        q.popleft()
    return q


def _basic_ok(header: str | None, user: str, password: str) -> bool:
    """HTTP Basic credentials, for scripts, curl and the live tests."""
    if not header or not header.lower().startswith("basic "):
        return False
    try:
        got_user, _, got_pw = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except ValueError:
        return False
    return _same(got_user, user) & _same(got_pw, password)


def _session_token(password: str) -> str:
    """Derived from the password, so changing the password signs everyone out."""
    return hmac.new(password.encode(), b"modumat-session-v1", hashlib.sha256).hexdigest()


def _safe_next(target: str | None) -> str:
    # "//host" and "/\\host" both leave the site in a browser
    ok = target and target.startswith("/") and not target.startswith("//") and "\\" not in target
    return target if ok else "/"


@app.middleware("http")
async def password_protection(request: Request, call_next):
    """Private demo mode: when MODUMAT_PASSWORD is set, sign in once (30-day cookie) or send HTTP Basic."""
    password = os.getenv("MODUMAT_PASSWORD")
    if not password or request.url.path in OPEN_PATHS:
        return await call_next(request)
    cookie = request.cookies.get(SESSION_COOKIE, "")
    if _same(cookie, _session_token(password)) or _basic_ok(
            request.headers.get("authorization"), os.getenv("MODUMAT_USER", "modumat"), password):
        return await call_next(request)
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?next={quote(target)}", status_code=303)
    return JSONResponse({"detail": "Sign in required."}, status_code=401)


@app.get("/login", include_in_schema=False)
def login_page():
    if not os.getenv("MODUMAT_PASSWORD"):
        return RedirectResponse("/", status_code=303)
    return FileResponse(STATIC / "login.html")


@app.post("/login", include_in_schema=False)
async def login(request: Request):
    password = os.getenv("MODUMAT_PASSWORD")
    form = parse_qs((await request.body()).decode("utf-8", "replace"))
    given = form.get("password", [""])[0]
    nxt = _safe_next(form.get("next", ["/"])[0])
    if not password:
        return RedirectResponse("/", status_code=303)
    ip, now = _client_ip(request), time.time()
    with _failures_lock:
        if len(_recent_failures(ip, now)) >= LOGIN_MAX_FAILURES:
            return RedirectResponse(f"/login?error=locked&next={quote(nxt)}", status_code=303)
    if not _same(given.strip(), password):
        with _failures_lock:
            _recent_failures(ip, now).append(now)
        return RedirectResponse(f"/login?error=1&next={quote(nxt)}", status_code=303)
    with _failures_lock:
        _failures.pop(ip, None)
    resp = RedirectResponse(nxt, status_code=303)
    https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    remember = form.get("remember", ["on"])[-1] == "on"  # hidden "off" first, checkbox "on" after
    resp.set_cookie(SESSION_COOKIE, _session_token(password), httponly=True, samesite="lax", secure=https,
                    max_age=SESSION_DAYS * 86400 if remember else None)
    return resp


@app.get("/logout", include_in_schema=False)
def logout():
    resp = RedirectResponse("/login" if os.getenv("MODUMAT_PASSWORD") else "/", status_code=303)
    resp.delete_cookie(SESSION_COOKIE)
    return resp


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "version": __version__, "llm_enabled": bool(os.getenv("ANTHROPIC_API_KEY")),
            "protected": bool(os.getenv("MODUMAT_PASSWORD"))}


@app.get("/api/options")
def options():
    return {
        "component_types": {k: v["label"] for k, v in component_types().items()},
        "regions": {k: v["label"] for k, v in regions()["regions"].items()},
        "defaults": ProjectRequest().model_dump(),
        "llm_enabled": bool(os.getenv("ANTHROPIC_API_KEY")),
        "protected": bool(os.getenv("MODUMAT_PASSWORD")),
    }


@app.get("/api/catalog")
def catalog():
    return {
        "materials": materials(),
        "systems": [{"id": s.id, "type": s.type, "name": s.name, "mass_kg_m2": round(s.mass_kg_m2, 1),
                     "carbon_kg_m2": round(s.carbon_kg_m2, 1), "biogenic_kg_m2": round(s.biogenic_kg_m2, 1),
                     "base_cost_usd_m2": round(s.cost_usd_m2, 1),
                     "u_value": round(s.u_value, 3) if s.u_value is not None else None,
                     "fire_minutes": s.fire_minutes} for s in systems()],
    }


@app.post("/api/recommend")
def api_recommend(req: ProjectRequest):
    result = recommend(req)
    result["explanation"] = explain(result, use_llm=req.use_llm)
    return result


@app.post("/api/extract")
def api_extract(req: ExtractRequest):
    """Read project requirements from uploaded images with the vision agent (needs ANTHROPIC_API_KEY)."""
    try:
        return extract_requirements(req.images, req.note)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
