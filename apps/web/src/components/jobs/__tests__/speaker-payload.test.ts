import { describe, expect, it } from "vitest";
import { buildConfirmPayload, initialNames } from "@/components/jobs/speaker-payload";

const speakers = {
  speakers: [
    { speaker_id: "spk_a", suggested_name: "Asha" },
    { speaker_id: "spk_b", suggested_name: "" },
  ],
} as never;

describe("speaker payload", () => {
  it("uses the suggested name, falling back to the speaker id", () => {
    expect(initialNames(speakers)).toEqual({ spk_a: "Asha", spk_b: "spk_b" });
  });

  it("builds one character per speaker with matching ids in both arrays", () => {
    const { characters, mappings } = buildConfirmPayload(speakers, {
      spk_a: "  Asha K ",
      spk_b: "Ravi",
    });
    expect(characters.map((c) => c.name)).toEqual(["Asha K", "Ravi"]);
    expect(mappings).toEqual([
      { speaker_id: "spk_a", character_id: "char_1" },
      { speaker_id: "spk_b", character_id: "char_2" },
    ]);
    expect(characters.map((c) => c.id)).toEqual(mappings.map((m) => m.character_id));
  });

  it("falls back to a numbered name for whitespace-only input", () => {
    const { characters } = buildConfirmPayload(speakers, { spk_a: "   ", spk_b: "" });
    expect(characters.map((c) => c.name)).toEqual(["Speaker 1", "Speaker 2"]);
  });
});
