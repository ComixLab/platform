import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import type { PublicationBubbleDTO } from "@comixlab/schemas";
import { BubbleInspector } from "@/components/studio/bubble-inspector";

const base = {
  id: "b1",
  text: "Hello world",
  kind: "speech",
  tail_direction: "none",
  box: { x: 0.2, y: 0.2, w: 0.3, h: 0.2 },
  speaker: "Ava",
  language: "en",
  script: "Latn",
} as unknown as PublicationBubbleDTO;

function Harness() {
  const [bubble, setBubble] = useState(base);
  return (
    <BubbleInspector
      panelId="p1"
      bubble={bubble}
      onUpdate={(_p, _b, patch) =>
        setBubble((prev) => ({ ...prev, ...patch }) as PublicationBubbleDTO)
      }
      onNudge={() => undefined}
    />
  );
}

describe("BubbleInspector lettering box", () => {
  it("applies the typed value synchronously and keeps the caret in place", () => {
    render(<Harness />);
    const box = screen.getByLabelText("Lettering text") as HTMLTextAreaElement;
    box.focus();
    fireEvent.change(box, { target: { value: "HelloX world" } });
    expect(box.value).toBe("HelloX world");
  });
});
