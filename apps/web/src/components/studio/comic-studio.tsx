"use client";

import { useEffect, useReducer, useState } from "react";
import Link from "next/link";
import type { PublicationResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { BubbleInspector } from "@/components/studio/bubble-inspector";
import { ComicCanvas } from "@/components/studio/comic-canvas";
import { PageStrip } from "@/components/studio/page-strip";
import { StudioToolbar } from "@/components/studio/studio-toolbar";
import { ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import { useWorkspace } from "@/components/workspace-context";
import { DEMO_PUBLICATION } from "@/domain/demo-publication";
import {
  createEditorState,
  editorReducer,
  findSelectedBubble,
  type EditorAction,
} from "@/domain/editor-state";

const EDITABLE_TAGS = new Set(["INPUT", "TEXTAREA", "SELECT"]);

function useStudioShortcuts(dispatch: React.Dispatch<EditorAction>) {
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const tag = (e.target as HTMLElement | null)?.tagName ?? "";
      if (EDITABLE_TAGS.has(tag)) {
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        dispatch({ type: e.shiftKey ? "redo" : "undo" });
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [dispatch]);
}

function LoadedStudio({
  publication,
  isDemo,
}: {
  publication: PublicationResponse;
  isDemo: boolean;
}) {
  const [state, dispatch] = useReducer(editorReducer, publication, createEditorState);
  useStudioShortcuts(dispatch);

  const activePage =
    state.publication.pages.find((p) => p.page_number === state.activePageNumber) ??
    state.publication.pages[0];
  const selectedBubble = findSelectedBubble(state);

  return (
    <div className="space-y-4">
      <StudioToolbar state={state} isDemo={isDemo} dispatch={dispatch} />

      <div className="grid gap-5 xl:grid-cols-12">
        <aside aria-label="Comic pages" className="xl:col-span-2">
          <PageStrip
            pages={state.publication.pages}
            activePageNumber={state.activePageNumber}
            onSelect={(pageNumber) => dispatch({ type: "select_page", pageNumber })}
          />
        </aside>

        <div className="xl:col-span-7">
          {activePage ? (
            <ComicCanvas
              page={activePage}
              zoom={state.zoom}
              selectedPanelId={state.selectedPanelId}
              selectedBubbleId={state.selectedBubbleId}
              onSelectPanel={(panelId) => dispatch({ type: "select_panel", panelId })}
              onSelectBubble={(panelId, bubbleId) =>
                dispatch({ type: "select_bubble", panelId, bubbleId })
              }
            />
          ) : null}
        </div>

        <aside aria-label="Bubble editor" className="xl:col-span-3">
          <BubbleInspector
            panelId={state.selectedPanelId}
            bubble={selectedBubble}
            onUpdate={(panelId, bubbleId, patch) =>
              dispatch({ type: "update_bubble", panelId, bubbleId, patch })
            }
            onNudge={(panelId, bubbleId, dx, dy) =>
              dispatch({ type: "nudge_bubble", panelId, bubbleId, dx, dy })
            }
          />
        </aside>
      </div>
    </div>
  );
}

export function ComicStudio({ jobId }: { jobId: string }) {
  const { toRequestContext } = useWorkspace();
  const isDemo = jobId === "demo";
  const [publication, setPublication] = useState<PublicationResponse | null>(
    isDemo ? DEMO_PUBLICATION : null,
  );
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!isDemo);

  useEffect(() => {
    if (isDemo) {
      setPublication(DEMO_PUBLICATION);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    defaultApiAdapter
      .getPublication(jobId, toRequestContext(controller.signal))
      .then((res) => setPublication(res))
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load publication.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [isDemo, jobId, toRequestContext]);

  if (loading) {
    return (
      <ComicCard className="p-8 text-center">
        <SpeechBadge tone="gold">Loading issue</SpeechBadge>
        <p className="mt-3 text-sm font-medium text-[#4a4a4a]">
          Fetching composed pages and speech bubbles for {jobId}...
        </p>
      </ComicCard>
    );
  }

  if (error || !publication) {
    return (
      <ComicCard className="p-6">
        <SpeechBadge tone="red">Publication unavailable</SpeechBadge>
        <p className="mt-3 text-sm font-semibold text-[#991b1b]">
          {error ?? "No publication found for this job."}
        </p>
        <div className="mt-4 flex flex-wrap gap-3">
          <Link
            href={`/jobs/${encodeURIComponent(jobId)}`}
            className="comic-btn inline-flex min-h-[40px] items-center rounded-lg bg-[#ffb703] px-4 text-xs font-bold text-[#111111]"
          >
            Back to pipeline
          </Link>
          <Link
            href="/studio/demo"
            className="comic-btn inline-flex min-h-[40px] items-center rounded-lg bg-[#fffdf7] px-4 text-xs font-bold text-[#111111]"
          >
            Open demo issue
          </Link>
        </div>
      </ComicCard>
    );
  }

  return <LoadedStudio publication={publication} isDemo={isDemo} />;
}
