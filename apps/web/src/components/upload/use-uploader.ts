"use client";

import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { useRouter } from "next/navigation";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import type { UploadPhase } from "@/components/upload/upload-dropzone";
import {
  resolveVideoMime,
  runUploadFlow,
  type ActiveUpload,
  type UploadFlowInput,
} from "@/components/upload/upload-flow";
import { useWorkspace } from "@/components/workspace-context";
import type { RequestContext, UploadProgress } from "@/ports/api-port";

const DEFAULT_STYLE_NOTES = "Clean ink linework, warm halftone shadows";
type StartArgs = Pick<UploadFlowInput, "file" | "contentType" | "title" | "styleNotes">;

async function abortRemote(active: ActiveUpload, ctx: RequestContext) {
  await defaultApiAdapter
    .abortUpload(active.projectId, active.uploadId, active.objectKey, ctx)
    .catch(() => undefined);
}

async function cancelUpload(
  abortRef: MutableRefObject<AbortController | null>,
  activeRef: MutableRefObject<ActiveUpload | null>,
  ctx: RequestContext,
  reset: () => void,
) {
  const controller = abortRef.current;
  controller?.abort();
  const active = activeRef.current;
  activeRef.current = null;
  if (active) await abortRemote(active, ctx);
  // A newer upload may have started while the remote abort was pending: leave its state alone.
  if (abortRef.current === controller) reset();
}

/**
 * Before completion starts the multipart upload is certainly incomplete: release it.
 * Once completing, the server may already have finalised it, so never abort then.
 */
async function releaseIfIncomplete(
  activeRef: MutableRefObject<ActiveUpload | null>,
  completing: boolean,
  ctx: RequestContext,
) {
  const active = activeRef.current;
  if (!active || completing) return;
  activeRef.current = null;
  await abortRemote(active, ctx);
}

function useFormFields() {
  const [title, setTitle] = useState("");
  const [styleNotes, setStyleNotes] = useState(DEFAULT_STYLE_NOTES);
  const [rightsChecked, setRightsChecked] = useState(false);
  return { title, setTitle, styleNotes, setStyleNotes, rightsChecked, setRightsChecked };
}

/** Unmount only suppresses the post-upload navigation; the upload itself keeps running. */
function useMountedRef() {
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  return mountedRef;
}

function useUploadSession() {
  const router = useRouter();
  const { toRequestContext } = useWorkspace();
  const abortRef = useRef<AbortController | null>(null);
  const activeRef = useRef<ActiveUpload | null>(null);
  const mountedRef = useMountedRef();
  const [phase, setPhase] = useState<UploadPhase>("idle");
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const cancel = () =>
    cancelUpload(abortRef, activeRef, toRequestContext(), () => {
      setPhase("idle");
      setProgress(null);
    });

  async function start(args: StartArgs) {
    const controller = new AbortController();
    abortRef.current = controller;
    let completing = false;
    setErrorMessage(null);
    setProgress(null);
    setPhase("uploading");
    try {
      const jobId = await runUploadFlow({
        ...args,
        ctx: toRequestContext(controller.signal),
        signal: controller.signal,
        onProgress: setProgress,
        onActive: (active) => (activeRef.current = active),
        onCompleting: () => void ((completing = true), setPhase("completing")),
      });
      if (mountedRef.current) router.push(`/jobs/${encodeURIComponent(jobId)}`);
    } catch (err) {
      if (controller.signal.aborted) return;
      await releaseIfIncomplete(activeRef, completing, toRequestContext());
      setPhase("error");
      setErrorMessage(err instanceof Error ? err.message : "Upload failed. Try again.");
    }
  }

  return { phase, progress, errorMessage, setErrorMessage, cancel, start };
}

export function useUploader() {
  const fields = useFormFields();
  const session = useUploadSession();
  const [file, setFile] = useState<File | null>(null);
  const isBusy = session.phase === "uploading" || session.phase === "completing";

  function selectFile(selected: File | null) {
    session.setErrorMessage(null);
    if (!selected) return setFile(null);
    if (!resolveVideoMime(selected)) {
      return session.setErrorMessage("Choose an MP4, MOV, WebM, or MKV video file.");
    }
    setFile(selected);
    if (!fields.title.trim()) fields.setTitle(selected.name.replace(/\.[^.]+$/, "").slice(0, 80));
  }

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const contentType = file ? resolveVideoMime(file) : null;
    if (!file || !contentType || !fields.rightsChecked || !fields.title.trim()) {
      session.setErrorMessage("Add an issue title, select a supported video, and confirm rights.");
      return;
    }
    void session.start({ file, contentType, title: fields.title, styleNotes: fields.styleNotes });
  }

  return {
    fields,
    file,
    isBusy,
    phase: session.phase,
    progress: session.progress,
    errorMessage: session.errorMessage,
    canSubmit: !isBusy && Boolean(file) && fields.rightsChecked && Boolean(fields.title.trim()),
    selectFile,
    cancel: session.cancel,
    submit,
  };
}
