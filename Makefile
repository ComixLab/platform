.PHONY: infra-up infra-down codegen check test

infra-up:
	docker compose up -d

infra-down:
	docker compose down

codegen:
	uv run python scripts/codegen_schemas.py
	PYTHONPATH=. uv run python scripts/export_openapi.py
	pnpm --filter @comixlab/schemas generate

check:
	uv run ruff check .
	uv run python scripts/check_code_size.py
	uv run python scripts/check_duplicates.py
	uv run mypy --strict apps packages
	uv run lint-imports
	pnpm -r --if-present lint
	pnpm -r --if-present typecheck
	git diff --exit-code packages/schemas/generated || (echo "Schema codegen drift detected" && exit 1)

test:
	uv run pytest
	pnpm -r --if-present test
