"""The request id reaches worker logs through the queue (ADR-0021), and every 500 carries it."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
import structlog
from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.worker.drain import drain_media_queues
from apps.worker.handoff import StageHandoff
from packages.adapters.in_memory_workflow import InMemoryWorkflowAdapter
from packages.adapters.observability import configure_logging, with_trace_context
from packages.core.domain import Job, StageMessage, StageName


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    yield
    structlog.contextvars.clear_contextvars()
    configure_logging(level="INFO", json_logs=True)


def _enqueued_payload(request_id: str | None) -> dict[str, Any]:
    fields = {"request_id": request_id} if request_id else {}
    with structlog.contextvars.bound_contextvars(**fields):
        return with_trace_context({"object_key": "k"}, queue="q")


class _HandoffRunner:
    """Logs one line and hands off, as a real stage does."""

    def __init__(self, handoff: StageHandoff) -> None:
        self._handoff = handoff

    def handle(self, message: StageMessage, *, final_attempt: bool = False) -> None:
        structlog.get_logger("comixlab.worker").info("handled")
        job = Job(message.job_id, message.workspace_id, message.project_id, "idem")
        self._handoff.transcribe(job, "audio", "video")


def _drain(payload: dict[str, Any], capsys: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Drain one NORMALIZE message; return the log lines and the follow-on payload."""
    configure_logging(level="INFO", json_logs=True)
    # Alembic's fileConfig, run by an earlier test, disables loggers that already exist.
    logging.getLogger("comixlab.worker").disabled = False
    workflow = InMemoryWorkflowAdapter()
    workflow.enqueue_stage(
        StageMessage("job_1", "ws_1", "prj_1", StageName.NORMALIZE, "job_1:normalize", payload)
    )
    capsys.readouterr()
    drain_media_queues(
        runner=_HandoffRunner(StageHandoff(workflow)),  # type: ignore[arg-type]
        consumer=workflow,
        stages=(StageName.NORMALIZE,),
    )
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    [follow_on] = workflow.receive_messages(StageName.TRANSCRIBE)
    return lines, follow_on.message.payload


def test_request_id_reaches_worker_logs_and_follow_on_messages(capsys: Any) -> None:
    payload = _enqueued_payload("req_abc12345")
    assert payload["_request_id"] == "req_abc12345"

    lines, follow_on = _drain(payload, capsys)

    assert [line["request_id"] for line in lines if line["event"] == "handled"] == ["req_abc12345"]
    assert follow_on["_request_id"] == "req_abc12345"
    assert "request_id" not in structlog.contextvars.get_contextvars()


@pytest.mark.parametrize("payload", [{}, {"_request_id": "bad id\n"}, {"_request_id": 7}])
def test_messages_without_a_usable_request_id_still_run(
    capsys: Any, payload: dict[str, Any]
) -> None:
    lines, follow_on = _drain(payload, capsys)
    [handled] = [line for line in lines if line["event"] == "handled"]
    assert "request_id" not in handled and "_request_id" not in follow_on


def test_unhandled_500_carries_the_request_id() -> None:
    app = create_app()

    @app.get("/boom")
    def _boom() -> None:
        raise RuntimeError("transcript: hello")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom", headers={"X-Request-Id": "req_abc12345"})

    assert response.status_code == 500
    assert response.headers["X-Request-Id"] == "req_abc12345"
    assert response.text == "Internal Server Error"
