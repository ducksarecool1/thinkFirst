// Real questions, not study advice

type Row = Record<string, any>;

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
// Asks for something, not only a name
const ASKS = /\?|_{2,}|^(?:find|solve|simplify|factor|evaluate|calculate|predict|name|give|complete|identify|translate|convert|state|why|how|what|which|when|where|who)\b/i;

export function isAdvice(ask: unknown, answer: unknown): boolean {
  const question = String(ask ?? "").trim();
  const reply = String(answer ?? "").trim();
  return ADVICE_ASK.some((p) => p.test(question)) || ADVICE_ANSWER.some((p) => p.test(reply)) ||
    question.toLowerCase() === reply.toLowerCase();
}

export const realCard = (card: Row): boolean => !isAdvice(card?.front, card?.back);

export const realQuestion = (q: Row): boolean =>
  !isAdvice(q?.question, Array.isArray(q?.choices) ? q.choices[Number(q?.answer)] : "");

const rows = (raw: unknown): Row[] => Array.isArray(raw) ? raw : [];

// Why this deck needs another try
export function cardProblem(raw: unknown): string {
  const cards = rows(raw);
  if (cards.length < 5) return `only ${cards.length} flashcards`;
  const advice = cards.filter((c) => !realCard(c)).length;
  if (advice > cards.length / 5) {
    return `${advice} cards give study advice instead of asking about the topic`;
  }
  const asking = cards.filter((c) => ASKS.test(String(c?.front ?? "").trim())).length;
  return asking < cards.length / 3
    ? "most cards only name a term, so ask questions that make the student work something out"
    : "";
}

export function questionProblem(raw: unknown): string {
  const questions = rows(raw);
  if (questions.length < 3) return `only ${questions.length} questions`;
  const advice = questions.filter((q) => !realQuestion(q)).length;
  return advice > questions.length / 5
    ? `${advice} questions are about studying instead of the topic`
    : "";
}
