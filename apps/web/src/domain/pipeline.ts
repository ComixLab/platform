/**
 * Pure 10-stage pipeline metadata and progress helpers (no React or network imports).
 */
import type { JobState, StageRunDTO } from "@comixlab/schemas";

export interface PipelineStageMeta {
  index: number;
  id: string;
  label: string;
  shortLabel: string;
  pool: "media" | "ai" | "render";
}

export const PIPELINE_STAGES: readonly PipelineStageMeta[] = [
  { index: 1, id: "comixlab.media.validate", label: "Validate Video", shortLabel: "Validate", pool: "media" },
  { index: 2, id: "comixlab.media.normalize", label: "Normalize Media", shortLabel: "Normalize", pool: "media" },
  { index: 3, id: "comixlab.ai.transcribe", label: "Transcribe Audio", shortLabel: "Transcribe", pool: "ai" },
  { index: 4, id: "comixlab.media.analyze", label: "Analyze Shots & Faces", shortLabel: "Analyze", pool: "media" },
  { index: 5, id: "comixlab.ai.identify-speakers", label: "Identify Speakers", shortLabel: "Speakers", pool: "ai" },
  { index: 6, id: "comixlab.ai.build-story", label: "Build Story Script", shortLabel: "Story", pool: "ai" },
  { index: 7, id: "comixlab.ai.plan-pages", label: "Plan Comic Pages", shortLabel: "Page Plan", pool: "ai" },
  { index: 8, id: "comixlab.media.stylize", label: "Stylize Ink Panels", shortLabel: "Stylize", pool: "media" },
  { index: 9, id: "comixlab.render.compose", label: "Compose Comic Issue", shortLabel: "Compose", pool: "render" },
  { index: 10, id: "comixlab.render.export", label: "Export PDF / PNG / ZIP", shortLabel: "Export", pool: "render" },
] as const;

export type StageVisualStatus = "pending" | "running" | "waiting_for_user" | "succeeded" | "failed";

export interface ResolvedStageStep {
  meta: PipelineStageMeta;
  status: StageVisualStatus;
  attempt: number;
  errorCode: string | null;
}

export function resolvePipelineSteps(stages: readonly StageRunDTO[]): ResolvedStageStep[] {
  const latestByStage = new Map<string, StageRunDTO>();
  for (const run of stages) {
    latestByStage.set(run.stage, run);
  }
  return PIPELINE_STAGES.map((meta) => {
    const run = latestByStage.get(meta.id);
    if (!run) {
      return { meta, status: "pending", attempt: 0, errorCode: null };
    }
    const status = normalizeStageStatus(run.status);
    return {
      meta,
      status,
      attempt: run.attempt,
      errorCode: run.error_code ?? null,
    };
  });
}

function normalizeStageStatus(raw: string): StageVisualStatus {
  if (raw === "succeeded" || raw === "failed" || raw === "running" || raw === "waiting_for_user") {
    return raw;
  }
  return "pending";
}

export function computePipelineProgress(steps: readonly ResolvedStageStep[]): number {
  if (steps.length === 0) {
    return 0;
  }
  let score = 0;
  for (const step of steps) {
    if (step.status === "succeeded") {
      score += 1;
    } else if (step.status === "running" || step.status === "waiting_for_user") {
      score += 0.5;
    }
  }
  return Math.round((score / steps.length) * 100);
}

export function isTerminalJobState(state: JobState): boolean {
  return state === "succeeded" || state === "failed" || state === "cancelled";
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}
