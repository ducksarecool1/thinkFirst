// Warning, OpenRouter key stays server-side, needs OPENROUTER_API_KEY, OPENROUTER_MODEL optional

import { nameProblem, PRACTICES } from "./levels.ts";
import { type Emit, finished, Tally, thoughts } from "./live.ts";
import { chat, KeyProblem, readStream } from "./openrouter.ts";
import { cardProblem, questionProblem, realCard, realQuestion } from "./quality.ts";
import { BOOKS, fetchPassage, readsBooks, shelfText } from "./readings.ts";
import { skillsFor } from "./skills/index.ts";

// Warning, 150 s wall limit
const DEADLINE_MS = 135_000;
const FIRST_WORD_MS = 35_000; // Busy models queue silently
const STALL_MS = 20_000;
const MATERIALS_LIMIT = 60_000; // Max material characters
const MAX_SESSIONS = 40;

type Plan = {
  course_id: number | null;
  title: string;
  topic: string;
  kind: "test" | "project";
  due_date: string;
  minutes: number;
  pace: string;
  modes: string[];
  session_dates: string[];
  session_modes: string[];
};

function reply(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// Fixed user-facing error
function engineFailure(error: unknown, message: string): Response {
  return error instanceof KeyProblem
    ? failure(error.userMessage, error.status === 429 ? 429 : 503)
    : failure(message, 502);
}

function failure(message: string, status: number): Response {
  return reply({ error: message }, status);
}

async function rest(path: string, auth: string): Promise<unknown[]> {
  const response = await fetch(`${Deno.env.get("SUPABASE_URL")}/rest/v1/${path}`, {
    headers: { apikey: Deno.env.get("SUPABASE_ANON_KEY") ?? "", Authorization: auth },
  });
  if (!response.ok) return []; // Skip missing tables
  const rows = await response.json();
  return Array.isArray(rows) ? rows : [];
}

// Public key alone gets refused
async function signedIn(auth: string): Promise<boolean> {
  const response = await fetch(`${Deno.env.get("SUPABASE_URL")}/auth/v1/user`, {
    headers: { apikey: Deno.env.get("SUPABASE_ANON_KEY") ?? "", Authorization: auth },
  });
  return response.ok;
}

async function courseMaterials(plan: { course_id: number | null }, auth: string): Promise<string> {
  const only = plan.course_id ? `&id=eq.${plan.course_id}` : "";
  const byCourse = plan.course_id ? `&course_id=eq.${plan.course_id}` : "";
  const [courses, folders, assignments, posts] = await Promise.all([
    rest(`courses?select=id,title,description${only}`, auth),
    rest(`folders?select=id,course_id,parent_id,name${byCourse}`, auth),
    rest(`assignments?select=course_id,folder_id,title,instructions,due_at${byCourse}&order=due_at`, auth),
    rest(`posts?select=course_id,body,created_at${byCourse}&order=created_at.desc&limit=40`, auth),
  ]) as Record<string, any>[][];

  const parts: string[] = [];
  for (const course of courses) {
    parts.push(`# Course: ${course.title}`);
    if (course.description) parts.push(course.description);
    const folderNames = new Map(
      folders.filter((f) => f.course_id === course.id).map((f) => [f.id, f.name]),
    );
    if (folderNames.size) parts.push(`Folders: ${[...folderNames.values()].join(", ")}`);
    for (const a of assignments.filter((a) => a.course_id === course.id)) {
      const folder = folderNames.get(a.folder_id);
      parts.push(
        `## Assignment: ${a.title}${folder ? ` (folder: ${folder})` : ""}, due ${a.due_at}`,
      );
      if (a.instructions) parts.push(a.instructions);
    }
    const notes = posts.filter((p) => p.course_id === course.id);
    if (notes.length) {
      parts.push("## Teacher updates");
      for (const p of notes) parts.push(`- ${p.body}`);
    }
  }
  return parts.join("\n").slice(0, MATERIALS_LIMIT);
}

const LEVEL = {
  type: "object",
  additionalProperties: false,
  required: ["title", "focus", "practice"],
  properties: {
    title: { type: "string" },
    focus: { type: "string" },
    practice: { type: "string", enum: PRACTICES },
  },
};
const TASKS = {
  type: "object",
  additionalProperties: false,
  required: ["tasks"],
  properties: { tasks: { type: "array", items: { type: "string" } } },
};
const CARD = {
  type: "object",
  additionalProperties: false,
  required: ["front", "back", "distractors"],
  properties: {
    front: { type: "string" },
    back: { type: "string" },
    distractors: { type: "array", items: { type: "string" } },
  },
};
const QUESTION = {
  type: "object",
  additionalProperties: false,
  required: ["question", "choices", "answer", "explanation"],
  properties: {
    question: { type: "string" },
    choices: { type: "array", items: { type: "string" } },
    answer: { type: "integer" },
    explanation: { type: "string" },
  },
};

function shape(properties: Record<string, unknown>) {
  return {
    type: "object",
    additionalProperties: false,
    required: Object.keys(properties),
    properties,
  };
}

// Write plan in parallel parts
type Json = Record<string, any>;
type Part = {
  name: string;
  schema: object;
  brief: string;
  half?: number;
  think?: boolean;
  check?: (json: Json) => string; // Problem, or nothing
};
type Level = { title: string; focus: string; practice: string };

// Step, key counted, key shown
const LIVE: Record<string, [string, string, string]> = {
  levels: ["levels", "title", "title"],
  tasks: ["tasks", "tasks", ""],
  flashcards: ["cards", "back", "front"],
  practice_test: ["questions", "explanation", ""],
};
const CARDS_PER_HALF = 12;
const QUESTIONS_PER_HALF = 7;

// Split topic for shorter replies
const HALVES = [
  "Cover the first half of the topic, the basics and earlier material.",
  "Cover the second half of the topic, the later and harder material.",
];

function parts(plan: Plan): Part[] {
  const dates = plan.session_dates.slice(0, MAX_SESSIONS);
  const list: Part[] = [{
    name: "levels",
    think: true,
    schema: shape({ summary: { type: "string" }, sessions: { type: "array", items: LEVEL } }),
    brief: [
      `- summary: two or three sentences on what to focus on and why, written to the student.`,
      `- sessions: exactly ${dates.length} items, one per level above in that order. Each has a ` +
      `title that names its exact skill or idea, a one-sentence focus, and its kind of practice. ` +
      `Build from basics to harder material, and leave the last levels for review.`,
      modeBrief(plan, dates.length),
    ].join("\n"),
    check: (json) => nameProblem(
      (Array.isArray(json.sessions) ? json.sessions : []).map((s: any) => String(s?.title ?? "")),
      dates.length, plan.topic, plan.title,
    ),
  }];
  if (plan.modes.includes("flashcards") || plan.modes.includes("learn")) {
    for (const [index, half] of HALVES.entries()) {
      list.push({
        name: "flashcards",
        half: index,
        schema: shape({ flashcards: { type: "array", items: CARD } }),
        brief: `- flashcards: 10 to 15 cards. ${half} Front: a real question about the topic ` +
          "that takes recall or reasoning to answer. Back: the one right answer, short enough to " +
          "type from memory. Distractors: 3 believable wrong answers of the same kind as the back.",
        check: (json) => cardProblem(json.flashcards),
      });
    }
  }
  if (plan.modes.includes("test")) {
    for (const [index, half] of HALVES.entries()) {
      list.push({
        name: "practice_test",
        half: index,
        schema: shape({ practice_test: { type: "array", items: QUESTION } }),
        brief: `- practice_test: 6 to 8 multiple choice questions like the real test. ${half} ` +
          "Each has 4 choices, answer as the 0-based index of the right choice, and a " +
          "one-sentence explanation of the reasoning.",
        check: (json) => questionProblem(json.practice_test),
      });
    }
  }
  return list;
}

// Tasks for levels already named
function tasksPart(plan: Plan, levels: Level[]): Part {
  const modes = plan.session_modes;
  return {
    name: "tasks",
    schema: shape({ sessions: { type: "array", items: TASKS } }),
    brief: [
      `- sessions: exactly ${levels.length} items, one per level below in that order. Each has 2 to ` +
      `4 concrete tasks on that level's own subject that fit in ${plan.minutes} minutes.`,
      "",
      "LEVELS",
      ...levels.map((l, i) =>
        `${i + 1}. ${l.title}${modes[i] ? ` (${modes[i]})` : ""}, ${l.practice}: ${l.focus}`),
    ].join("\n"),
  };
}

// Fixed modes, spaced mix
function modeBrief(plan: Plan, count: number): string {
  const fixed = plan.session_modes.slice(0, count);
  if (fixed.length !== count) {
    return `  They study with ${plan.modes.join(", ")}: new material early, practice tests nearer ` +
      `the date.`;
  }
  return `  The way of studying is already set per level, in order: ${fixed.join(", ")}. Make each ` +
    `level fit it (learn: new material and Learn mode, flashcards: recall ` +
    `of earlier material, test: the practice test and fixing what was missed). Bring earlier ` +
    `subtopics back in later sessions so they are spaced out.`;
}

// Less time, harder levels
function rigor(plan: Plan): string {
  const days = Math.round((Date.parse(plan.due_date) - Date.parse(plan.session_dates[0])) / 86_400_000);
  if (!Number.isFinite(days)) return "";
  const level = days <= 3 ? "intense" : days <= 14 ? "demanding" : "gradual";
  return `Time from first level to due date: ${Math.max(0, days)} days. Rigor of each level: ${level}.`;
}

function instructions(plan: Plan, materials: string, part: Part): string {
  const dates = plan.session_dates.slice(0, MAX_SESSIONS);
  return [
    `A student is preparing for a ${plan.kind === "test" ? "test" : "project"} called "${plan.title}", ` +
      `due ${plan.due_date}. What it covers, in their words: ${plan.topic}`,
    `The plan has ${dates.length} levels of ${plan.minutes} minutes each, on these dates: ` +
      `${dates.join(", ")}. A repeated date means several levels that day. ` +
      `Pace they chose: ${plan.pace}.`,
    rigor(plan),
    "",
    "Write this part of their study materials:",
    part.brief,
    "",
    "COURSE MATERIALS",
    materials || "(none shared for this course yet)",
  ].join("\n");
}

// Schema in prompt too
function ask(
  prompt: string,
  part: Part,
  useSchema: boolean,
  tries: number,
  signal: AbortSignal,
  stream: boolean,
): Promise<Response> {
  return chat({
    name: part.name,
    messages: [
      {
        role: "system",
        content: `${skillsFor(part.name)}\n\n# Output\nOne JSON object matching this ` +
          `schema: ${JSON.stringify(part.schema)}`,
      },
      { role: "user", content: prompt },
    ],
    schema: part.schema,
    useSchema,
    stream,
    think: stream && part.think,
    tries,
    signal,
  });
}

function readJson(text: string): Record<string, unknown> {
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start < 0 || end <= start) throw new Error(`no JSON in reply: ${text.slice(0, 300)}`);
  return JSON.parse(text.slice(start, end + 1));
}

