"""Export the FastAPI OpenAPI spec to packages/schemas/generated/openapi.v1.json."""

from __future__ import annotations

import json
from pathlib import Path

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app

OUT = Path("packages/schemas/generated/openapi.v1.json")


def build_spec() -> dict[str, object]:
    """Build the spec from an in-memory app (no network, no secrets)."""
    app = create_app(build_container(Settings(env="test", api_docs_enabled=True)))
    return app.openapi()


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build_spec(), indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
