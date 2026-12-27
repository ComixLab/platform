"""Enqueue the next pipeline stage after a stage completes."""

from __future__ import annotations

from packages.core.domain import Job, StageMessage, StageName
from packages.core.ports import WorkflowPort


class StageHandoff:
    """Builds and enqueues follow-on StageMessages with stable idempotency keys."""

    def __init__(self, workflow: WorkflowPort) -> None:
        self._workflow = workflow

    def _enqueue(self, job: Job, stage: StageName, slug: str, payload: dict[str, str]) -> None:
        self._workflow.enqueue_stage(
            StageMessage(
                job_id=job.id,
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                stage=stage,
                idempotency_key=f"{job.id}:{slug}",
                payload=payload,
            )
        )

    def normalize(self, job: Job, object_key: str) -> None:
        self._enqueue(job, StageName.NORMALIZE, "normalize", {"object_key": object_key})

    def transcribe(self, job: Job, audio_track_key: str, working_copy_key: str) -> None:
        self._enqueue(
            job,
            StageName.TRANSCRIBE,
            "transcribe",
            {"audio_track_key": audio_track_key, "working_copy_key": working_copy_key},
        )

    def analyze(self, job: Job, working_copy_key: str, transcript_key: str) -> None:
        self._enqueue(
            job,
            StageName.ANALYZE,
            "analyze",
            {"working_copy_key": working_copy_key, "transcript_key": transcript_key},
        )

    def identify_speakers(self, job: Job, transcript_key: str, analysis_key: str) -> None:
        self._enqueue(
            job,
            StageName.IDENTIFY_SPEAKERS,
            "identify-speakers",
            {"transcript_key": transcript_key, "analysis_key": analysis_key},
        )


    def plan_pages(self, job: Job, story_key: str, analysis_key: str) -> None:
        self._enqueue(
            job,
            StageName.PLAN_PAGES,
            "plan-pages",
            {"story_key": story_key, "analysis_key": analysis_key},
        )
