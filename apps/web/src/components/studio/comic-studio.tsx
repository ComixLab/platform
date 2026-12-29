"use client";

import { useEffect, useReducer, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Download, Redo2, Undo2, ZoomIn, ZoomOut } from "lucide-react";
import type { PublicationResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { BubbleInspector } from "@/components/studio/bubble-inspector";
import { ComicCanvas } from "@/components/studio/comic-canvas";
import { ComicButton, ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import { useWorkspace } from "@/components/workspace-context";
import { DEMO_PUBLICATION } from "@/domain/demo-publication";
import {
  createEditorState,
  editorReducer,
  findSelectedBubble,
  type EditorAction,
} from "@/domain/editor-state";

const EDITABLE_TAGS = new Set(["INPUT", "TEXTAREA", "SELECT"]);

function useStudioShortcuts(dispatch: React.Dispatch&lt;EditorAction&gt;) {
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
    &lt;div className=&quot;space-y-4&quot;&gt;
      <ComicCard className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <Link
            href={isDemo ? "/" : `/jobs/${encodeURIComponent(state.publication.job_id)}`}
            aria-label="Back to studio desk"
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-[#111111]/20 bg-[#fffdf7] text-[#111111] hover:bg-[#f4efe4]"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-comic text-base font-bold text-[#111111]">
                {isDemo ? "Demo Issue — Bengaluru Monsoon" : `Issue ${state.publication.job_id}`}
              </span>
              <SpeechBadge tone={isDemo ? "gold" : "emerald"}>
                {isDemo ? "Demo" : "Live"}
              </SpeechBadge>
              {state.dirty ? <SpeechBadge tone="red">Edited locally</SpeechBadge> : null}
            </div>
            <p className="font-mono text-[11px] text-[#4a4a4a]">
              Revision {state.baseRevisionId} · {state.publication.page_spec.format_preset}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <ComicButton
            compact
            aria-label="Undo"
            title="Undo (Ctrl+Z)"
            disabled={state.past.length === 0}
            onClick={() => dispatch({ type: "undo" })}
          >
            <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden sm:inline">Undo</span>
          </ComicButton>
          <ComicButton
            compact
            aria-label="Redo"
            title="Redo (Ctrl+Shift+Z)"
            disabled={state.future.length === 0}
            onClick={() => dispatch({ type: "redo" })}
          >
            <Redo2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden sm:inline">Redo</span>
          </ComicButton>

          <div className="mx-1 hidden h-6 w-px bg-[#111111]/15 sm:block" />

          <ComicButton
            compact
            aria-label="Zoom out"
            onClick={() => dispatch({ type: "set_zoom", zoom: state.zoom - 0.15 })}
          >
            <ZoomOut className="h-3.5 w-3.5" aria-hidden="true" />
          </ComicButton>
          <span className="min-w-[46px] text-center font-mono text-xs font-bold tabular-nums">
            {Math.round(state.zoom * 100)}%
          </span>
          <ComicButton
            compact
            aria-label="Zoom in"
            onClick={() => dispatch({ type: "set_zoom", zoom: state.zoom + 0.15 })}
          >
            <ZoomIn className="h-3.5 w-3.5" aria-hidden="true" />
          </ComicButton>

          {!isDemo ? (
            <Link
              href={`/jobs/${encodeURIComponent(state.publication.job_id)}`}
              className="comic-btn ml-1 inline-flex min-h-[38px] items-center gap-1.5 rounded-lg bg-[#ffb703] px-3 text-xs font-bold text-[#111111]"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Exports</span>
            </Link>
          ) : null}
        </div>
      </ComicCard>

      <div className="grid gap-5 xl:grid-cols-12">
        <aside aria-label="Comic pages" className="xl:col-span-2">
          <ComicCard className="p-3">
            <p className="text-xs font-bold text-[#111111]">
              Pages ({state.publication.pages.length})
            </p>
            <div className="mt-2.5 flex gap-2 overflow-x-auto xl:flex-col">
              {state.publication.pages.map((page) => {
                const isActive = page.page_number === state.activePageNumber;
                return (
                  <button
                    key={page.page_number}
                    type="button"
                    onClick={() =>
                      dispatch({ type: "select_page", pageNumber: page.page_number })
                    }
                    className={`comic-page-strip-item min-h-[44px] min-w-[96px] cursor-pointer rounded-lg border-2 p-2.5 text-left transition-colors ${
                      isActive
                        ? "border-[#111111] bg-[#ffb703]/35 text-[#111111]"
                        : "border-[#111111]/15 bg-[#f4efe4] hover:border-[#111111]/50"
                    }`}
                  >
                    <span className="block text-xs font-bold">Page {page.page_number}</span>
                    <span className="font-mono text-[10px] text-[#4a4a4a]">
                      {page.panels.length} panels
                    </span>
                  </button>
                );
              })}
            </div>
          </ComicCard>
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
    &lt;/div&gt;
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

  return &lt;LoadedStudio publication={publication} isDemo={isDemo} /&gt;;
}
