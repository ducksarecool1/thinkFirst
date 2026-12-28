// Real questions, not study advice

type Row = Record<string, any>;
export type Item = { question: string; answer: string; wrong: string[]; explanation: string };

const ADVICE_ASK = [
  /^(?:explain|describe|define|summari[sz]e|say|put)\b.*\bin your own words\b/i,
  /^(?:make up|come up with|write|create) (?:a|an|your own|some|\d+) (?:\w+ )?(?:questions?|flashcards?|examples?|summary|notes)\b/i,
  /^(?:review|study|practi[cs]e|go over|look over|look up|re-?read|read|memori[sz]e|think about|remember to|focus on) (?:the|your|this|these|how|by|what you|everything|all)\b(?!.*\?)/i,
  /\bbest way to (?:study|prepare|review|memori[sz]e)\b/i,
  /\bhow (?:should|can|would|will) (?:you|i|a student|students) (?:study|prepare|review|practi[cs]e)\b/i,
  /\bwhat (?:do|did) you (?:already )?(?:know|remember|learn) about\b/i,
];
const ADVICE_ANSWER = [
  /\b(?:check|see|use|refer to|look (?:in|at|through)|compare (?:it )?(?:with|to))\b[^.]{0,24}\byour (?:own )?(?:notes|textbook|book|teacher|class|answers?)\b/i,
  /\banswers? (?:will|may|can|might|should) (?:vary|differ|include)\b/i,
  /^(?:any|your own) (?:\w+ )?(?:answer|example|response)\b/i,
];

export function isAdvice(ask: unknown, answer: unknown): boolean {
  const question = String(ask ?? "").trim();
  const reply = String(answer ?? "").trim();
  return ADVICE_ASK.some((p) => p.test(question)) || ADVICE_ANSWER.some((p) => p.test(reply)) ||
    question.toLowerCase() === reply.toLowerCase();
}

export const realQuestion = (q: Row): boolean =>
  !isAdvice(q?.question, Array.isArray(q?.choices) ? q.choices[Number(q?.answer)] : "");

// Keeps signs, x + 2 is not x - 2
export const plainAsk = (text: string): string => text.toLowerCase().replace(/\s+/g, " ").trim();

// Clean item, or null
export function usableItem(raw: Row): Item | null {
  const question = String(raw?.question ?? "").trim();
  const answer = String(raw?.answer ?? "").trim();
  if (!question || !answer || isAdvice(question, answer)) return null;
  // A bare term asks nothing
  if (!/[?=_:]/.test(question) && question.split(/\s+/).length < 4) return null;
  const seen = new Set([plainAsk(answer)]);
  const wrong: string[] = [];
  for (const option of Array.isArray(raw.wrong) ? raw.wrong : []) {
    const text = String(option ?? "").trim();
    if (!text || seen.has(plainAsk(text))) continue;
    seen.add(plainAsk(text));
    wrong.push(text);
  }
  if (wrong.length < 2) return null;
  return { question, answer, wrong: wrong.slice(0, 3), explanation: String(raw.explanation ?? "").trim() };
}
