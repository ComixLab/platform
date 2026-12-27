"""Pydantic v2 DTOs for Stage 7 PagePlanDocument v1.0."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class NormalizedRectDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(ge=0.0, le=1.0)
    h: float = Field(ge=0.0, le=1.0)


class PlannedBubbleDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    beat_id: str = Field(min_length=1)
    speaker: str | None
    kind: Literal["speech", "thought", "shout", "whisper", "caption", "sfx"]
    text: str
    original_text: str
    language: str
    anchor: Literal[
        "top_left",
        "top_right",
        "bottom_left",
        "bottom_right",
        "top_center",
        "bottom_center",
    ]
    box: NormalizedRectDTO


class PlannedPanelDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    scene_id: str = Field(min_length=1)
    beat_ids: list[Annotated[str, Field(min_length=1)]]
    frame_id: str | None
    frame_object_key: str | None
    alternate_frame_ids: list[str]
    reading_order: int = Field(ge=1)
    box: NormalizedRectDTO
    crop_box: NormalizedRectDTO
    bubbles: list[PlannedBubbleDTO]


class PlannedPageDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    layout_id: str = Field(min_length=1)
    panels: list[PlannedPanelDTO]


class PagePlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    job_id: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    story_key: str = Field(min_length=1)
    analysis_key: str = Field(min_length=1)
    planner_id: str = Field(min_length=1)
    reading_direction: Literal["ltr", "rtl"]
    target_pages: int | None = Field(ge=1)
    pages: list[PlannedPageDTO]
