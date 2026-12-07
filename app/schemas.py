from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ComponentType = Literal["wall_panel", "floor_slab", "roof_panel", "structural_frame"]
Region = Literal["korea", "drc", "europe", "north_america"]
CRITERIA = ("cost", "carbon", "weight", "speed", "durability", "circularity")


class Priorities(BaseModel):
    """How much each criterion matters, from 0 (ignore) to 5 (critical)."""
    cost: float = Field(3, ge=0, le=5)
    carbon: float = Field(3, ge=0, le=5)
    weight: float = Field(2, ge=0, le=5)
    speed: float = Field(2, ge=0, le=5)
    durability: float = Field(2, ge=0, le=5)
    circularity: float = Field(1, ge=0, le=5)


class ProjectRequest(BaseModel):
    component_type: ComponentType = "wall_panel"
    region: Region = "korea"
    module_length_m: float = Field(12.0, gt=0, le=20)
    module_width_m: float = Field(3.5, gt=0, le=6)
    module_height_m: float = Field(3.0, gt=0, le=5)
    max_module_mass_t: float = Field(20.0, gt=0, le=60)
    required_fire_minutes: int = Field(30, ge=0, le=240)
    max_u_value: float | None = Field(0.28, gt=0, le=3, description="W/m2K, envelope components only")
    required_span_m: float | None = Field(None, gt=0, le=12, description="Floors and roofs; defaults to module width")
    min_acoustic_rw_db: int | None = Field(None, ge=0, le=80)
    max_cost_usd_m2: float | None = Field(None, gt=0)
    max_carbon_kg_m2: float | None = Field(None, gt=0)
    weeks_until_factory_start: int = Field(12, ge=1, le=104)
    priorities: Priorities = Priorities()
    use_llm: bool = True


class ImageIn(BaseModel):
    """An uploaded image, base64-encoded without the data: prefix."""
    name: str | None = Field(None, max_length=200)
    media_type: Literal["image/jpeg", "image/png", "image/webp", "image/gif"]
    data: str = Field(min_length=1)


class ExtractRequest(BaseModel):
    images: list[ImageIn] = Field(min_length=1, max_length=6)
    note: str | None = Field(None, max_length=500)
