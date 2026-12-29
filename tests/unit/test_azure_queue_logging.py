"""Azure queue adapter: malformed messages are deleted with one schema-conformant warning."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from packages.adapters.azure_queue import AzureStorageQueueWorkflowAdapter
from packages.adapters.observability import configure_logging
from packages.core.domain import StageName


class _FakeQueue:
    def __init__(self, raw: list[Any]) -> None:
        self._raw = raw
        self.deleted: list[str] = []

    def receive_messages(self, **_: Any) -> list[Any]:
        return self._raw

    def delete_message(self, message_id: str, _pop_receipt: str) -> None:
        self.deleted.append(message_id)


def _raw(message_id: str, content: str) -> SimpleNamespace:
    return SimpleNamespace(id=message_id, content=content, pop_receipt="pr", dequeue_count=1)


def test_malformed_message_is_deleted_and_logged_once_valid_one_returned(capsys: Any) -> None:
    valid = json.dumps(
        {
            "job_id": "job_1",
            "workspace_id": "ws_1",
            "project_id": "prj_1",
            "stage": StageName.VALIDATE.value,
            "idempotency_key": "k",
            "payload": {},
        }
    )
    queue = _FakeQueue([_raw("bad", "not json"), _raw("good", valid)])
    adapter = object.__new__(AzureStorageQueueWorkflowAdapter)
    adapter._client = SimpleNamespace(get_queue_client=lambda _name: queue)  # type: ignore[attr-defined]
    configure_logging(level="INFO", json_logs=True, service="comixlab-test")
    capsys.readouterr()
    try:
        result = adapter.receive_messages(StageName.VALIDATE)
    finally:
        configure_logging(level="INFO", json_logs=True)
    assert [r.message.job_id for r in result] == ["job_1"]
    assert queue.deleted == ["bad"]
    (line,) = capsys.readouterr().out.splitlines()
    payload = json.loads(line)
    assert payload["level"] == "warning"
    assert payload["event"] == "queue_message_malformed_deleted"
    assert payload["service"] == "comixlab-test" and payload["message_id"] == "bad"
