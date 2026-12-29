"""Typed environment configuration following COMIXLAB_<MODULE>_<NAME>."""

from __future__ import annotations

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from packages.core.domain import (
    DEFAULT_DOWNLOAD_URL_TTL_S,
    DEFAULT_EXPORTER_BACKEND,
    ExporterBackend,
)


class Settings(BaseSettings):
    """Runtime settings loaded exclusively from COMIXLAB_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="COMIXLAB_", extra="ignore")

    env: str = "local"
    media_source_bucket: str = "cxl-source-videos-dev"
    media_story_bucket: str = "cxl-story-documents-dev"
    media_exports_bucket: str = "cxl-exports-dev"
    export_download_url_ttl_s: int = DEFAULT_DOWNLOAD_URL_TTL_S
    media_max_upload_mb: int = 2048
    # Must equal the render worker's backend: it is part of the export fingerprint.
    exporter_backend: ExporterBackend = DEFAULT_EXPORTER_BACKEND
    # Swagger UI / ReDoc / openapi.json. None = on everywhere except env == "prod".
    api_docs_enabled: bool | None = None

    # Cloudflare Zero Trust Access (required in dev environment)
    auth_cf_access_enabled: bool = False
    auth_cf_access_team_domain: str = ""
    auth_cf_access_audience: str = ""

    # Comma-separated browser origins allowed by CORS (empty = CORS disabled)
    api_cors_origins: str = ""

    # Auth adapter (dev_header | clerk)
    auth_provider: Literal["dev_header", "clerk"] = "dev_header"
    auth_clerk_issuer: str = ""
    auth_clerk_jwks_url: str = ""
    auth_clerk_audience: str = ""
    auth_clerk_authorized_parties: str = ""
    auth_clerk_require_org: bool = False

    # Storage adapter (in_memory | r2)
    storage_backend: str = "in_memory"
    storage_r2_endpoint_url: str = ""
    storage_r2_access_key_id: SecretStr = SecretStr("")
    storage_r2_secret_access_key: SecretStr = SecretStr("")

    # Workflow adapter (in_memory | azure_queue)
    workflow_backend: str = "in_memory"
    workflow_azure_queue_account_url: str = ""
    # Observability (structlog + Sentry Free + OpenTelemetry -> Grafana Cloud Free)
    obs_service_name: str = "comixlab-api"
    obs_log_level: str = "INFO"
    obs_log_json: bool = True
    obs_sentry_dsn: SecretStr = SecretStr("")
    obs_sentry_traces_sample_rate: float = 0.1
    obs_otel_otlp_endpoint: str = ""
    obs_otel_otlp_headers: SecretStr = SecretStr("")
    # Repository adapter (in_memory | postgres)
    repository_backend: Literal["in_memory", "postgres"] = "in_memory"
    database_url: SecretStr = SecretStr("")

    @property
    def docs_enabled(self) -> bool:
        """Whether interactive API docs are served (off in prod unless forced on)."""
        if self.api_docs_enabled is not None:
            return self.api_docs_enabled
        return self.env != "prod"
