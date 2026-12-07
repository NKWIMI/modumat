"""Vision agent: reads project requirements from uploaded images (drawings, specification sheets, site photos).

The images are sent to a Claude model, which returns the requirement fields it can read, each with the
text or feature it read it from. Every returned field is validated against ProjectRequest; invalid values
are dropped and reported, never passed on. The user reviews the filled form before running ModuMat.
"""
from __future__ import annotations

import base64
import json
import os

import httpx
from pydantic import ValidationError

from .reasoning import API_URL, DEFAULT_MODEL
from .schemas import ImageIn, ProjectRequest

MAX_IMAGE_BYTES = 5 * 1024 * 1024

FIELDS = {
    "component_type": {"type": ["string", "null"], "enum": ["wall_panel", "floor_slab", "roof_panel", "structural_frame", None]},
    "region": {"type": ["string", "null"], "enum": ["korea", "drc", "europe", "north_america", None]},
    "module_length_m": {"type": ["number", "null"]},
    "module_width_m": {"type": ["number", "null"]},
    "module_height_m": {"type": ["number", "null"]},
    "max_module_mass_t": {"type": ["number", "null"]},
    "required_fire_minutes": {"type": ["integer", "null"]},
    "max_u_value": {"type": ["number", "null"]},
    "required_span_m": {"type": ["number", "null"]},
    "min_acoustic_rw_db": {"type": ["integer", "null"]},
    "weeks_until_factory_start": {"type": ["integer", "null"]},
}

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "fields": {"type": "object", "properties": FIELDS, "required": list(FIELDS), "additionalProperties": False},
        "evidence": {
            "type": "array",
            "items": {"type": "object", "properties": {"field": {"type": "string"}, "source": {"type": "string"}},
                      "required": ["field", "source"], "additionalProperties": False},
        },
        "summary": {"type": "string"},
    },
    "required": ["fields", "evidence", "summary"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You read images supplied by a modular-construction project team: architectural or structural
drawings, module schedules, specification sheets, tender documents, or photos of a site or factory.
Extract only the project requirements that are actually shown or written in the images.

Fields (use null when the images do not show it; never guess):
- component_type: wall_panel, floor_slab, roof_panel or structural_frame, only if the images are clearly about one component
- region: korea, drc (DR Congo), europe or north_america, only from explicit text (address, code, language, currency)
- module_length_m, module_width_m, module_height_m: module dimensions in metres (convert from mm)
- max_module_mass_t: transport or crane mass limit per module in tonnes
- required_fire_minutes: required fire resistance in minutes (e.g. REI 60 -> 60)
- max_u_value: maximum thermal transmittance in W/m2K
- required_span_m: clear span of floors or roofs in metres
- min_acoustic_rw_db: minimum airborne sound insulation Rw in dB
- weeks_until_factory_start: weeks until factory production starts, only if stated

For every non-null field add one evidence item quoting the text or describing the feature you read it from.
summary: two sentences at most: what the images show and anything relevant that does not fit a field."""

USER_TEXT = "Read the project requirements from these images."


def _model() -> str:
    return os.getenv("MODUMAT_LLM_MODEL", DEFAULT_MODEL)


def check_images(images: list[ImageIn]) -> None:
    for im in images:
        try:
            raw = base64.b64decode(im.data, validate=True)
        except ValueError as e:
            raise ValueError(f"{im.name or 'image'}: not valid base64 data") from e
        if len(raw) > MAX_IMAGE_BYTES:
            raise ValueError(f"{im.name or 'image'}: larger than 5 MB")


def validate_fields(fields: dict) -> tuple[dict, list[str]]:
    """Keep the fields ProjectRequest accepts; list the rejected ones."""
    accepted, rejected = {}, []
    for k, v in fields.items():
        if v is None or k not in FIELDS:
            continue
        try:
            ProjectRequest(**{k: v})
        except ValidationError:
            rejected.append(f"{k} = {v}")
            continue
        accepted[k] = v
    return accepted, rejected


def extract_requirements(images: list[ImageIn], note: str | None = None, timeout: float = 90.0) -> dict:
    """Ask the vision model for the requirements in the images. Raises RuntimeError if unavailable."""
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("Reading images needs the LLM agent: set ANTHROPIC_API_KEY in .env.")
    check_images(images)
    content = [{"type": "image", "source": {"type": "base64", "media_type": im.media_type, "data": im.data}}
               for im in images]
    text = USER_TEXT + (f"\nContext from the user: {note}" if note else "")
    content.append({"type": "text", "text": text})
    model = _model()
    try:
        resp = httpx.post(API_URL, timeout=timeout, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model, "max_tokens": 4000, "system": SYSTEM_PROMPT,
                  "output_config": {"format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
                  "messages": [{"role": "user", "content": content}]})
        resp.raise_for_status()
        body = resp.json()
    except httpx.HTTPStatusError as e:
        raise RuntimeError(f"The vision agent failed (HTTP {e.response.status_code}).") from e
    except (httpx.HTTPError, ValueError) as e:
        raise RuntimeError("The vision agent could not be reached.") from e
    if body.get("stop_reason") == "refusal":
        raise RuntimeError("The vision agent declined to read these images.")
    raw = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text").strip()
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise RuntimeError("The vision agent returned an unreadable answer.") from e
    fields, rejected = validate_fields(data.get("fields") or {})
    evidence = [e for e in data.get("evidence", []) if e.get("field") in fields]
    return {"source": f"llm:{model}", "fields": fields, "evidence": evidence, "rejected": rejected,
            "summary": data.get("summary", "")}
