import { describe, expect, it } from "vitest";
import { DEMO_PUBLICATION } from "@/domain/demo-publication";
import { createEditorState, editorReducer, findSelectedBubble } from "@/domain/editor-state";

describe("comic studio editor state reducer", () => {
  it("tracks baseRevisionId and supports bubble updates with undo/redo", () => {
    const initial = createEditorState(DEMO_PUBLICATION);
    expect(initial.baseRevisionId).toBe("rev_demo_001");
    expect(initial.dirty).toBe(false);

    const updated = editorReducer(initial, {
      type: "update_bubble",
      panelId: "panel_001",
      bubbleId: "bub_02",
      patch: { text: "चाय और कॉमिक्स दोनों रेडी हैं!" },
    });
    expect(updated.dirty).toBe(true);
    expect(updated.past).toHaveLength(1);

    const selected = editorReducer(updated, {
      type: "select_bubble",
      panelId: "panel_001",
      bubbleId: "bub_02",
    });
    expect(findSelectedBubble(selected)?.text).toBe("चाय और कॉमिक्स दोनों रेडी हैं!");

    const undone = editorReducer(selected, { type: "undo" });
    expect(findSelectedBubble(undone)?.text).toContain("नमस्ते");
    expect(undone.future).toHaveLength(1);

    const redone = editorReducer(undone, { type: "redo" });
    expect(findSelectedBubble(redone)?.text).toBe("चाय और कॉमिक्स दोनों रेडी हैं!");
  });

  it("nudges bubbles within normalized bounds and clamps zoom", () => {
    const initial = createEditorState(DEMO_PUBLICATION);
    const zoomed = editorReducer(initial, { type: "set_zoom", zoom: 4 });
    expect(zoomed.zoom).toBe(1.75);

    const nudged = editorReducer(initial, {
      type: "nudge_bubble",
      panelId: "panel_001",
      bubbleId: "bub_01",
      dx: -5,
      dy: -5,
    });
    const bub = nudged.publication.pages[0]!.panels[0]!.bubbles[0]!;
    expect(bub.box.x).toBe(0);
    expect(bub.box.y).toBe(0);
  });

  it("ignores updates that change nothing", () => {
    const initial = createEditorState(DEMO_PUBLICATION);
    const same = findSelectedBubble(initial)!;
    const out = editorReducer(initial, {
      type: "update_bubble",
      panelId: initial.selectedPanelId!,
      bubbleId: same.id,
      patch: { kind: same.kind },
    });
    expect(out).toBe(initial);
    expect(out.dirty).toBe(false);
  });

  it("stays dirty after undo when the history was truncated past the clean state", () => {
    let state = createEditorState(DEMO_PUBLICATION);
    const panelId = state.selectedPanelId!;
    const bubbleId = state.selectedBubbleId!;
    for (let i = 0; i < 41; i++) {
      state = editorReducer(state, { type: "update_bubble", panelId, bubbleId, patch: { text: `edit ${i}` } });
    }
    for (let i = 0; i < 40; i++) state = editorReducer(state, { type: "undo" });
    expect(state.past).toHaveLength(0);
    expect(state.dirty).toBe(true);
  });
});
