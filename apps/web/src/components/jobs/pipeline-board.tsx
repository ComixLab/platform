"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Loader2,
  PenTool,
  RefreshCw,
  UserCheck,
} from "lucide-react";
import type { JobResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { ExportPanel } from "@/components/jobs/export-panel";
import { SpeakerConfirmCard } from "@/components/jobs/speaker-confirm-card";
import { ComicButton, ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import { useWorkspace } from "@/components/workspace-context";
import {
  computePipelineProgress,
  isTerminalJobState,
  resolvePipelineSteps,
  type ResolvedStageStep,
  type StageVisualStatus,
} from "@/domain/pipeline";

const POLL_INTERVAL_MS = 3000;

const STATUS_BADGE_TONE: Record<StageVisualStatus, "muted" | "gold" | "cyan" | "red" | "emerald"> =
  {
    pending: "muted",
    running: "cyan",
    waiting_for_user: "gold",
    succeeded: "emerald",
    failed: "red",
  };

function StageStatusIcon({ status }: { status: StageVisualStatus }) {
  if (status === "succeeded") {
    return <CheckCircle2 className="h-4 w-4 text-[#16a34a]" aria-hidden="true" />;
  }
  if (status === "running") {
    return <Loader2 className="h-4 w-4 animate-spin text-[#0096c7]" aria-hidden="true" />;
  }
  if (status === "waiting_for_user") {
    return <UserCheck className="h-4 w-4 text-[#d97706]" aria-hidden="true" />;
  }
  if (status === "failed") {
    return <AlertCircle className="h-4 w-4 text-[#e63946]" aria-hidden="true" />;
  }
  return <Clock className="h-4 w-4 text-[#4a4a4a]/60" aria-hidden="true" />;
}

function StageCard({ step }: { step: ResolvedStageStep }) {
  return (
    <li className="flex flex-col justify-between rounded-lg border border-[#111111]/20 bg-[#fffdf7] p-3.5">
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-xs font-bold text-[#4a4a4a]">
          {String(step.meta.index).padStart(2, "0")}
        </span>
        <StageStatusIcon status={step.status} />
      </div>
      <div className="mt-2.5">
        <p className="text-sm font-bold text-[#111111]">{step.meta.shortLabel}</p>
        <p className="mt-0.5 text-[11px] text-[#4a4a4a]">{step.meta.label}</p>
      </div>
      <div className="mt-3 flex items-center justify-between gap-1">
        <SpeechBadge tone={STATUS_BADGE_TONE[step.status]}>
          {step.status.replaceAll("_", " ")}
        </SpeechBadge>
        <span className="font-mono text-[10px] text-[#4a4a4a]">{step.meta.pool}</span>
      </div>
      {step.errorCode ? (
        <p className="mt-1.5 font-mono text-[11px] font-semibold text-[#991b1b]">
          {step.errorCode}
        </p>
      ) : null}
    </li>
  );
}

function PipelineHeader({
  jobId,
  state,
  canOpenStudio,
  onRefresh,
}: {
  jobId: string;
  state: string | null;
  canOpenStudio: boolean;
  onRefresh: () => void;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="font-comic text-3xl font-bold text-[#111111]">Pipeline status</h1>
          {state ? <SpeechBadge tone="cyan">{state}</SpeechBadge> : null}
        </div>
        <p className="mt-1 font-mono text-xs text-[#4a4a4a]">{jobId}</p>
      </div>

      <div className="flex flex-wrap gap-2">
        <ComicButton compact variant="secondary" onClick={onRefresh}>
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Refresh</span>
        </ComicButton>
        {canOpenStudio ? (
          <Link
            href={`/studio/${encodeURIComponent(jobId)}`}
            className="comic-btn inline-flex min-h-[38px] items-center gap-1.5 rounded-lg bg-[#e63946] px-4 text-xs font-bold text-white"
          >
            <PenTool className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Open comic studio</span>
          </Link>
        ) : null}
      </div>
    </div>
  );
}

function isExportReady(job: JobResponse | null, steps: readonly ResolvedStageStep[]): boolean {
  if (job?.state === "succeeded") return true;
  return steps.some((s) => s.meta.index === 10 && s.status === "succeeded");
}

function isStudioReady(job: JobResponse | null, steps: readonly ResolvedStageStep[]): boolean {
  if (job?.state === "succeeded") return true;
  return steps.some((s) => s.meta.index === 9 && s.status === "succeeded");
}

export function PipelineBoard({ jobId }: { jobId: string }) {
  const { toRequestContext } = useWorkspace();
  const [job, setJob] = useState<JobResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchJob = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const res = await defaultApiAdapter.getJob(jobId, toRequestContext(signal));
        setJob(res);
        setError(null);
      } catch (err) {
        if (!signal?.aborted) {
          setError(err instanceof Error ? err.message : "Could not load job status.");
        }
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [jobId, toRequestContext],
  );

  useEffect(() => {
    const controller = new AbortController();
    void fetchJob(controller.signal);
    return () => controller.abort();
  }, [fetchJob]);

  useEffect(() => {
    if (!job || isTerminalJobState(job.state)) {
      return;
    }
    const controller = new AbortController();
    const timer = window.setInterval(() => void fetchJob(controller.signal), POLL_INTERVAL_MS);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [job, fetchJob]);

  const steps = resolvePipelineSteps(job?.stages ?? []);
  const progress = computePipelineProgress(steps);
  const canOpenStudio = isStudioReady(job, steps);
  const exportReady = isExportReady(job, steps);

  return (
    <div className="space-y-6">
      <ComicCard className="p-6">
        <PipelineHeader
          jobId={jobId}
          state={job?.state ?? null}
          canOpenStudio={canOpenStudio}
          onRefresh={() => void fetchJob()}
        />

        <div className="mt-5">
          <div className="flex items-center justify-between text-xs font-semibold text-[#111111]">
            <span>Ten-stage completion</span>
            <span className="font-mono tabular-nums">{progress}%</span>
          </div>
          <div className="mt-1.5 h-2.5 overflow-hidden rounded-full border border-[#111111] bg-[#f4efe4]">
            <div
              className="h-full bg-[#16a34a] transition-[width] duration-200"
              style={{ width: `${Math.max(progress, 3)}%` }}
            />
          </div>
        </div>

        {loading ? <p className="mt-4 text-sm text-[#4a4a4a]">Loading stage runs...</p> : null}

        {error ? (
          <p
            role="alert"
            className="mt-4 rounded-lg border border-[#e63946] bg-[#fee2e2] px-3.5 py-2.5 text-xs font-semibold text-[#991b1b]"
          >
            {error}
          </p>
        ) : null}

        <ol className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {steps.map((step) => (
            <StageCard key={step.meta.id} step={step} />
          ))}
        </ol>
      </ComicCard>

      {job?.state === "waiting_for_user" ? (
        <SpeakerConfirmCard jobId={jobId} onConfirmed={() => void fetchJob()} />
      ) : null}

      <ExportPanel jobId={jobId} canExport={canOpenStudio} exportReady={exportReady} />
    </div>
  );
}
