// Skill lists per part
import { ENGINE } from "./engine.ts";
import { GROUNDING } from "./grounding.ts";
import { LEVEL_NAMES } from "./level_names.ts";
import { LEVEL_QUESTIONS } from "./level_questions.ts";
import { NOTATION } from "./notation.ts";
import { PRACTICE_TEST } from "./practice_test.ts";
import { PROSE } from "./prose.ts";
import { READING } from "./reading.ts";
import { ROADMAP } from "./roadmap.ts";
import { VISUALS } from "./visuals.ts";

export const SHARED = [ENGINE, GROUNDING, PROSE, NOTATION];

export const PART_SKILLS: Record<string, string> = {
  outline: `${ROADMAP}\n\n${LEVEL_NAMES}`,
  section: `${VISUALS}\n\n${LEVEL_QUESTIONS}`,
  practice_test: `${VISUALS}\n\n${PRACTICE_TEST}`,
  reading_pick: READING,
  reading_questions: READING,
};

export function skillsFor(part: string): string {
  return [...SHARED, PART_SKILLS[part] ?? ""].filter(Boolean).join("\n\n");
}
