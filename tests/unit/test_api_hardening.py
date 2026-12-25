"""Regression tests for tenant isolation and input hardening on the HTTP API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from packages.core.domain import build_tenant_object_key, is_tenant_source_key

WS = {"X-Workspace-Id": "ws_alpha"}


def _client(env: str = "test") -> TestClient:
    return TestClient(create_app(build_container(Settings(env=env))))


def _create_project(client: TestClient, headers: dict[str, str]) -> str:
    resp = client.post(
        "/v1/projects",
        json={
            "title": "Ep",
            "rights_attested": True,
            "rights_attestation_version": "v1",
        },
        headers=headers,
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


def _init_upload(client: TestClient, project_id: str) -> dict[str, object]:
    resp = client.post(
        f"/v1/projects/{project_id}/uploads/init",
        json={
            "filename": "clip.mp4",
            "content_type": "video/mp4",
            "size_bytes": 6 * 1024 * 1024,
        },
        headers=WS,
    )
    assert resp.status_code == 201
    body: dict[str, object] = resp.json()
    return body


def test_complete_upload_rejects_foreign_object_key() -> None:
    client = _client()
    project_id = _create_project(client, WS)
    upload = _init_upload(client, project_id)
    resp = client.post(
        f"/v1/projects/{project_id}/uploads/{upload['upload_id']}/complete",
        json={
            "object_key": "ws_victim/prj_other/source/secret.mp4",
            "parts": [{"part_number": 1, "etag": '"e"'}],
        },
        headers=WS,
    )
    assert resp.status_code == 400


def test_abort_upload_rejects_foreign_object_key() -> None:
    client = _client()
    project_id = _create_project(client, WS)
    upload = _init_upload(client, project_id)
    resp = client.delete(
        f"/v1/projects/{project_id}/uploads/{upload['upload_id']}",
        params={"object_key": "ws_victim/prj_other/source/secret.mp4"},
        headers=WS,
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("bad", ["ws a", "../x", "a/b", "x" * 65, ""])
def test_invalid_workspace_header_is_rejected(bad: str) -> None:
    resp = _client().get("/v1/jobs/job_1", headers={"X-Workspace-Id": bad})
    assert resp.status_code == 400


def test_workspace_header_required_outside_local_and_test() -> None:
    resp = _client(env="dev").get("/v1/jobs/job_1")
    assert resp.status_code == 400


def test_request_id_from_client_is_sanitized() -> None:
    client = _client()
    ok = client.get("/healthz", headers={"X-Request-Id": "req-abc12345"})
    assert ok.headers["X-Request-Id"] == "req-abc12345"
    bad = client.get("/healthz", headers={"X-Request-Id": "evil id\twith spaces"})
    assert bad.headers["X-Request-Id"].startswith("req_")


@pytest.mark.parametrize("name", ["..", ".", "a\x00b.mp4", "x" * 300])
def test_build_tenant_object_key_rejects_unsafe_filenames(name: str) -> None:
    with pytest.raises(ValueError):
        build_tenant_object_key("ws_1", "prj_1", name)


def test_is_tenant_source_key() -> None:
    own = build_tenant_object_key("ws_1", "prj_1", "a.mp4")
    assert is_tenant_source_key("ws_1", "prj_1", own)
    assert not is_tenant_source_key("ws_1", "prj_2", own)
    assert not is_tenant_source_key("ws_2", "prj_1", own)
    assert not is_tenant_source_key("ws_1", "prj_1", "ws_1/prj_1/source/../../x")
    assert not is_tenant_source_key("ws_1", "prj_1", "")


def test_secret_settings_are_not_exposed_in_repr() -> None:
    cfg = Settings(database_url="postgresql://u:pw@h/db", storage_r2_secret_access_key="topsecret")
    assert "topsecret" not in repr(cfg)
    assert "pw@h" not in repr(cfg)


def test_cf_access_jwks_client_is_cached_per_url() -> None:
    from apps.api.middleware.cf_access import _jwks_client

    url = "https://team.cloudflareaccess.com/cdn-cgi/access/certs"
    assert _jwks_client(url) is _jwks_client(url)


@pytest.mark.parametrize(
    "key",
    [
        "ws_1/prj_1/source/",  # bare prefix, no filename
        "ws_1/prj_1/source/a/b.mp4",  # nested path
        "ws_1/prj_1/source/..\\victim.mp4",  # backslash traversal
        "ws_1/prj_1/source/..",
        "ws_1/prj_1/source/a\x00.mp4",
    ],
)
def test_is_tenant_source_key_rejects_malformed_keys(key: str) -> None:
    assert not is_tenant_source_key("ws_1", "prj_1", key)


def test_persistence_error_maps_to_503() -> None:
    from packages.core.errors import PersistenceError

    app = create_app(build_container(Settings(env="test")))

    @app.get("/boom")
    def boom() -> None:
        raise PersistenceError("db down")

    resp = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert resp.status_code == 503
    assert resp.json() == {"detail": "Service temporarily unavailable"}


def test_cors_preflight_allowed_only_for_configured_origin() -> None:
    client = TestClient(
        create_app(build_container(Settings(env="test", api_cors_origins="https://app.example")))
    )
    ok = client.options(
        "/v1/projects",
        headers={"Origin": "https://app.example", "Access-Control-Request-Method": "POST"},
    )
    bad = client.options(
        "/v1/projects",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert ok.headers.get("access-control-allow-origin") == "https://app.example"
    assert "access-control-allow-origin" not in bad.headers


def test_openapi_advertises_bearer_auth_tags_and_operation_ids() -> None:
    spec = _client().get("/openapi.json").json()
    assert spec["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"
    assert {t["name"] for t in spec["tags"]} == {"health", "projects", "jobs"}
    ops = {op["operationId"] for path in spec["paths"].values() for op in path.values()}
    assert {"create_project", "init_upload", "complete_upload", "start_job", "get_job"} <= ops
    start = spec["paths"]["/v1/projects/{project_id}/jobs"]["post"]["responses"]
    assert {"401", "409", "422", "503"} <= set(start)


def test_docs_default_on_except_prod_and_can_be_forced() -> None:
    assert _client().get("/docs").status_code == 200
    assert Settings(env="prod").docs_enabled is False
    assert Settings(env="prod", api_docs_enabled=True).docs_enabled is True
    off = TestClient(create_app(build_container(Settings(env="dev", api_docs_enabled=False))))
    assert off.get("/docs").status_code == 404
    assert off.get("/openapi.json").status_code == 404


def test_exported_openapi_matches_live_spec() -> None:
    import json
    from pathlib import Path

    from scripts.export_openapi import build_spec

    committed = json.loads(Path("packages/schemas/generated/openapi.v1.json").read_text())
    assert committed == json.loads(json.dumps(build_spec(), sort_keys=True))