// Abort when the reply goes quiet
function patience(deadline: number) {
  const control = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const wait = (ms: number) => {
    clearTimeout(timer);
    const left = Math.max(0, Math.min(ms, deadline - Date.now()));
    timer = setTimeout(() => control.abort(new Error(`quiet for ${left}ms`)), left);
  };
  wait(FIRST_WORD_MS);
  return { signal: control.signal, heard: () => wait(STALL_MS), stop: () => clearTimeout(timer) };
}

async function attempt(prompt: string, part: Part, tries: number, deadline: number, live?: Live) {
  const watch = patience(deadline);
  try {
    let response = await ask(prompt, part, true, tries, watch.signal, true);
    // On 400, retry without schema
    if (response.status === 400 || response.status === 404) {
      console.error("study-engine schema refused", part.name, response.status, await response.text());
      response = await ask(prompt, part, false, tries, watch.signal, true);
    }
    if (!response.ok) {
      throw new Error(`${part.name} ${response.status}: ${await response.text()}`);
    }
    const think = live && part.think ? thoughts(live.emit) : () => undefined;
    const { content, model, finish } = await readStream(response, (soFar) => {
      watch.heard();
      live?.wrote(part, soFar);
    }, (piece) => {
      watch.heard();
      think(piece);
    });
    if (finish === "length") throw new Error(`${part.name} reply was cut off`);
    const json = readJson(content);
    const problem = part.check?.(json);
    if (problem) throw new WeakReply(problem, json);
    return { json, model: model || "?" };
  } finally {
    watch.stop();
  }
}

