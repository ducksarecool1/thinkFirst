// Warning, OpenRouter key stays server-side, needs OPENROUTER_API_KEY, OPENROUTER_MODEL optional

import { chat, KeyProblem, readStream } from "../study-engine/openrouter.ts";
import { isAdvice } from "../study-engine/quality.ts";
import { ENGINE } from "../study-engine/skills/engine.ts";
import { FLASHCARDS } from "../study-engine/skills/flashcards.ts";
import { GROUNDING } from "../study-engine/skills/grounding.ts";
import { NOTATION } from "../study-engine/skills/notation.ts";
import { PRACTICE_TEST } from "../study-engine/skills/practice_test.ts";
import { PROSE } from "../study-engine/skills/prose.ts";
import { VISUALS } from "../study-engine/skills/visuals.ts";

// Warning, 150 s wall limit
const DEADLINE_MS = 140_000;
const FIRST_WORD_MS = 35_000; // Busy models queue silently
const STALL_MS = 20_000;
const BACKUP_MS = 30_000; // Then ask a second model too
const SMALL_BACKUP_MS = 10_000;
const SMALL_TRY_MS = 25_000;
const SOURCE_LIMIT = 60_000; // Max note characters
const HEAVY = new Set(["flashcards", "learn", "test"]);
const QUESTION_TYPES = ["mc", "tf", "matching", "short", "written"];
const ROLE_LIMITS: Record<string, { items: number; questions: number }> = {
  student: { items: 50, questions: 40 },
  teacher: { items: 100, questions: 60 },
};

type Json = Record<string, any>;
type Emit = (event: Json) => void;

class Refusal extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

// Auth check

function env(name: string): string {
  return Deno.env.get(name) ?? "";
}

