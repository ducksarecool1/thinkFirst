// Level names and practice kinds

export const PRACTICES = [
  "concept", "vocabulary", "formula", "problems", "graphing", "diagram", "reading", "events",
  "experiment", "writing", "research", "compare", "mistakes", "recall", "review", "test", "timed",
];

const EMPTY_NAME =
  /^(?:(?:level|session|day|lesson|part|week|study|practice|review|test|quiz|flashcards?|learn|introduction|intro|overview|basics|final|topic|more|mixed|the|and|of|to)[\s\d:.,&-]*)+$/i;

export function plainName(name: string): string {
  return name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

// Why these names can't be used
export function nameProblem(names: string[], count: number, topic: string, title: string): string {
  if (names.length < count) return `only ${names.length} of ${count} levels`;
  const copies = [plainName(topic), plainName(title)];
  const seen = new Set<string>();
  let weak = 0;
  for (const name of names.slice(0, count)) {
    const key = plainName(name);
    if (!key || EMPTY_NAME.test(name.trim()) || copies.includes(key) || seen.has(key)) weak++;
    seen.add(key);
  }
  return weak > count / 4 ? `${weak} of ${count} level names are vague or repeated` : "";
}
