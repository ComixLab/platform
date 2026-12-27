"""Pure domain entities and value objects for ComixLab (re-exported flat for callers)."""

from packages.core.domain.analysis import (
    CandidateFrame,
    ExtractedFrame,
    FaceBox,
    MediaAnalysisDocument,
    MediaAnalysisResult,
    ShotBoundary,
)
from packages.core.domain.common import (
    AuthPrincipal,
    utc_now,
)
from packages.core.domain.jobs import (
    Job,
    JobState,
    QueuedStageMessage,
    QueueReceipt,
    StageMessage,
    StageName,
    StageRun,
)
from packages.core.domain.keys import (
    MAX_FILENAME_LENGTH,
    MAX_OBJECT_KEY_LENGTH,
    WORKSPACE_ID_PATTERN,
    build_tenant_object_key,
    is_tenant_job_artifact_key,
    is_tenant_source_key,
    is_tenant_working_key,
    working_prefix,
)
from packages.core.domain.media import (
    MediaNormalizeOutput,
    MediaProbe,
)
from packages.core.domain.projects import (
    CompletedPart,
    MultipartUploadInit,
    PresignedPart,
    Project,
    SourceAsset,
)
from packages.core.domain.speakers import (
    ConfirmedCharacter,
    SpeakerCluster,
    SpeakerDiarizationResult,
    SpeakerDocument,
    SpeakerMapping,
    SpeakerTurn,
)
from packages.core.domain.story import (
    StoryBeat,
    StoryBuildResult,
    StoryDocument,
    StoryScene,
    StorySignals,
    StorySource,
    StoryTimeRange,
    story_document_to_dict,
)
from packages.core.domain.transcript import (
    TranscriptDocument,
    TranscriptResult,
    TranscriptSegment,
    TranscriptWord,
)

__all__ = [
    "MAX_FILENAME_LENGTH",
    "MAX_OBJECT_KEY_LENGTH",
    "WORKSPACE_ID_PATTERN",
    "AuthPrincipal",
    "CandidateFrame",
    "CompletedPart",
    "ConfirmedCharacter",
    "ExtractedFrame",
    "FaceBox",
    "Job",
    "JobState",
    "MediaAnalysisDocument",
    "MediaAnalysisResult",
    "MediaNormalizeOutput",
    "MediaProbe",
    "MultipartUploadInit",
    "PresignedPart",
    "Project",
    "QueueReceipt",
    "QueuedStageMessage",
    "ShotBoundary",
    "SourceAsset",
    "SpeakerCluster",
    "SpeakerDiarizationResult",
    "SpeakerDocument",
    "SpeakerMapping",
    "SpeakerTurn",
    "StageMessage",
    "StageName",
    "StageRun",
    "StoryBeat",
    "StoryBuildResult",
    "StoryDocument",
    "StoryScene",
    "StorySignals",
    "StorySource",
    "StoryTimeRange",
    "TranscriptDocument",
    "TranscriptResult",
    "TranscriptSegment",
    "TranscriptWord",
    "build_tenant_object_key",
    "is_tenant_job_artifact_key",
    "is_tenant_source_key",
    "is_tenant_working_key",
    "story_document_to_dict",
    "utc_now",
    "working_prefix",
]
