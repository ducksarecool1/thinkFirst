// Sections, level names and practice kinds

export const PRACTICES = [
  "concept", "vocabulary", "formula", "problems", "graphing", "diagram", "reading", "events",
  "experiment", "writing", "research", "compare", "mistakes", "recall", "review", "test", "timed",
];
const MAX_SECTIONS = 10;

const EMPTY_NAME =
  /^(?:(?:level|session|day|lesson|part|section|unit|week|study|practice|review|test|quiz|flashcards?|learn|introduction|intro|overview|basics|final|topic|more|mixed|the|and|of|to)[\s\d:.,&-]*)+$/i;
// Reads like a question, not a skill
const ASKING = /\?|^(?:what|why|how|which|when|where|who|does|do|is|are|can)\b/i;

export function plainName(name: string): string {
  return name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

// Warning, match section_sizes in study.py
export function sectionSizes(count: number, asked?: unknown): number[] {
  const given = Array.isArray(asked) ? asked.map(Number) : [];
  if (
    given.length && given.length <= MAX_SECTIONS && given.every((n) => Number.isInteger(n) && n > 0) &&
    given.reduce((a, b) => a + b, 0) === count
  ) return given;
  const groups = Math.min(MAX_SECTIONS, Math.max(1, Math.floor(count / 3)));
  return Array.from({ length: groups }, (_, i) =>
    Math.floor(count / groups) + (i < count % groups ? 1 : 0));
}

function weakNames(names: string[], copies: string[]): number {
  const seen = new Set(copies.map(plainName));
  let weak = 0;
  for (const name of names) {
    const key = plainName(name);
    if (!key || seen.has(key) || EMPTY_NAME.test(name.trim()) || ASKING.test(name.trim())) weak++;
    seen.add(key);
  }
  return weak;
}

// Why these names need another try
export function nameProblem(topics: string[], names: string[], copies: string[]): string {
  const badTopics = weakNames(topics, topics.length > 1 ? copies : []);
  if (badTopics) return `${badTopics} of ${topics.length} section topics are vague or repeated`;
  const weak = weakNames(names, [...copies, ...topics]);
  return weak > names.length / 4
    ? `${weak} of ${names.length} level names are vague, repeated or worded as questions`
    : "";
}
