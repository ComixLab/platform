import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ComicCanvas } from "@/components/studio/comic-canvas";
import { DEMO_PUBLICATION } from "@/domain/demo-publication";

describe("ComicCanvas component", () => {
  it("renders bilingual English and Devanagari bubbles as HTML buttons without SVG text", () => {
    const onSelectPanel = vi.fn();
    const onSelectBubble = vi.fn();
    const page = DEMO_PUBLICATION.pages[0]!;

    const { container } = render(
      <ComicCanvas
        page={page}
        zoom={1}
        selectedPanelId="panel_001"
        selectedBubbleId="bub_02"
        onSelectPanel={onSelectPanel}
        onSelectBubble={onSelectBubble}
      />,
    );

    expect(container.querySelectorAll("svg text")).toHaveLength(0);
    expect(screen.getByText(/नमस्ते! चाय तैयार है/)).toBeInTheDocument();
    expect(screen.getByText("WHOOSH!!")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Edit sfx bubble: WHOOSH!!/ }));
    expect(onSelectBubble).toHaveBeenCalledWith("panel_003", "bub_04");
  });
});