// Readable, but worth another try
class WeakReply extends Error {
  constructor(message: string, public json: Json) {
    super(message);
  }
}

// Retry on another model
async function write(prompt: string, part: Part, deadline: number, live?: Live): Promise<Json> {
  let weak: Json | null = null;
  for (let tries = 1; ; tries++) {
    const started = Date.now();
    try {
      const { json, model } = await attempt(prompt, part, tries, deadline, live);
      console.log(`study-engine ${part.name} ${model} ${Date.now() - started}ms try ${tries}`);
      return json;
    } catch (error) {
      console.error(`study-engine ${part.name} try ${tries} after ${Date.now() - started}ms`, error);
      if (error instanceof WeakReply) weak = error.json;
      const last = error instanceof KeyProblem || tries >= 3 || deadline - Date.now() < 15_000;
      if (last && weak) return weak; // The app fixes the odd weak name
      if (last) throw error;
      if (error instanceof WeakReply) {
        prompt += `\n\nYour last try was refused: ${error.message}. Fix that, and reply ` +
          "with the complete JSON object only.";
      }
    }
  }
}

// Turns reply text into progress
class Live {
  private tally: Tally;
  private shown = new Map<string, number>();

  constructor(public emit: Emit, totals: Record<string, number>) {
    this.tally = new Tally(emit, totals);
  }

