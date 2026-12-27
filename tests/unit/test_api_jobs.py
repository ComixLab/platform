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


def test_upload_key_with_token_passes_tenant_check_and_traversal_does_not() -> None:
    from packages.core.domain import build_tenant_object_key, is_tenant_source_key

    key = build_tenant_object_key("ws_a", "prj_1", "clip.mp4", upload_token="aaaaaaaaaaaa")
    assert is_tenant_source_key("ws_a", "prj_1", key)
    assert not is_tenant_source_key("ws_a", "prj_1", "ws_a/prj_1/source/zz/clip.mp4")
    assert not is_tenant_source_key("ws_a", "prj_1", "ws_a/prj_1/source/aaaaaaaaaaaa/x/y.mp4")
    assert not is_tenant_source_key("ws_a", "prj_1", "ws_a/prj_1/source/aaaaaaaaaaaa/../y.mp4")


def _init_and_complete_body(client: TestClient, project_id: str) -> tuple[str, dict[str, object]]:
    body = {"filename": "clip.mp4", "content_type": "video/mp4", "size_bytes": 6 * 1024 * 1024}
    init = client.post(f"/v1/projects/{project_id}/uploads/init", json=body, headers=WS).json()
    complete = {"object_key": init["object_key"], "parts": [{"part_number": 1, "etag": '"e"'}]}
    return f"/v1/projects/{project_id}/uploads/{init['upload_id']}/complete", complete


def test_complete_upload_succeeds_for_issued_key_and_rejects_oversize() -> None:
    client, container, project_id = _setup()
    url, complete = _init_and_complete_body(client, project_id)
    assert client.post(url, json=complete, headers=WS).status_code == 202

    storage = container.storage  # type: ignore[attr-defined]
    storage.complete_multipart_upload = lambda **_: 10**12
    url2, complete2 = _init_and_complete_body(client, project_id)
    assert client.post(url2, json=complete2, headers=WS).status_code == 413


def test_repeating_complete_upload_returns_the_original_job() -> None:
    client, _, project_id = _setup()
    url, complete = _init_and_complete_body(client, project_id)
    first = client.post(url, json=complete, headers=WS)
    again = client.post(url, json=complete, headers=WS)
    assert first.status_code == again.status_code == 202
    assert again.json() == first.json()


def test_replay_still_works_after_a_newer_upload_completes() -> None:
    client, _, project_id = _setup()
    url1, complete1 = _init_and_complete_body(client, project_id)
    first = client.post(url1, json=complete1, headers=WS)
    url2, complete2 = _init_and_complete_body(client, project_id)
    assert client.post(url2, json=complete2, headers=WS).status_code == 202
    again = client.post(url1, json=complete1, headers=WS)
    assert again.status_code == 202
    assert again.json() == first.json()


def test_complete_unknown_upload_is_not_found() -> None:
    client, _, project_id = _setup()
    url, complete = _init_and_complete_body(client, project_id)
    bad_url = url.rsplit("/", 2)[0] + "/nope/complete"
    assert client.post(bad_url, json=complete, headers=WS).status_code == 404
