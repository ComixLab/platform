"""Azure Storage Queues WorkflowPort adapter for the $0 Dev stack."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from packages.core.domain import StageMessage


class AzureStorageQueueWorkflowAdapter:
    """WorkflowPort adapter backed by Azure Storage Queues."""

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