  wrote(part: Part, soFar: string): void {
    const [step, counted, shown] = LIVE[part.name] ?? [];
    if (!step) return;
    const half = part.half ?? 0;
    this.tally.set(step, half, (soFar.match(new RegExp(`"${counted}"\\s*:`, "g")) ?? []).length);
    if (!shown) return;
    const key = `${step}${half}`;
    const names = finished(soFar, shown);
    for (const name of names.slice(this.shown.get(key) ?? 0)) {
      this.emit({ step, wrote: name.slice(0, 120) });
    }
    this.shown.set(key, Math.max(names.length, this.shown.get(key) ?? 0));
  }
}

// Reading passage with questions
async function reading(
  plan: Plan, materials: string, deadline: number,
): Promise<unknown[]> {
  if (!readsBooks(`${plan.title} ${plan.topic} ${materials.slice(0, 200)}`, materials)) return [];
  const about = `A student is preparing for "${plan.title}". What it covers, in their words: ` +
    plan.topic;
  const pick = await write([
    about,
    "",
    "Pick one work from the shelf for them to practise reading with. Give:",
    "- id: its number, or 0 if this course isn't about reading.",
    "- section: the exact name of the story, chapter or scene to read, or \"\" for any part.",
    "- keywords: 4 to 8 single words likely to appear in the part you mean (names, places, objects).",
    "- note: one sentence telling the student why this passage.",
    "",
    "SHELF",
    shelfText(),
    "",
    "COURSE MATERIALS",
    materials.slice(0, 15_000) || "(none shared for this course yet)",
  ].join("\n"), {
    name: "reading_pick",
    schema: shape({
      id: { type: "integer" },
      section: { type: "string" },
      keywords: { type: "array", items: { type: "string" } },
      note: { type: "string" },
    }),
    brief: "",
  }, deadline);
  const book = BOOKS.find((b) => b.id === Number(pick.id));
  if (!book) return [];
  const section = String(pick.section ?? "").slice(0, 120);
  const found = await fetchPassage(book, section, strings(pick.keywords, 10, 40));
  if (!found) return [];
  const made = {
    title: book.title, author: book.author, text: found.text, source: found.source,
    note: String(pick.note ?? "").slice(0, 300), questions: [] as unknown[],
  };
  if (deadline - Date.now() < 15_000) return [made];
  // Keep passage without questions
  try {
    const asked = await write([
      about,
      "",
      `Write 5 multiple choice questions on this passage from ${book.title} by ${book.author}.`,
      "Each has 4 choices, answer as the 0-based index of the right one, and a one-sentence explanation.",
      "",
      "PASSAGE",
      found.text,
    ].join("\n"), {
      name: "reading_questions",
      schema: shape({ questions: { type: "array", items: QUESTION } }),
      brief: "",
    }, deadline);
    if (Array.isArray(asked.questions)) made.questions = asked.questions;
  } catch (error) {
    console.error("study-engine reading questions skipped", error);
  }
  return [made];
}

