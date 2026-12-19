// Skill lists per part
import { ENGINE } from "./engine.ts";
import { FLASHCARDS } from "./flashcards.ts";
import { GROUNDING } from "./grounding.ts";
import { NOTATION } from "./notation.ts";
import { PRACTICE_TEST } from "./practice_test.ts";
import { PROSE } from "./prose.ts";
import { ROADMAP } from "./roadmap.ts";

export const SHARED = [ENGINE, GROUNDING, PROSE, NOTATION];

export const PART_SKILLS: Record<string, string> = {
  roadmap: ROADMAP,
  flashcards: FLASHCARDS,
  practice_test: PRACTICE_TEST,
};

export function skillsFor(part: string): string {
  return [...SHARED, PART_SKILLS[part] ?? ""].filter(Boolean).join("\n\n");
}
