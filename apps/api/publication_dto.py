"""Pydantic v2 DTOs for Stage 9 PublicationDocument v1.0."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.api.stylized_panels_dto import StylePresetDTO

BubbleKindDTO = Literal["speech", "thought", "shout", "whisper", "caption", "sfx"]
BubbleAnchorDTO = Literal[
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
    "top_center",
    "bottom_center",
]
PageFormatPresetDTO = Literal["a4_portrait", "us_comic", "square", "webtoon_strip"]
TextScriptDTO = Literal["latin", "devanagari", "mixed"]
BubbleTailDirectionDTO = Literal["none", "bottom_left", "bottom_right", "top_left", "top_right"]
ReadingDirectionDTO = Literal["ltr", "rtl"]


class PublicationRectDTO(BaseModel):
    """Normalized [0, 1] rectangle with strictly positive width and height."""

    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)


class PixelRectDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)


class PageSpecDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format_preset: PageFormatPresetDTO
    width_px: int = Field(ge=1)
    height_px: int = Field(ge=1)
    dpi: int = Field(ge=72, le=600)
    margin_px: int = Field(ge=0)
    gutter_px: int = Field(ge=0)
    bleed_px: int = Field(ge=0)
    background_color: str = Field(min_length=1)


class TypographySpecDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latin_font: str = Field(min_length=1)
    devanagari_font: str = Field(min_length=1)
    caption_font: str = Field(min_length=1)
    base_font_size_px: int = Field(ge=8)
    line_height: float = Field(gt=0)


class PublicationBubbleDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    beat_id: str = Field(min_length=1)
    speaker: str | None
    kind: BubbleKindDTO
    text: str
    language: str = Field(min_length=1)
    script: TextScriptDTO
    anchor: BubbleAnchorDTO
    box: PublicationRectDTO
    tail_direction: BubbleTailDirectionDTO
    font_family: str = Field(min_length=1)


class PublicationPanelDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    panel_id: str = Field(min_length=1)
    scene_id: str = Field(min_length=1)
    beat_ids: list[Annotated[str, Field(min_length=1)]]
    reading_order: int = Field(ge=1)
    box: PublicationRectDTO
    frame: PixelRectDTO
    image_key: str = Field(min_length=1)
    image_bucket: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    image_width: int = Field(ge=1)
    image_height: int = Field(ge=1)
    style_preset: StylePresetDTO
    is_placeholder: bool
    border_width_px: int = Field(ge=0)
    border_color: str = Field(min_length=1)
    corner_radius_px: int = Field(ge=0)
    bubbles: list[PublicationBubbleDTO]


class PublicationPageDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    layout_id: str = Field(min_length=1)
    width_px: int = Field(ge=1)
    height_px: int = Field(ge=1)
    background_color: str = Field(min_length=1)
    panels: list[PublicationPanelDTO]


class PublicationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    publication_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    format: Literal["comic"]
    job_id: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    page_plan_key: str = Field(min_length=1)
    stylized_key: str = Field(min_length=1)
    cache_key: str = Field(min_length=1)
    composer_id: str = Field(min_length=1)
    style_preset: StylePresetDTO
    reading_direction: ReadingDirectionDTO
    page_spec: PageSpecDTO
    typography: TypographySpecDTO
    pages: list[PublicationPageDTO]