async function generate(plan: Plan, materials: string, emit: Emit): Promise<unknown> {
  const deadline = Date.now() + DEADLINE_MS;
  const list = parts(plan);
  const halves = (name: string) => list.filter((part) => part.name === name).length;
  const live = new Live(emit, {
    levels: plan.session_dates.length,
    tasks: plan.session_dates.length,
    cards: halves("flashcards") * CARDS_PER_HALF,
    questions: halves("practice_test") * QUESTIONS_PER_HALF,
  });
  const passages = reading(plan, materials, deadline).catch((error) => {
    console.error("study-engine reading skipped", error);
    return [] as unknown[];
  });
  const left = new Map<string, number>();
  const writePart = async (part: Part): Promise<Json> => {
    const step = LIVE[part.name][0];
    left.set(step, (left.get(step) ?? 0) + 1);
    emit({ step, state: "started" });
    try {
      let json = await write(instructions(plan, materials, part), part, deadline, live);
      if (part.name === "levels") json = await withTasks(json);
      return json;
    } finally {
      left.set(step, left.get(step)! - 1);
      if (!left.get(step)) emit({ step, state: "finished" });
    }
  };
  // Names first, then their tasks
  const withTasks = async (json: Json): Promise<Json> => {
    const levels: Level[] = (Array.isArray(json.sessions) ? json.sessions : [])
      .slice(0, plan.session_dates.length)
      .map((s: any) => ({
        title: String(s?.title ?? ""), focus: String(s?.focus ?? ""),
        practice: String(s?.practice ?? ""),
      }));
    emit({ step: "levels", state: "finished" });
    let tasks: Json[] = [];
    if (deadline - Date.now() > 10_000) {
      try {
        const made = await writePart(tasksPart(plan, levels));
        if (Array.isArray(made.sessions)) tasks = made.sessions;
      } catch (error) {
        console.error("study-engine tasks skipped", error); // Names still help
      }
    }
    return { ...json, sessions: levels.map((l, i) => ({ ...l, tasks: tasks[i]?.tasks ?? [] })) };
  };
  const settled = await Promise.allSettled(list.map(writePart));

  // Keep finished parts
  const result: Record<string, unknown> = {
    summary: "", sessions: [], flashcards: [], practice_test: [],
  };
  settled.forEach((outcome, index) => {
    if (outcome.status === "rejected") {
      console.error(`study-engine skipped ${list[index].name}`, outcome.reason);
      return;
    }
    // Join halves
    for (const [name, value] of Object.entries(outcome.value)) {
      const had = result[name];
      result[name] = Array.isArray(had) && Array.isArray(value) ? [...had, ...value] : value;
    }
  });
  result.flashcards = (result.flashcards as Json[]).filter(realCard);
  result.practice_test = (result.practice_test as Json[]).filter(realQuestion);
  const written = (name: string) => Array.isArray(result[name]) && (result[name] as unknown[]).length > 0;
  if (!written("flashcards") && !written("practice_test")) {
    const failed = settled.find((o) => o.status === "rejected") as PromiseRejectedResult | undefined;
    throw failed?.reason ?? new Error("no cards or questions written");
  }
  result.readings = await passages;
  return result;
}

