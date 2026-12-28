"""Enqueue the next pipeline stage after a stage completes."""

from __future__ import annotations

from collections.abc import Callable

from apps.worker.stages.common import payload_str
from packages.adapters.observability import with_trace_context
from packages.core.domain import Job, StageMessage, StageName, StageRun
from packages.core.ports import WorkflowPort

_FOLLOW_ON: dict[StageName, StageName] = {
    StageName.TRANSCRIBE: StageName.ANALYZE,
    StageName.ANALYZE: StageName.IDENTIFY_SPEAKERS,
    StageName.BUILD_STORY: StageName.PLAN_PAGES,
    StageName.PLAN_PAGES: StageName.STYLIZE,
    StageName.STYLIZE: StageName.COMPOSE,
    StageName.COMPOSE: StageName.EXPORT,
}


class StageHandoff:
    """Builds and enqueues follow-on StageMessages with stable idempotency keys."""

    def __init__(self, workflow: WorkflowPort) -> None:
        self._workflow = workflow
        # Stages whose output key is a per-attempt artifact: stage -> (carried payload field,
        # publisher). A replay must re-publish the checkpointed key, never build a new artifact.
        self._resumers: dict[StageName, tuple[str | None, Callable[[Job, str, str], None]]] = {
            StageName.TRANSCRIBE: ("working_copy_key", self.analyze),
            StageName.ANALYZE: ("transcript_key", self.identify_speakers),
            StageName.BUILD_STORY: ("analysis_key", self._plan_pages_from_story),
            StageName.PLAN_PAGES: (None, self._stylize_from_plan),
            StageName.STYLIZE: ("page_plan_key", self.compose),
            StageName.COMPOSE: (None, self._export_from_publication),
        }

    def _enqueue(self, job: Job, stage: StageName, slug: str, payload: dict[str, str]) -> None:
        self._workflow.enqueue_stage(
            StageMessage(
                job_id=job.id,
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                stage=stage,
                idempotency_key=f"{job.id}:{slug}",
                payload=with_trace_context(payload, queue=stage.value),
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

    def delivered(self, job: Job, stage: StageName) -> bool:
        """True when the follow-on stage already has a StageRun, i.e. its message was consumed."""
        follow_on = _FOLLOW_ON.get(stage)
        return follow_on is not None and any(s.stage == follow_on for s in job.stages)

    def _plan_pages_from_story(self, job: Job, analysis_key: str, story_key: str) -> None:
        self.plan_pages(job, story_key, analysis_key)

    def _stylize_from_plan(self, job: Job, _unused: str, page_plan_key: str) -> None:
        self.stylize(job, page_plan_key)

    def _export_from_publication(self, job: Job, _unused: str, publication_key: str) -> None:
        self.export(job, publication_key)

    def resume(self, job: Job, stage_run: StageRun, message: StageMessage) -> bool:
        """Re-publish the follow-on message from a durable checkpoint (``output_key``).

        Returns False when the stage has no checkpoint or no resumable handoff, so the caller
        runs the stage normally. Reusing the recorded key keeps a replayed stage from creating a
        second artifact that disagrees with what downstream stages already consumed.
        """
        resumer = self._resumers.get(message.stage)
        if resumer is None or not stage_run.output_key:
            return False
        field, publish = resumer
        if field is None:
            publish(job, "", stage_run.output_key)
            return True
        carried = payload_str(message, field)
        if not carried:
            return False
        publish(job, carried, stage_run.output_key)
        return True

    def stylize(self, job: Job, page_plan_key: str) -> None:
        self._enqueue(
            job,
            StageName.STYLIZE,
            "stylize",
            {"page_plan_key": page_plan_key},
        )

    def compose(self, job: Job, page_plan_key: str, stylized_key: str) -> None:
        self._enqueue(
            job,
            StageName.COMPOSE,
            "compose",
            {"page_plan_key": page_plan_key, "stylized_key": stylized_key},
        )

    def export(self, job: Job, publication_key: str) -> None:
        self._enqueue(
            job,
            StageName.EXPORT,
            "export",
            {"publication_key": publication_key},
        )
