# `packages/schemas`

Single source of truth for ComixLab API and domain contracts:

- `story_document.v1.schema.json` — format-neutral `StoryDocument` v1.0 JSON Schema
- `openapi.v1.yaml` — OpenAPI 3.1 contract for projects, multipart uploads, and jobs

Never hand-edit generated files under `packages/schemas/generated/`. Edit source contracts first and run `make codegen`.