function readPlan(body: any): Plan | string {
  if (!body || typeof body !== "object") return "Send the plan as JSON.";
  const topic = String(body.topic ?? "").trim();
  if (!topic) return "Say what the test or project covers.";
  const dates = Array.isArray(body.session_dates) ? body.session_dates.map(String) : [];
  if (!dates.length) return "The plan has no study days.";
  const known = (m: unknown) => ["flashcards", "test", "learn"].includes(String(m));
  const modes = (Array.isArray(body.modes) ? body.modes : []).filter(known);
  const sessionModes = (Array.isArray(body.session_modes) ? body.session_modes : [])
    .map(String).filter(known);
  return {
    course_id: Number.isInteger(body.course_id) ? body.course_id : null,
    title: String(body.title ?? "").slice(0, 100),
    topic: topic.slice(0, 500),
    kind: body.kind === "project" ? "project" : "test",
    due_date: String(body.due_date ?? ""),
    minutes: Math.max(10, Math.min(240, Number(body.minutes) || 30)),
    pace: String(body.pace ?? "steady"),
    modes: modes.length ? modes : ["flashcards", "test", "learn"],
    session_dates: dates.slice(0, MAX_SESSIONS),
    session_modes: sessionModes.slice(0, MAX_SESSIONS),
  };
}

type Ask = {
  course_id: number | null;
  title: string;
  topic: string;
  kind: string;
  due_date: string;
  count: number;
  cards: { front: string; back: string }[];
  missed: string[];
  seen: string[];
};

const strings = (raw: unknown, limit: number, size: number): string[] =>
  (Array.isArray(raw) ? raw : []).map((t) => String(t).slice(0, size)).filter(Boolean)
    .slice(0, limit);

function readAsk(body: any): Ask | string {
  const topic = String(body.topic ?? "").trim();
  if (!topic) return "Say what the test or project covers.";
  const cards = (Array.isArray(body.cards) ? body.cards : [])
    .filter((c: any) => c && typeof c === "object")
    .map((c: any) => ({ front: String(c.front ?? "").slice(0, 300), back: String(c.back ?? "").slice(0, 300) }))
    .filter((c: { front: string; back: string }) => c.front && c.back)
    .slice(0, 40);
  return {
    course_id: Number.isInteger(body.course_id) ? body.course_id : null,
    title: String(body.title ?? "").slice(0, 100),
    topic: topic.slice(0, 500),
    kind: body.kind === "project" ? "project" : "test",
    due_date: String(body.due_date ?? ""),
    count: Math.max(3, Math.min(10, Number(body.count) || 8)),
    cards,
    missed: strings(body.missed, 12, 400),
    seen: strings(body.seen, 30, 400),
  };
}

