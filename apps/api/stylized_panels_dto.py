"""Pydantic v2 DTOs for Stage 8 StylizedPanelsDocument v1.0."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.api.page_plan_dto import NormalizedRectDTO

StylePresetDTO = Literal["comic_ink", "halftone_pop", "clean"]


class StylizedPanelDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    panel_id: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    reading_order: int = Field(ge=1)
    source_frame_id: str | None
    source_frame_key: str | None
    object_key: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    size_bytes: int = Field(ge=1)
    crop_box: NormalizedRectDTO
    style_preset: StylePresetDTO
    is_placeholder: bool


class StylizedPanelsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    job_id: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    page_plan_key: str = Field(min_length=1)
    cache_key: str = Field(min_length=1)
    stylizer_id: str = Field(min_length=1)
    style_preset: StylePresetDTO
    panels: list[StylizedPanelDTO]
