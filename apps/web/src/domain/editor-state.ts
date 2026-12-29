/**
 * Pure immutable comic studio editor state & reducer with undo/redo and base_revision_id tracking.
 */
import type {
  PublicationBubbleDTO,
  PublicationPageDTO,
  PublicationRectDTO,
  PublicationResponse,
} from "@comixlab/schemas";
import { clampRect } from "@/domain/canvas-geometry";

const MAX_HISTORY = 40;

export interface EditorState {
  publication: PublicationResponse;
  baseRevisionId: string;
  activePageNumber: number;
  selectedPanelId: string | null;
  selectedBubbleId: string | null;
  zoom: number;
  dirty: boolean;
  /** Publication as loaded; `dirty` means the current one differs, even after history truncation. */
  clean: PublicationResponse;
  past: PublicationResponse[];
  future: PublicationResponse[];
}

export type BubblePatch = Partial<Pick<PublicationBubbleDTO, "text" | "kind" | "tail_direction">> & {
  box?: PublicationRectDTO;
};

export type EditorAction =
  | { type: "select_page"; pageNumber: number }
  | { type: "select_panel"; panelId: string | null }
  | { type: "select_bubble"; panelId: string; bubbleId: string }
  | { type: "set_zoom"; zoom: number }
  | { type: "update_bubble"; panelId: string; bubbleId: string; patch: BubblePatch }
  | { type: "nudge_bubble"; panelId: string; bubbleId: string; dx: number; dy: number }
  | { type: "undo" }
  | { type: "redo" };

export function createEditorState(publication: PublicationResponse): EditorState {
  const firstPage = publication.pages[0];
  const firstPanel = firstPage?.panels[0];
  const firstBubble = firstPanel?.bubbles[0];
  return {
    publication,
    baseRevisionId: publication.revision_id,
    activePageNumber: firstPage?.page_number ?? 1,
    selectedPanelId: firstPanel?.panel_id ?? null,
    selectedBubbleId: firstBubble?.id ?? null,
    zoom: 1,
    dirty: false,
    clean: publication,
    past: [],
    future: [],
  };
}

function mapBubble(
  pages: PublicationPageDTO[],
  panelId: string,
  bubbleId: string,
  updater: (bubble: PublicationBubbleDTO) => PublicationBubbleDTO,
): PublicationPageDTO[] {
  return pages.map((page) => ({
    ...page,
    panels: page.panels.map((panel) => {
      if (panel.panel_id !== panelId) {
        return panel;
      }
      return {
        ...panel,
        bubbles: panel.bubbles.map((b) => (b.id === bubbleId ? updater(b) : b)),
      };
    }),
  }));
}

function commitPublication(state: EditorState, nextPub: PublicationResponse): EditorState {
  const past = [...state.past.slice(-(MAX_HISTORY - 1)), state.publication];
  return { ...state, publication: nextPub, dirty: nextPub !== state.clean, past, future: [] };
}

function sameBubble(a: PublicationBubbleDTO, b: PublicationBubbleDTO): boolean {
  return (
    a.text === b.text &&
    a.kind === b.kind &&
    a.tail_direction === b.tail_direction &&
    a.box.x === b.box.x &&
    a.box.y === b.box.y &&
    a.box.w === b.box.w &&
    a.box.h === b.box.h
  );
}

/** Applies `change` to one bubble; returns the unchanged state when nothing actually changed. */
function commitBubbleChange(
  state: EditorState,
  panelId: string,
  bubbleId: string,
  change: (bubble: PublicationBubbleDTO) => PublicationBubbleDTO,
): EditorState {
  let changed = false;
  const nextPages = mapBubble(state.publication.pages, panelId, bubbleId, (bubble) => {
    const next = change(bubble);
    changed = !sameBubble(bubble, next);
    return changed ? next : bubble;
  });
  if (!changed) return state;
  return commitPublication(state, { ...state.publication, pages: nextPages });
}

function applyBubbleUpdate(
  state: EditorState,
  panelId: string,
  bubbleId: string,
  patch: BubblePatch,
): EditorState {
  return commitBubbleChange(state, panelId, bubbleId, (bubble) => ({
    ...bubble,
    text: patch.text ?? bubble.text,
    kind: patch.kind ?? bubble.kind,
    tail_direction: patch.tail_direction ?? bubble.tail_direction,
    box: patch.box ? clampRect(patch.box) : bubble.box,
  }));
}

function applyBubbleNudge(
  state: EditorState,
  panelId: string,
  bubbleId: string,
  dx: number,
  dy: number,
): EditorState {
  return commitBubbleChange(state, panelId, bubbleId, (bubble) => ({
    ...bubble,
    box: clampRect({ ...bubble.box, x: bubble.box.x + dx, y: bubble.box.y + dy }),
  }));
}

function applyUndo(state: EditorState): EditorState {
  const prev = state.past.at(-1);
  if (!prev) {
    return state;
  }
  return {
    ...state,
    publication: prev,
    past: state.past.slice(0, -1),
    future: [state.publication, ...state.future],
    dirty: prev !== state.clean,
  };
}

function applyRedo(state: EditorState): EditorState {
  const next = state.future[0];
  if (!next) {
    return state;
  }
  return {
    ...state,
    publication: next,
    past: [...state.past, state.publication],
    future: state.future.slice(1),
    dirty: next !== state.clean,
  };
}

export function editorReducer(state: EditorState, action: EditorAction): EditorState {
  switch (action.type) {
    case "select_page":
      return { ...state, activePageNumber: action.pageNumber, selectedBubbleId: null };
    case "select_panel":
      return { ...state, selectedPanelId: action.panelId, selectedBubbleId: null };
    case "select_bubble":
      return { ...state, selectedPanelId: action.panelId, selectedBubbleId: action.bubbleId };
    case "set_zoom":
      return { ...state, zoom: Math.max(0.5, Math.min(1.75, action.zoom)) };
    case "update_bubble":
      return applyBubbleUpdate(state, action.panelId, action.bubbleId, action.patch);
    case "nudge_bubble":
      return applyBubbleNudge(state, action.panelId, action.bubbleId, action.dx, action.dy);
    case "undo":
      return applyUndo(state);
    case "redo":
      return applyRedo(state);
  }
}

export function findSelectedBubble(state: EditorState): PublicationBubbleDTO | null {
  if (!state.selectedPanelId || !state.selectedBubbleId) {
    return null;
  }
  const page = state.publication.pages.find((p) => p.page_number === state.activePageNumber);
  const panel = page?.panels.find((p) => p.panel_id === state.selectedPanelId);
  return panel?.bubbles.find((b) => b.id === state.selectedBubbleId) ?? null;
}
