"""Pydantic v2 DTOs for Stage 6 StoryDocument v1.0 and editorial signals."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StoryTimeRangeDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _validate_bounds(self) -> StoryTimeRangeDTO:
        if self.end_ms < self.start_ms:
            raise ValueError("end_ms must be >= start_ms")
        return self


class StorySignalsDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    must_include: list[StoryTimeRangeDTO] = Field(default_factory=list)
    must_exclude: list[StoryTimeRangeDTO] = Field(default_factory=list)


class StorySourceDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["video"]
    id: str = Field(min_length=1)
    duration_ms: int = Field(ge=0)


class StoryCharacterDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)


class StoryBeatDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    speaker: str | None
    original_text: str
    language: str
    confidence: float = Field(ge=0.0, le=1.0)
    candidate_frames: list[str]


class StorySceneDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    summary: str
    importance: float = Field(ge=0.0, le=1.0)
    reason: str
    beats: list[StoryBeatDTO]


class StoryDocumentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    source: StorySourceDTO
    characters: list[StoryCharacterDTO]
    signals: StorySignalsDTO
    scenes: list[StorySceneDTO]
