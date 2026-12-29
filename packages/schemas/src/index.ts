/**
 * Contract-first TypeScript API types re-exported from generated OpenAPI 3.1 bindings.
 * Never hand-author DTO shapes here; edit backend Pydantic models and run `make codegen`.
 */
import type { components, paths } from "../generated/ts/openapi.v1.ts";

export type { components, paths };

export type ApiSchemas = components["schemas"];
export type ProjectResponse = ApiSchemas["ProjectResponse"];
export type CreateProjectRequest = ApiSchemas["CreateProjectRequest"];
export type InitUploadRequest = ApiSchemas["InitUploadRequest"];
export type InitUploadResponse = ApiSchemas["InitUploadResponse"];
export type CompleteUploadRequest = ApiSchemas["CompleteUploadRequest"];
export type CompleteUploadResponse = ApiSchemas["CompleteUploadResponse"];
export type CompletedPartDTO = ApiSchemas["CompletedPartDTO"];
export type JobResponse = ApiSchemas["JobResponse"];
export type JobState = ApiSchemas["JobState"];
export type StageRunDTO = ApiSchemas["StageRunDTO"];
export type SpeakersResponse = ApiSchemas["SpeakersResponse"];
export type SpeakerClusterDTO = ApiSchemas["SpeakerClusterDTO"];
export type ConfirmSpeakersRequest = ApiSchemas["ConfirmSpeakersRequest"];
export type ConfirmCharacterDTO = ApiSchemas["ConfirmCharacterDTO"];
export type SpeakerMappingDTO = ApiSchemas["SpeakerMappingDTO"];
export type PublicationResponse = ApiSchemas["PublicationResponse"];
export type PublicationPageDTO = ApiSchemas["PublicationPageDTO"];
export type PublicationPanelDTO = ApiSchemas["PublicationPanelDTO"];
export type PublicationBubbleDTO = ApiSchemas["PublicationBubbleDTO"];
export type PublicationRectDTO = ApiSchemas["PublicationRectDTO"];
export type ExportResponse = ApiSchemas["ExportResponse"];
export type ExportArtifactDTO = ApiSchemas["ExportArtifactDTO"];
export type ExportTriggerRequest = ApiSchemas["ExportTriggerRequest"];
export type ExportTriggerResponse = ApiSchemas["ExportTriggerResponse"];
export type ExportStatus = ApiSchemas["ExportStatus"];
export type ExportSummaryDTO = ApiSchemas["ExportSummaryDTO"];
export type ExportStatusResponse = ApiSchemas["ExportStatusResponse"];
export type ExportListResponse = ApiSchemas["ExportListResponse"];
export type ExportDownloadResponse = ApiSchemas["ExportDownloadResponse"];
