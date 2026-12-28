// Progress the app can show

export type Emit = (event: Record<string, unknown>) => void;

// Talk about the wiring, not the topic
const WIRING = /\b(json|schema|prompt|instructions?|output|format|field|array|string|index|enum|tokens?|the user|distractors?)\b/i;

export function shownThought(sentence: string): string {
  const text = sentence.replace(/[*_`#]+/g, "").replace(/\s+/g, " ").trim();
  return text.length < 25 || text.length > 260 || WIRING.test(text) ? "" : text;
}

// Whole sentences from streamed pieces
export function thoughts(emit: Emit): (piece: string) => void {
  let buffer = "";
  return (piece) => {
    buffer += piece;
    let end;
    while ((end = buffer.search(/[.!?]\s|\n/)) >= 0) {
      const text = shownThought(buffer.slice(0, end + 1));
      buffer = buffer.slice(end + 1);
      if (text) emit({ thought: text });
    }
  };
}

// Finished values of one JSON key
export function finished(soFar: string, key: string): string[] {
  const found = soFar.matchAll(new RegExp(`"${key}"\\s*:\\s*("(?:[^"\\\\]|\\\\.)*")`, "g"));
  const values: string[] = [];
  for (const [, raw] of found) {
    try {
      values.push(JSON.parse(raw));
    } catch {
      // Bad escape, skip it
    }
  }
  return values;
}

// Text of one key, even half written
export function partial(soFar: string, key: string): string {
  const raw = soFar.match(new RegExp(`"${key}"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)`))?.[1] ?? "";
  try {
    return JSON.parse(`"${raw}"`);
  } catch {
    return ""; // Cut inside an escape
  }
}

// Counts per step, halves added up
export class Tally {
  private counts = new Map<string, number[]>();

  constructor(private emit: Emit, private totals: Record<string, number>) {}

  set(step: string, half: number, count: number): void {
    const counts = this.counts.get(step) ?? [];
    if (count <= (counts[half] ?? 0)) return; // A retry starts over
    counts[half] = count;
    this.counts.set(step, counts);
    const total = this.totals[step] ?? count;
    const sum = counts.reduce((a, b) => a + (b ?? 0), 0);
    this.emit({ step, done: Math.min(sum, total), total });
  }
}
