"""Azure Storage Queues WorkflowPort adapter for the $0 Dev stack."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from typing import Any

from packages.core.domain import (
    QueuedStageMessage,
    QueueReceipt,
    StageMessage,
    StageName,
)

logger = logging.getLogger(__name__)


def _parse_stage_message(content: str) -> StageMessage | None:
    """Decode a queue body into a StageMessage; None when it is malformed."""
    try:
        data = json.loads(content)
        return StageMessage(
            job_id=str(data["job_id"]),
            workspace_id=str(data["workspace_id"]),
            project_id=str(data["project_id"]),
            stage=StageName(data["stage"]),
            idempotency_key=str(data["idempotency_key"]),
            payload=dict(data.get("payload", {})),
        )
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None


class AzureStorageQueueWorkflowAdapter:
    """WorkflowPort and QueueConsumerPort adapter backed by Azure Storage Queues."""

    def __init__(self, account_url: str, credential: Any | None = None) -> None:
        try:
            from azure.storage.queue import QueueServiceClient
        except ImportError as exc:
            raise RuntimeError(
                "Install azure-storage-queue to use AzureStorageQueueWorkflowAdapter"
            ) from exc

        if credential is None:
            try:
                from azure.identity import DefaultAzureCredential
            except ImportError as exc:
                raise RuntimeError(
                    "Install azure-identity to use DefaultAzureCredential "
                    "with AzureStorageQueueWorkflowAdapter"
                ) from exc
            credential = DefaultAzureCredential()

        self._client = QueueServiceClient(account_url=account_url, credential=credential)

    def enqueue_stage(self, message: StageMessage) -> None:
        queue_name = message.stage.value.replace(".", "-")
        queue_client = self._client.get_queue_client(queue_name)
        body = asdict(message)
        body["stage"] = message.stage.value
        queue_client.send_message(json.dumps(body))

    def receive_messages(
        self,
        stage: StageName,
        *,
        max_messages: int = 1,
        visibility_timeout: int = 300,
    ) -> list[QueuedStageMessage]:
        queue_name = stage.value.replace(".", "-")
        queue_client = self._client.get_queue_client(queue_name)
        raw_messages = queue_client.receive_messages(
            max_messages=max_messages,
            visibility_timeout=visibility_timeout,
        )
        results: list[QueuedStageMessage] = []
        for raw in raw_messages:
            message = _parse_stage_message(raw.content)
            if message is None:
                logger.warning(
                    json.dumps(
                        {
                            "event": "queue_message_malformed_deleted",
                            "queue": queue_name,
                            "message_id": str(raw.id),
                        }
                    )
                )
                queue_client.delete_message(raw.id, raw.pop_receipt)
                continue
            results.append(
                QueuedStageMessage(
                    message=message,
                    receipt=QueueReceipt(message_id=str(raw.id), pop_receipt=str(raw.pop_receipt)),
                    dequeue_count=int(getattr(raw, "dequeue_count", 1) or 1),
                    enqueued_at=getattr(raw, "inserted_on", None),
                )
            )
        return results

    def delete_message(self, stage: StageName, receipt: QueueReceipt) -> None:
        queue_name = stage.value.replace(".", "-")
        queue_client = self._client.get_queue_client(queue_name)
        queue_client.delete_message(receipt.message_id, receipt.pop_receipt)

    def approximate_depth(self, stage: StageName) -> int:
        queue_client = self._client.get_queue_client(stage.value.replace(".", "-"))
        return int(queue_client.get_queue_properties().approximate_message_count or 0)

    def set_retry_delay(self, stage: StageName, receipt: QueueReceipt, delay_seconds: int) -> None:
        queue_name = stage.value.replace(".", "-")
        queue_client = self._client.get_queue_client(queue_name)
        queue_client.update_message(
            receipt.message_id, receipt.pop_receipt, visibility_timeout=delay_seconds
        )
