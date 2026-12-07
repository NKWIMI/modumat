"""ModuMat web API and user interface."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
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


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "version": __version__, "llm_enabled": bool(os.getenv("ANTHROPIC_API_KEY"))}


@app.get("/api/options")
def options():
    return {
        "component_types": {k: v["label"] for k, v in component_types().items()},
        "regions": {k: v["label"] for k, v in regions()["regions"].items()},
        "defaults": ProjectRequest().model_dump(),
        "llm_enabled": bool(os.getenv("ANTHROPIC_API_KEY")),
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
