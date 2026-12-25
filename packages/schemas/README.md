# `packages/schemas`

Single source of truth for ComixLab API and domain contracts:

- `story_document.v1.schema.json` — format-neutral `StoryDocument` v1.0 JSON Schema
- `generated/openapi.v1.json` — OpenAPI 3.1 spec **exported from the FastAPI app** (code-first, see ADR-0007); regenerate with `make codegen`, never hand-edit

Never hand-edit generated files under `packages/schemas/generated/`. Edit source contracts first and run `make codegen`.