async function supabase(path: string, auth: string, init: RequestInit = {}): Promise<Response> {
  return await fetch(`${env("SUPABASE_URL")}${path}`, {
    ...init,
    headers: {
      apikey: env("SUPABASE_ANON_KEY"),
      Authorization: auth,
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
  });
}

async function caller(auth: string): Promise<{ id: string; role: string }> {
  const user = await supabase("/auth/v1/user", auth);
  if (!user.ok) throw new Refusal("Your login has expired. Log in again.", 401);
  const { id } = await user.json();
  const profile = await supabase(`/rest/v1/profiles?id=eq.${id}&select=role`, auth);
  const rows = profile.ok ? await profile.json() : [];
  const role = rows?.[0]?.role;
  if (role !== "student" && role !== "teacher") {
    throw new Refusal("This account has no profile yet.", 403);
  }
  return { id, role };
}

async function claim(kind: string, auth: string): Promise<number> {
  const response = await supabase("/rest/v1/rpc/claim_study_generation", auth, {
    method: "POST",
    body: JSON.stringify({ kind }),
  });
  if (response.ok) return Number(await response.json());
  const text = await response.text();
  if (text.includes("study_rate_limited")) {
    throw new Refusal(
      HEAVY.has(kind)
        ? "You've made a lot of study materials in the last hour. Try again a bit later."
        : "That's a lot of answers checked in a short time. Give it a minute.",
      429,
    );
  }
  if (response.status === 404 || text.includes("PGRST202")) {
    throw new Refusal("Study sets aren't set up yet. Run supabase/create_study_sets.sql.", 503);
  }
  throw new Error(`claim ${response.status}: ${text}`);
}

async function finish(usage: number, ok: boolean, model: string, auth: string): Promise<void> {
  await supabase("/rest/v1/rpc/finish_study_generation", auth, {
    method: "POST",
    body: JSON.stringify({ usage_id: usage, succeeded: ok, used_model: model }),
  }).catch(() => undefined);
}

// Read set under caller's RLS
async function setItems(setId: number, auth: string): Promise<{ title: string; items: Json[] }> {
  const sets = await supabase(`/rest/v1/study_sets?id=eq.${setId}&select=title`, auth);
  const found = sets.ok ? await sets.json() : [];
  if (!found.length) throw new Refusal("You can't make a test from that set.", 403);
  const items = await supabase(
    `/rest/v1/study_items?set_id=eq.${setId}&select=id,term,definition,topic,explanation` +
      "&order=position,id",
    auth,
  );
  return { title: found[0].title, items: items.ok ? await items.json() : [] };
}

// Parse request

function text(value: unknown, limit: number): string {
  return String(value ?? "").trim().slice(0, limit);
}

function clampCount(value: unknown, low: number, high: number, fallback: number): number {
  const n = Math.round(Number(value));
  return Number.isFinite(n) ? Math.max(low, Math.min(high, n)) : fallback;
}

function options(body: Json, role: string, kind: string): Json {
  const o = body.options && typeof body.options === "object" ? body.options : {};
  const limits = ROLE_LIMITS[role];
  const difficulty = ["intro", "standard", "challenging"].includes(o.difficulty)
    ? o.difficulty
    : "standard";
  const types = (Array.isArray(o.types) ? o.types : []).filter((t: unknown) =>
    QUESTION_TYPES.includes(String(t))
  );
  return {
    difficulty,
    count: kind === "test"
      ? clampCount(o.count, 3, limits.questions, 15)
      : clampCount(o.count, 3, limits.items, 20),
    focus: text(o.focus, 300),
    language: text(o.language, 40),
    types: types.length ? types : ["mc", "tf", "short"],
    weak_topics: (Array.isArray(o.weak_topics) ? o.weak_topics : [])
      .map((t: unknown) => text(t, 120)).filter(Boolean).slice(0, 12),
  };
}

const LEVELS: Record<string, string> = {
  intro: "an introduction: the core terms and the simplest uses of them",
  standard: "a normal class level: the full set of terms and their usual applications",
  challenging: "a challenging level: subtle distinctions, multi-step reasoning, edge cases",
};

// JSON schemas

function shape(properties: Json): Json {
  return { type: "object", additionalProperties: false, required: Object.keys(properties), properties };
}

const STRINGS = { type: "array", items: { type: "string" } };

const ITEM = shape({
  term: { type: "string" },
  explanation: { type: "string" }, // First, so it works the answer out
  definition: { type: "string" },
  answers: STRINGS,
  distractors: STRINGS,
  topic: { type: "string" },
  source_ref: { type: "string" },
});

const QUESTION = shape({
  type: { type: "string", enum: QUESTION_TYPES },
  prompt: { type: "string" },
  choices: STRINGS,
  explanation: { type: "string" },
  answer_index: { type: "integer" },
  answer_bool: { type: "boolean" },
  answer_text: { type: "string" },
  pairs: { type: "array", items: shape({ left: { type: "string" }, right: { type: "string" } }) },
  topic: { type: "string" },
  item_id: { type: "integer" },
});

const SCHEMAS: Record<string, Json> = {
  flashcards: shape({ items: { type: "array", items: ITEM } }),
  learn: shape({ items: { type: "array", items: ITEM } }),
  test: shape({ questions: { type: "array", items: QUESTION } }),
  grade: shape({ correct: { type: "boolean" }, explanation: { type: "string" } }),
  explain: shape({ explanation: { type: "string" } }),
};

// Build prompts

function systemPrompt(kind: string): string {
  const skills = [ENGINE, PROSE, NOTATION];
  if (HEAVY.has(kind)) skills.splice(1, 0, GROUNDING);
  if (HEAVY.has(kind)) skills.push(VISUALS);
  if (kind === "flashcards" || kind === "learn") skills.push(FLASHCARDS);
  if (kind === "test") skills.push(PRACTICE_TEST);
  return [
    "You write accurate, well organised study materials for school students.",
    ...skills,
    `Reply with one JSON object only, matching this JSON schema: ${JSON.stringify(SCHEMAS[kind])}`,
  ].join("\n\n");
}

function languageLine(o: Json): string {
  return o.language
    ? `Write everything in ${o.language}.`
    : "Write in the language the source is written in.";
}

function itemsPrompt(kind: string, source: Json, o: Json): string {
  const from = source.kind === "topic"
    ? `The student gave only a topic: "${source.text}". Use standard, accurate material at the level the topic names.`
    : `Make them from the student's ${source.kind === "file" ? `file "${source.name}"` : "notes"} below. ` +
      "Use the notes' own terms, notation and examples first; fill small gaps with standard material.";
  return [
    `Write exactly ${o.count} study items, pitched at ${LEVELS[o.difficulty]}.`,
    from,
    o.focus ? `Give extra weight to: ${o.focus}.` : "",
    languageLine(o),
    "",
    "Each item:",
    "- term: the term, question or prompt for the front of a flashcard.",
    "- definition: the exact answer for the back, short enough to type from memory.",
    "- answers: other wordings that are also fully right (synonyms, a symbol for a word). Can be empty.",
    kind === "learn"
      ? "- distractors: exactly 3 wrong answers that a student who half-knows this would pick. Same form and length as the definition."
      : "- distractors: up to 3 tempting wrong answers, or an empty list.",
    "- explanation: one or two sentences on why the answer is right, to show a student who got it wrong.",
    "- topic: the sub-topic it belongs to, 1 to 4 words, reused across items so they group.",
    '- source_ref: where in the notes it comes from ("Section 2", a heading), or "" for a topic.',
    "",
    "Markdown and $...$ maths work in every field. Keep the items in the order the material is taught.",
    source.kind === "topic" ? "" : `\nSOURCE\n${source.text}`,
  ].filter((line) => line !== "").join("\n");
}

function testPrompt(title: string, items: Json[], o: Json): string {
  const list = items.map((i) =>
    `- [${i.id}] ${i.term} :: ${i.definition}${i.topic ? ` (topic: ${i.topic})` : ""}`
  ).join("\n");
  return [
    `Write a practice test of exactly ${o.count} questions on the study set "${title}", ` +
      `pitched at ${LEVELS[o.difficulty]}.`,
    `Question types to use, spread across them: ${o.types.join(", ")}.`,
    o.weak_topics.length
      ? `This test is for the student's weak areas. Put at least two thirds of the questions on: ${o.weak_topics.join(", ")}.`
      : "Cover the whole set.",
    languageLine(o),
    "",
    "Fields for every question (fill the ones its type doesn't use with an empty value):",
    "- type mc: prompt, 4 choices, answer_index (0-3). tf: a statement as prompt, answer_bool.",
    "- matching: prompt like \"Match each term to its meaning\", 4 or 5 pairs (left term, right answer).",
    "- short: answer_text is a few exact words. written: answer_text is a model answer of 1-3 sentences.",
    "- explanation: why the answer is right. topic: the item's topic. item_id: the [number] of the item it tests, or 0.",
    "",
    "STUDY SET",
    list,
  ].join("\n");
}

function gradePrompt(body: Json): string {
  return [
    "A student typed an answer to a study question. Decide if it means the same as the expected",
    "answer. Accept small typos, synonyms, a different word order and equivalent maths. Reject",
    "answers that are vague, partly wrong, or name a different thing. Then write one or two",
    "sentences to the student: if wrong, why the expected answer is right and where theirs went",
    "wrong; if right, leave explanation empty.",
    "",
    `Question: ${text(body.prompt, 2000)}`,
    `Expected answer: ${text(body.expected, 2000)}`,
    (Array.isArray(body.accepted) && body.accepted.length)
      ? `Also accepted: ${body.accepted.map((a: unknown) => text(a, 300)).join(" | ")}`
      : "",
    `Student's answer: ${text(body.given, 2000)}`,
  ].filter(Boolean).join("\n");
}

function explainPrompt(body: Json): string {
  return [
    "A student answered a study question wrong. In one to three sentences, tell them why the",
    "right answer is right and what makes their answer wrong. Don't repeat the question.",
    "",
    `Question: ${text(body.prompt, 2000)}`,
    `Right answer: ${text(body.expected, 2000)}`,
    `Student's answer: ${text(body.given, 2000) || "(no answer)"}`,
  ].join("\n");
}

// Validate model reply

function strings(value: unknown, limit: number, count: number): string[] {
  return (Array.isArray(value) ? value : [])
    .map((v) => text(v, limit)).filter(Boolean).slice(0, count);
}

function checkItems(json: Json, o: Json): Json {
  const seen = new Set<string>();
  const items = [];
  for (const raw of Array.isArray(json.items) ? json.items : []) {
    if (!raw || typeof raw !== "object") continue;
    const term = text(raw.term, 2000);
    const definition = text(raw.definition, 4000);
    const key = term.toLowerCase();
    if (!term || !definition || seen.has(key) || isAdvice(term, definition)) continue;
    seen.add(key);
    items.push({
      term,
      definition,
      answers: strings(raw.answers, 300, 12),
      distractors: strings(raw.distractors, 400, 8).filter((d) => d !== definition),
      explanation: text(raw.explanation, 4000),
      topic: text(raw.topic, 120),
      source_ref: text(raw.source_ref, 300),
    });
  }
  // Retry short replies
  if (items.length < Math.min(3, o.count) || items.length < o.count * 0.5) {
    throw new Error(`only ${items.length} usable items of ${o.count}`);
  }
  return { items: items.slice(0, o.count) };
}

function checkQuestions(json: Json, o: Json, itemIds: Set<number>): Json {
  const questions = [];
  for (const raw of Array.isArray(json.questions) ? json.questions : []) {
    if (!raw || typeof raw !== "object" || !QUESTION_TYPES.includes(raw.type)) continue;
    const prompt = text(raw.prompt, 3000);
    if (!prompt || isAdvice(prompt, raw.answer_text)) continue;
    const q: Json = {
      type: raw.type,
      prompt,
      choices: [],
      answer_index: 0,
      answer_bool: false,
      answer_text: "",
      pairs: [],
      explanation: text(raw.explanation, 2000),
      topic: text(raw.topic, 120),
      item_id: itemIds.has(Number(raw.item_id)) ? Number(raw.item_id) : 0,
    };
    if (raw.type === "mc") {
      q.choices = strings(raw.choices, 500, 6);
      q.answer_index = Number(raw.answer_index);
      if (q.choices.length < 2 || !Number.isInteger(q.answer_index) ||
        q.answer_index < 0 || q.answer_index >= q.choices.length) continue;
    } else if (raw.type === "tf") {
      if (typeof raw.answer_bool !== "boolean") continue;
      q.answer_bool = raw.answer_bool;
    } else if (raw.type === "matching") {
      q.pairs = (Array.isArray(raw.pairs) ? raw.pairs : [])
        .map((p: Json) => ({ left: text(p?.left, 300), right: text(p?.right, 300) }))
        .filter((p: Json) => p.left && p.right).slice(0, 6);
      if (q.pairs.length < 3) continue;
    } else {
      q.answer_text = text(raw.answer_text, 2000);
      if (!q.answer_text) continue;
    }
    questions.push(q);
  }
  if (questions.length < Math.min(3, o.count) || questions.length < o.count * 0.5) {
    throw new Error(`only ${questions.length} usable questions of ${o.count}`);
  }
  return { questions: questions.slice(0, o.count) };
}

function checkSmall(kind: string, json: Json): Json {
  if (kind === "grade") {
    if (typeof json.correct !== "boolean") throw new Error("no verdict");
    return { correct: json.correct, explanation: text(json.explanation, 1500) };
  }
  const explanation = text(json.explanation, 1500);
  if (!explanation) throw new Error("empty explanation");
  return { explanation };
}

function readJson(content: string): Json {
  const start = content.indexOf("{");
  const end = content.lastIndexOf("}");
  if (start < 0 || end <= start) throw new Error(`no JSON in reply: ${content.slice(0, 200)}`);
  return JSON.parse(content.slice(start, end + 1));
}

// OpenRouter calls

function openrouter(
  kind: string,
  messages: Json[],
  useSchema: boolean,
  stream: boolean,
  tries: number,
  signal: AbortSignal,
): Promise<Response> {
  return chat({
    name: kind,
    messages,
    schema: SCHEMAS[kind],
    useSchema,
    stream,
    think: true, // Hidden thinking looks like a stall
    effort: stream && useSchema ? "none" : "low",
    tries,
    signal,
  });
}

// Abort when the reply goes quiet
function patience(limit: number, quiet: boolean, stop: AbortSignal) {
  const control = new AbortController();
  const end = Date.now() + limit;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const wait = (ms: number) => {
    clearTimeout(timer);
    const left = Math.max(0, quiet ? Math.min(ms, end - Date.now()) : end - Date.now());
    timer = setTimeout(() => control.abort(new Error(`quiet for ${left}ms`)), left);
  };
  wait(FIRST_WORD_MS);
  return {
    signal: AbortSignal.any([control.signal, stop]),
    heard: () => wait(STALL_MS),
    done: () => clearTimeout(timer),
  };
}

async function attempt(
  kind: string,
  messages: Json[],
  stream: boolean,
  tries: number,
  signal: AbortSignal,
  progress: (soFar: string) => void,
  heard: () => void,
): Promise<{ json: Json; model: string }> {
  let response = await openrouter(kind, messages, true, stream, tries, signal);
  // On 400, retry without schema
  if (response.status === 400 || response.status === 404) {
    console.error("study-generate schema refused", kind, response.status, await response.text());
    response = await openrouter(kind, messages, false, stream, tries, signal);
  }
  if (!response.ok) throw new Error(`${kind} ${response.status}: ${await response.text()}`);
  if (stream) {
    const { content, model: used, finish } = await readStream(response, (soFar) => {
      heard();
      progress(soFar);
    }, heard);
    if (finish === "length") throw new Error(`${kind} reply was cut off`);
    return { json: readJson(content), model: used };
  }
  const data = await response.json();
  if (data.error) throw new Error(`${kind} error: ${JSON.stringify(data.error)}`);
  const choice = data.choices?.[0] ?? {};
  if (choice.finish_reason === "length") throw new Error(`${kind} reply was cut off`);
  return { json: readJson(String(choice.message?.content ?? "")), model: data.model ?? "" };
}

type Outcome = { result: Json; model: string };

// First good reply wins
async function generate(
  kind: string,
  prompt: string,
  check: (json: Json) => Json,
  emit: Emit,
  progressCounter: RegExp | null,
  total: number,
): Promise<Outcome> {
  const started = Date.now();
  const stop = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const ask = (first: number, show: Emit) =>
    tryModels(kind, prompt, check, show, progressCounter, total, first, started, stop.signal);
  const main = ask(1, emit);
  const backup = new Promise<Outcome>((resolve, reject) => {
    timer = setTimeout(() => {
      timer = undefined;
      ask(2, () => undefined).then(resolve, reject);
    }, HEAVY.has(kind) ? BACKUP_MS : SMALL_BACKUP_MS);
    // Nothing to back up any more
    main.catch((error) => {
      if (timer === undefined) return;
      clearTimeout(timer);
      reject(error);
    });
  });
  try {
    const outcome = await Promise.any([main, backup]);
    emit({ stage: "checking" });
    return outcome;
  } catch (error) {
    throw error instanceof AggregateError ? error.errors[0] : error;
  } finally {
    clearTimeout(timer);
    stop.abort(new Error("another model answered first"));
  }
}

// Ask, validate, retry on another model
async function tryModels(
  kind: string,
  prompt: string,
  check: (json: Json) => Json,
  emit: Emit,
  progressCounter: RegExp | null,
  total: number,
  first: number,
  started: number,
  stop: AbortSignal,
): Promise<Outcome> {
  const messages: Json[] = [
    { role: "system", content: systemPrompt(kind) },
    { role: "user", content: prompt },
  ];
  const heavy = HEAVY.has(kind);
  let lastDone = -1;
  let writing = false;
  const progress = (soFar: string) => {
    if (!progressCounter) return;
    if (!writing) {
      writing = true;
      emit({ stage: "writing", done: 0, total });
    }
    const done = Math.min(total, (soFar.match(progressCounter) ?? []).length);
    if (done !== lastDone) {
      lastDone = done;
      emit({ stage: "writing", done, total });
    }
  };
  for (let tries = first; ; tries++) {
    const left = DEADLINE_MS - (Date.now() - started);
    const watch = patience(heavy ? left : Math.min(SMALL_TRY_MS, left), heavy, stop);
    const began = Date.now();
    try {
      const { json, model: used } = await attempt(
        kind, messages, heavy, tries, watch.signal, progress, watch.heard,
      );
      const result = check(json);
      console.log(`study-generate ${kind} ${used} ${Date.now() - began}ms try ${tries}`);
      return { result, model: used };
    } catch (error) {
      if (stop.aborted) throw error;
      console.error(`study-generate ${kind} try ${tries}`, error);
      if (error instanceof KeyProblem || tries >= first + 1 || DEADLINE_MS - (Date.now() - started) < 15_000) throw error;
      emit({ stage: "retrying" });
      writing = false;
      lastDone = -1;
      messages.push({
        role: "user",
        content: "Your last reply could not be used (it wasn't valid JSON for the schema, or " +
          "had too few usable entries). Reply again with the complete JSON object only.",
      });
    } finally {
      watch.done();
    }
  }
}

async function handle(body: Json, auth: string, emit: Emit): Promise<Json> {
  const kind = String(body.type ?? "");
  if (!SCHEMAS[kind]) throw new Refusal("Unknown request type.", 400);
  emit({ stage: "reading" });
  const who = await caller(auth);
  const usage = await claim(kind, auth);
  let ok = false;
  let used = "";
  try {
    let outcome;
    if (kind === "flashcards" || kind === "learn") {
      const raw = body.source && typeof body.source === "object" ? body.source : {};
      const source = {
        kind: ["notes", "file", "topic"].includes(raw.kind) ? raw.kind : "notes",
        name: text(raw.name, 200),
        text: text(raw.text, raw.kind === "topic" ? 500 : SOURCE_LIMIT),
      };
      if (!source.text) throw new Refusal("Add some notes, a file or a topic first.", 400);
      const o = options(body, who.role, kind);
      emit({ stage: "ideas" });
      outcome = await generate(kind, itemsPrompt(kind, source, o), (j) => checkItems(j, o), emit,
        /"term"\s*:/g, o.count);
    } else if (kind === "test") {
      const setId = Number(body.set_id);
      if (!Number.isInteger(setId)) throw new Refusal("Pick a study set first.", 400);
      const o = options(body, who.role, kind);
      const { title, items } = await setItems(setId, auth);
      if (items.length < 2) throw new Refusal("Add a few terms to the set first.", 400);
      emit({ stage: "ideas" });
      const ids = new Set(items.map((i) => Number(i.id)));
      outcome = await generate(kind, testPrompt(title, items, o),
        (j) => checkQuestions(j, o, ids), emit, /"prompt"\s*:/g, o.count);
    } else {
      if (!text(body.prompt, 10) || !text(body.expected, 10)) {
        throw new Refusal("Nothing to check.", 400);
      }
      outcome = await generate(kind, kind === "grade" ? gradePrompt(body) : explainPrompt(body),
        (j) => checkSmall(kind, j), emit, null, 0);
    }
    ok = true;
    used = outcome.model;
    return outcome.result;
  } finally {
    await finish(usage, ok, used, auth);
  }
}

// Warning, fixed messages, never the key
function userMessage(error: unknown): { error: string; status: number } {
  if (error instanceof Refusal) return { error: error.message, status: error.status };
  if (error instanceof KeyProblem) {
    return { error: error.userMessage, status: error.status === 429 ? 429 : 503 };
  }
  return {
    error: "The study engine couldn't make that right now. Try again in a minute.",
    status: 502,
  };
}

function reply(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return reply({ error: "Use POST." }, 405);
  const auth = req.headers.get("Authorization") ?? "";
  if (!auth.startsWith("Bearer ")) return reply({ error: "Log in again." }, 401);
  let body: Json;
  try {
    body = await req.json();
    if (!body || typeof body !== "object") throw new Error();
  } catch {
    return reply({ error: "Send the request as JSON." }, 400);
  }

  if (!body.stream) {
    try {
      return reply(await handle(body, auth, () => undefined));
    } catch (error) {
      if (!(error instanceof Refusal)) console.error("study-generate", error);
      const { error: message, status } = userMessage(error);
      return reply({ error: message }, status);
    }
  }

  // Stream progress, then result
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    async start(controller) {
      const emit: Emit = (event) => {
        try {
          controller.enqueue(encoder.encode(JSON.stringify(event) + "\n"));
        } catch {
          // Client gone, keep logging
        }
      };
      try {
        emit({ result: await handle(body, auth, emit) });
      } catch (error) {
        if (!(error instanceof Refusal)) console.error("study-generate", error);
        emit(userMessage(error));
      } finally {
        try {
          controller.close();
        } catch {
          // Already closed
        }
      }
    },
  });
  return new Response(stream, {
    headers: { "Content-Type": "application/x-ndjson", "Cache-Control": "no-store" },
  });
});
