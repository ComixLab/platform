import Link from "next/link";
import { ArrowLeft, Download, Redo2, Undo2, ZoomIn, ZoomOut } from "lucide-react";
import { ComicButton, ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import type { EditorAction, EditorState } from "@/domain/editor-state";

const ZOOM_STEP = 0.15;

interface ToolbarProps {
  state: EditorState;
  isDemo: boolean;
  dispatch: React.Dispatch<EditorAction>;
}

function StudioTitle({ state, isDemo }: Omit<ToolbarProps, "dispatch">) {
  const jobHref = `/jobs/${encodeURIComponent(state.publication.job_id)}`;
  return (
    <div className="flex flex-wrap items-center gap-2.5">
      <Link
        href={isDemo ? "/" : jobHref}
        aria-label="Back to studio desk"
        className="inline-flex h-11 w-11 items-center justify-center rounded-lg border border-[#111111]/20 bg-[#fffdf7] text-[#111111] hover:bg-[#f4efe4]"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
      </Link>
      <div>
        <div className="flex items-center gap-2">
          <span className="font-comic text-base font-bold text-[#111111]">
            {isDemo ? "Demo Issue — Bengaluru Monsoon" : `Issue ${state.publication.job_id}`}
          </span>
          <SpeechBadge tone={isDemo ? "gold" : "emerald"}>{isDemo ? "Demo" : "Live"}</SpeechBadge>
          {state.dirty ? <SpeechBadge tone="red">Edited locally</SpeechBadge> : null}
        </div>
        <p className="font-mono text-[11px] text-[#4a4a4a]">
          Revision {state.baseRevisionId} · {state.publication.page_spec.format_preset}
        </p>
      </div>
    </div>
  );
}

export function StudioToolbar({ state, isDemo, dispatch }: ToolbarProps) {
  return (
    <ComicCard className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <StudioTitle state={state} isDemo={isDemo} />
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
          onClick={() => dispatch({ type: "set_zoom", zoom: state.zoom - ZOOM_STEP })}
        >
          <ZoomOut className="h-3.5 w-3.5" aria-hidden="true" />
        </ComicButton>
        <span className="min-w-[46px] text-center font-mono text-xs font-bold tabular-nums">
          {Math.round(state.zoom * 100)}%
        </span>
        <ComicButton
          compact
          aria-label="Zoom in"
          onClick={() => dispatch({ type: "set_zoom", zoom: state.zoom + ZOOM_STEP })}
        >
          <ZoomIn className="h-3.5 w-3.5" aria-hidden="true" />
        </ComicButton>
        {!isDemo ? (
          <Link
            href={`/jobs/${encodeURIComponent(state.publication.job_id)}`}
            className="comic-btn ml-1 inline-flex min-h-[44px] min-w-[44px] items-center gap-1.5 rounded-lg bg-[#ffb703] px-3 text-xs font-bold text-[#111111]"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Exports</span>
          </Link>
        ) : null}
      </div>
    </ComicCard>
  );
}
