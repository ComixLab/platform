"""Azure queue adapter: malformed messages are deleted with one schema-conformant warning."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from typing import Any

from packages.adapters.azure_queue import AzureStorageQueueWorkflowAdapter
from packages.adapters.observability import set_service_name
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


def test_malformed_message_is_deleted_and_logged_once_valid_one_returned() -> None:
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
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    logger = logging.getLogger("packages.adapters.azure_queue")
    logger.addHandler(handler)
    set_service_name("comixlab-test")
    try:
        result = adapter.receive_messages(StageName.VALIDATE)
    finally:
        logger.removeHandler(handler)
        set_service_name("")
    assert [r.message.job_id for r in result] == ["job_1"]
    assert queue.deleted == ["bad"]
    (record,) = records
    payload = json.loads(record.getMessage())
    assert record.levelno == logging.WARNING and payload["level"] == "warning"
    assert payload["event"] == "queue_message_malformed_deleted"
    assert payload["service"] == "comixlab-test" and payload["message_id"] == "bad"
