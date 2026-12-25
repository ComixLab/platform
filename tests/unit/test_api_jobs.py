"""Regression tests for job start and idempotency on the HTTP API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from packages.core.domain import SourceAsset

WS = {"X-Workspace-Id": "ws_alpha"}


def _setup() -> tuple[TestClient, object, str]:
    container = build_container(Settings(env="test"))
    client = TestClient(create_app(container))
    resp = client.post(
        "/v1/projects",
        json={"title": "Ep", "rights_attested": True, "rights_attestation_version": "v1"},
        headers=WS,
    )
    return client, container, str(resp.json()["id"])


def test_start_job_without_source_asset_is_409() -> None:
    client, _, project_id = _setup()
    resp = client.post(f"/v1/projects/{project_id}/jobs", headers={**WS, "Idempotency-Key": "k1"})
    assert resp.status_code == 409


def test_start_job_enqueues_latest_asset_and_is_idempotent() -> None:
    client, container, project_id = _setup()
    container.projects.save_asset(  # type: ignore[attr-defined]
        SourceAsset(
            id="src_1",
            workspace_id="ws_alpha",
            project_id=project_id,
            object_key=f"ws_alpha/{project_id}/source/clip.mp4",
            content_type="video/mp4",
            size_bytes=10,
        )
    )
    headers = {**WS, "Idempotency-Key": "k1"}
    first = client.post(f"/v1/projects/{project_id}/jobs", headers=headers)
    second = client.post(f"/v1/projects/{project_id}/jobs", headers=headers)
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    enqueued = container.workflow.enqueued  # type: ignore[attr-defined]
    assert len(enqueued) == 1
    assert enqueued[0].payload["object_key"].endswith("clip.mp4")


def test_init_upload_keys_are_unique_per_upload() -> None:
    client, _, project_id = _setup()
    body = {"filename": "clip.mp4", "content_type": "video/mp4", "size_bytes": 6 * 1024 * 1024}
    keys = {
        client.post(f"/v1/projects/{project_id}/uploads/init", json=body, headers=WS).json()[
            "object_key"
        ]
        for _ in range(2)
    }
    assert len(keys) == 2
    assert all(k.endswith("/clip.mp4") for k in keys)