function askPrompt(ask: Ask, materials: string, focus: string, count: number): string {
  const list = (items: string[]) => items.map((t) => `- ${t}`).join("\n");
  return [
    `A student is preparing for a ${ask.kind} called "${ask.title}", due ${ask.due_date}. ` +
      `What it covers, in their words: ${ask.topic}`,
    "",
    `Write exactly ${count} new multiple choice questions for their practice test. ${focus}`,
    "Every question must need reasoning, not recall: apply the idea to a new case, predict, " +
      "interpret a result, or find a mistake in worked steps.",
    "",
    ask.missed.length
      ? `QUESTIONS THEY GOT WRONG (test the same ideas from a new angle, don't repeat them)\n${list(ask.missed)}`
      : "",
    ask.seen.length ? `QUESTIONS THEY HAVE ALREADY SEEN (don't repeat)\n${list(ask.seen)}` : "",
    ask.cards.length
      ? `THEIR FLASHCARDS\n${ask.cards.map((c) => `- ${c.front}: ${c.back}`).join("\n")}`
      : "",
    "",
    "COURSE MATERIALS",
    materials || "(none shared for this course yet)",
  ].filter((line, i, all) => line || all[i - 1]).join("\n");
}

async function newQuestions(ask: Ask, materials: string): Promise<unknown> {
  const deadline = Date.now() + DEADLINE_MS;
  const first = Math.ceil(ask.count / 2);
  // Write two halves at once
  const focuses = [
    ask.missed.length
      ? "Focus on the ideas behind the questions they got wrong."
      : "Cover the first half of the topic, the basics and earlier material.",
    "Cover the rest of the topic, at a harder level, with multi-step questions.",
  ];
  const settled = await Promise.allSettled([first, ask.count - first].map((count, i) => {
    const part: Part = {
      name: "practice_test",
      schema: shape({ practice_test: { type: "array", items: QUESTION } }),
      brief: "",
    };
    return write(askPrompt(ask, materials, focuses[i], count), part, deadline);
  }));
  const questions: unknown[] = [];
  for (const outcome of settled) {
    if (outcome.status === "rejected") {
      console.error("study-engine questions half skipped", outcome.reason);
      continue;
    }
    const got = (outcome.value as Record<string, unknown>).practice_test;
    if (Array.isArray(got)) questions.push(...got.filter(realQuestion));
  }
  if (!questions.length) {
    const failed = settled.find((o) => o.status === "rejected") as PromiseRejectedResult | undefined;
    throw failed?.reason ?? new Error("no questions written");
  }
  return { practice_test: questions };
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return failure("Use POST.", 405);
  const auth = req.headers.get("Authorization") ?? "";
  if (!auth.startsWith("Bearer ")) return failure("Log in again to make study materials.", 401);
  try {
    if (!await signedIn(auth)) return failure("Log in again to make study materials.", 401);
  } catch (error) {
    console.error("study-engine sign-in check", error);
    return failure("The study engine couldn't check your login. Try again in a minute.", 502);
  }
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return failure("Send the plan as JSON.", 400);
  }
  if (body && typeof body === "object" && (body as any).action === "questions") {
    const ask = readAsk(body);
    if (typeof ask === "string") return failure(ask, 400);
    try {
      return reply(await newQuestions(ask, await courseMaterials(ask, auth)));
    } catch (error) {
      console.error("study-engine questions", error); // Details stay in logs
      return engineFailure(error, "The study engine couldn't write new questions right now. Try again in a minute.");
    }
  }
  const plan = readPlan(body);
  if (typeof plan === "string") return failure(plan, 400);
  const make = async (emit: Emit) => {
    emit({ step: "materials", state: "started" });
    const materials = await courseMaterials(plan, auth);
    const found = (pattern: RegExp) => (materials.match(pattern) ?? []).length;
    emit({
      step: "materials", state: "finished", courses: found(/^# Course: /gm),
      assignments: found(/^## Assignment: /gm),
    });
    return await generate(plan, materials, emit);
  };
  const problem = "The study engine couldn't make materials right now. Try again in a minute.";
  if (!(body as any).stream) {
    try {
      return reply(await make(() => undefined));
    } catch (error) {
      console.error("study-engine", error); // Details stay in logs
      return engineFailure(error, problem);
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
        emit({ result: await make(emit) });
      } catch (error) {
        console.error("study-engine", error);
        const failed = engineFailure(error, problem);
        emit({ ...await failed.json(), status: failed.status });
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
