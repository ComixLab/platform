import type { ConfirmCharacterDTO, SpeakerMappingDTO, SpeakersResponse } from "@comixlab/schemas";

export type SpeakerNames = Record<string, string>;

export function initialNames(res: SpeakersResponse): SpeakerNames {
  const initial: SpeakerNames = {};
  for (const sp of res.speakers) {
    initial[sp.speaker_id] = sp.suggested_name || sp.speaker_id;
  }
  return initial;
}

/** Builds the confirm request: one character per detected speaker, mapped 1:1. */
export function buildConfirmPayload(
  data: SpeakersResponse,
  names: SpeakerNames,
): { characters: ConfirmCharacterDTO[]; mappings: SpeakerMappingDTO[] } {
  const characters = data.speakers.map((sp, idx) => ({
    id: `char_${idx + 1}`,
    name: (names[sp.speaker_id] ?? sp.suggested_name).trim() || `Speaker ${idx + 1}`,
    aliases: [],
  }));
  const mappings = data.speakers.map((sp, idx) => ({
    speaker_id: sp.speaker_id,
    character_id: `char_${idx + 1}`,
  }));
  return { characters, mappings };
}
