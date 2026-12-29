"""In-memory queue adapter for local development and fast unit tests."""

from __future__ import annotations

from uuid import uuid4

from packages.core.domain import (
    QueuedStageMessage,
    QueueReceipt,
    StageMessage,
    StageName,
    utc_now,
)


class InMemoryWorkflowAdapter:
    """WorkflowPort and QueueConsumerPort implementation capturing StageMessages."""

    def __init__(self) -> None:
        self.enqueued: list[StageMessage] = []
        self._queues: dict[StageName, list[QueuedStageMessage]] = {}
        self.deleted_receipts: list[tuple[StageName, QueueReceipt]] = []
        self._delivery_counts: dict[str, int] = {}
        self.retry_delays: list[tuple[StageName, QueueReceipt, int]] = []

    def enqueue_stage(self, message: StageMessage) -> None:
        self.enqueued.append(message)
        receipt = QueueReceipt(
            message_id=f"msg_{uuid4().hex}",
            pop_receipt=f"pop_{uuid4().hex}",
        )
        self._queues.setdefault(message.stage, []).append(
            QueuedStageMessage(message=message, receipt=receipt, enqueued_at=utc_now())
        )

    def receive_messages(
        self,
        stage: StageName,
        *,
        max_messages: int = 1,
        visibility_timeout: int = 300,
    ) -> list[QueuedStageMessage]:
        del visibility_timeout
        queue = self._queues.get(stage, [])
        batch = queue[:max_messages]
        self._queues[stage] = queue[max_messages:]
        delivered: list[QueuedStageMessage] = []
        for item in batch:
            msg_id = item.receipt.message_id
            count = self._delivery_counts.get(msg_id, 0) + 1
            self._delivery_counts[msg_id] = count
            delivered.append(
                QueuedStageMessage(
                    message=item.message,
                    receipt=item.receipt,
                    dequeue_count=count,
                    enqueued_at=item.enqueued_at,
                )
            )
        return delivered

    def delete_message(self, stage: StageName, receipt: QueueReceipt) -> None:
        self.deleted_receipts.append((stage, receipt))

    def approximate_depth(self, stage: StageName) -> int:
        return len(self._queues.get(stage, []))

    def set_retry_delay(self, stage: StageName, receipt: QueueReceipt, delay_seconds: int) -> None:
        self.retry_delays.append((stage, receipt, delay_seconds))
