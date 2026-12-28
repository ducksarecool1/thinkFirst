// Warning, OpenRouter key stays server-side, needs OPENROUTER_API_KEY, OPENROUTER_MODEL optional

import { nameProblem, PRACTICES, sectionSizes } from "./levels.ts";
import { type Emit, finished, partial, Tally, thoughts } from "./live.ts";
import { chat, KeyProblem, readStream } from "./openrouter.ts";
import { type Item, plainAsk, realQuestion, usableItem } from "./quality.ts";
import { BOOKS, fetchPassage, readsBooks, shelfText } from "./readings.ts";
import { skillsFor } from "./skills/index.ts";

// Warning, 150 s wall limit
const DEADLINE_MS = 135_000;
const OUTLINE_MS = 75_000; // Leaves time for questions
const FIRST_WORD_MS = 35_000; // Busy models queue silently
const STALL_MS = 20_000;
const BACKUP_MS = 40_000; // Then ask a second model too
const OUTLINE_BACKUP_MS = 15_000;
const MATERIALS_LIMIT = 60_000; // Max material characters
const MAX_SESSIONS = 40;
const LEAST_QUESTIONS = 5; // Per level
const TOP_UP_FROM = 3; // The app borrows the rest
const ASKED_QUESTIONS = 7; // Spares for dropped ones
const MOST_QUESTIONS = 8;
const ROUNDS = 3;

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
  sections: number[]; // Levels in each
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

const STRINGS = { type: "array", items: { type: "string" } };
const LEVEL = shape({
  name: { type: "string" },
  focus: { type: "string" },
  practice: { type: "string", enum: PRACTICES },
});
const SECTION = shape({ topic: { type: "string" }, levels: { type: "array", items: LEVEL } });
const ITEM = shape({
  question: { type: "string" },
  explanation: { type: "string" }, // First, so it works the answer out
  answer: { type: "string" },
  wrong: STRINGS,
});
const LEVEL_ITEMS = shape({ tasks: STRINGS, questions: { type: "array", items: ITEM } });
const QUESTION = {
  type: "object",
  additionalProperties: false,
  required: ["question", "choices", "answer", "explanation"],
  properties: {
    question: { type: "string" },
    choices: { type: "array", items: { type: "string" } },
    explanation: { type: "string" },
    answer: { type: "integer" },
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

type Json = Record<string, any>;
type Part = {
  name: string;
  schema: object;
  brief: string;
  section?: number;
  backup?: number;
  check?: (json: Json) => Problem | null;
};
type Problem = { text: string; usable: boolean };
type Level = { name: string; focus: string; practice: string; mode: string };
type Section = { topic: string; levels: Level[] };
type Outline = { name: string; summary: string; sections: Section[] };
type LevelWork = { tasks: string[]; items: Item[] };

// Names first, questions after
function outlinePart(plan: Plan): Part {
  const from = (at: number) => plan.sections.slice(0, at).reduce((a, b) => a + b, 0);
  return {
    name: "outline",
    backup: OUTLINE_BACKUP_MS,
    schema: shape({
      notes: { type: "string" },
      plan_name: { type: "string" },
      summary: { type: "string" },
      sections: { type: "array", items: SECTION },
    }),
    brief: [
      "- notes, then plan_name and summary, written to the student.",
      `- sections: exactly ${plan.sections.length}, each on a different topic, with exactly this ` +
      "many levels, studied this way in order:",
      ...plan.sections.map((size, i) =>
        `  ${i + 1}. ${size} levels: ${levelModes(plan).slice(from(i), from(i) + size).join(", ")}`),
      "- Each level has a name for the skill it practises, a one-sentence focus, and its kind of " +
      "practice.",
    ].join("\n"),
    check: (json) => outlineProblem(json, plan),
  };
}

function outlineProblem(json: Json, plan: Plan): Problem | null {
  const sections: Json[] = Array.isArray(json.sections) ? json.sections : [];
  if (sections.length < plan.sections.length) {
    return { text: `only ${sections.length} of ${plan.sections.length} sections`, usable: false };
  }
  for (const [i, size] of plan.sections.entries()) {
    const found = Array.isArray(sections[i]?.levels) ? sections[i].levels.length : 0;
    if (found < size) {
      return { text: `section ${i + 1} has ${found} of ${size} levels`, usable: false };
    }
  }
  const outline = readOutline(json, plan);
  const text = nameProblem(
    outline.sections.map((s) => s.topic),
    outline.sections.flatMap((s) => s.levels.map((l) => l.name)),
    [plan.topic, plan.title, outline.name],
  );
  return text ? { text, usable: true } : null;
}

const levelModes = (plan: Plan): string[] =>
  plan.session_dates.map((_, i) => plan.session_modes[i] ?? plan.modes[i % plan.modes.length]);

function readOutline(json: Json, plan: Plan): Outline {
  const modes = levelModes(plan);
  const tidy = (raw: unknown, size: number) => String(raw ?? "").replace(/\s+/g, " ").trim().slice(0, size);
  let at = 0;
  return {
    name: tidy(json.plan_name, 80),
    summary: String(json.summary ?? "").trim(),
    sections: plan.sections.map((size, i) => ({
      topic: tidy(json.sections[i].topic, 60) || `Section ${i + 1}`,
      levels: json.sections[i].levels.slice(0, size).map((l: Json) => ({
        name: tidy(l?.name, 80), focus: tidy(l?.focus, 300), practice: String(l?.practice ?? ""),
        mode: modes[at++],
      })),
    })),
  };
}

// Only the levels still short
function sectionPart(plan: Plan, outline: Outline, at: number, work: LevelWork[], short: number[]): Part {
  const section = outline.sections[at];
  const others = outline.sections.filter((_, i) => i !== at).map((s) => s.topic);
  const written = work.flatMap((w) => w.items.map((item) => `- ${item.question}`));
  return {
    name: "section",
    section: at,
    schema: shape({ levels: { type: "array", items: LEVEL_ITEMS } }),
    brief: [
      `The section "${section.topic}", one of ${outline.sections.length} in "${outline.name}".`,
      others.length ? `Other sections cover ${others.join("; ")}. Leave those topics to them.` : "",
      `- levels: exactly ${short.length}, one per level below in that order. Each has 2 or 3 tasks ` +
      `that fit in ${plan.minutes} minutes and exactly ${ASKED_QUESTIONS} questions on that level's skill.`,
      "",
      "LEVELS",
      ...short.map((index, i) => {
        const l = section.levels[index];
        return `${i + 1}. ${l.name} (${l.mode}, ${l.practice}): ${l.focus}`;
      }),
      written.length ? `\nQUESTIONS ALREADY WRITTEN (don't repeat)\n${written.join("\n")}` : "",
    ].filter((line, i, all) => line || all[i - 1]).join("\n"),
  };
}

// Ask again until each level has enough
async function writeSection(
  plan: Plan, materials: string, outline: Outline, at: number, deadline: number, live: Live,
): Promise<LevelWork[]> {
  const work: LevelWork[] = outline.sections[at].levels.map(() => ({ tasks: [], items: [] }));
  const seen = new Set<string>();
  for (let round = 1; round <= ROUNDS; round++) {
    const short = work.flatMap((w, i) => w.items.length < LEAST_QUESTIONS ? [i] : []);
    if (!short.length || (round > 1 && deadline - Date.now() < 15_000)) break;
    const part = sectionPart(plan, outline, at, work, short);
    let made: Json;
    try {
      made = await write(instructions(plan, materials, part), part, deadline, live);
    } catch (error) {
      if (round === 1) throw error;
      console.error("study-engine section left short", error);
      break;
    }
    const rows: Json[] = Array.isArray(made.levels) ? made.levels : [];
    short.forEach((index, i) => {
      const level = work[index];
      if (!level.tasks.length) level.tasks = strings(rows[i]?.tasks, 4, 200);
      for (const raw of Array.isArray(rows[i]?.questions) ? rows[i].questions : []) {
        const item = usableItem(raw);
        if (!item || seen.has(plainAsk(item.question)) || level.items.length >= MOST_QUESTIONS) continue;
        seen.add(plainAsk(item.question));
        level.items.push(item);
      }
    });
  }
  const least = Math.min(...work.map((w) => w.items.length));
  if (least < TOP_UP_FROM) throw new Error(`a level in section ${at + 1} has ${least} questions`);
  live.emit({ step: "questions", section: outline.sections[at].topic });
  return work;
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
    `A student is preparing for a ${plan.kind === "test" ? "test" : "project"}` +
      `${plan.title ? ` called "${plan.title}"` : ""}, due ${plan.due_date}. What it covers, in their words: ${plan.topic}`,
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
    think: true, // Hidden thinking looks like a stall
    effort: useSchema ? "none" : "low", // Some models refuse none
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

async function attempt(
  prompt: string, part: Part, tries: number, deadline: number, stop: AbortSignal, live?: Live,
) {
  const watch = patience(deadline);
  const signal = AbortSignal.any([watch.signal, stop]);
  try {
    let response = await ask(prompt, part, true, tries, signal, true);
    // On 400, retry without schema
    if (response.status === 400 || response.status === 404) {
      console.error("study-engine schema refused", part.name, response.status, await response.text());
      response = await ask(prompt, part, false, tries, signal, true);
    }
    if (!response.ok) {
      throw new Error(`${part.name} ${response.status}: ${await response.text()}`);
    }
    const { content, model, finish } = await readStream(response, (soFar) => {
      watch.heard();
      live?.wrote(part, soFar);
    }, watch.heard);
    if (finish === "length") throw new Error(`${part.name} reply was cut off`);
    const json = readJson(content);
    const problem = part.check?.(json);
    if (problem) throw new WeakReply(problem.text, problem.usable ? json : null);
    return { json, model: model || "?" };
  } finally {
    watch.stop();
  }
}

// Readable, but worth another try
class WeakReply extends Error {
  constructor(message: string, public json: Json | null) {
    super(message);
  }
}

// First good reply wins
async function write(prompt: string, part: Part, deadline: number, live?: Live): Promise<Json> {
  const stop = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const main = tryModels(prompt, part, deadline, 1, stop.signal, live);
  const backup = new Promise<Json>((resolve, reject) => {
    timer = setTimeout(() => {
      timer = undefined;
      tryModels(prompt, part, deadline, 2, stop.signal).then(resolve, reject);
    }, part.backup ?? BACKUP_MS);
    // Nothing to back up any more
    main.catch((error) => {
      if (timer === undefined) return;
      clearTimeout(timer);
      reject(error);
    });
  });
  try {
    const json = await Promise.any([main, backup]);
    live?.wrote(part, JSON.stringify(json));
    return json;
  } catch (error) {
    throw error instanceof AggregateError ? error.errors[0] : error;
  } finally {
    clearTimeout(timer);
    stop.abort(new Error("another model answered first"));
  }
}

// Retry on another model
async function tryModels(
  prompt: string, part: Part, deadline: number, first: number, stop: AbortSignal, live?: Live,
): Promise<Json> {
  let weak: Json | null = null;
  for (let tries = first; ; tries++) {
    const started = Date.now();
    try {
      const { json, model } = await attempt(prompt, part, tries, deadline, stop, live);
      console.log(`study-engine ${part.name} ${model} ${Date.now() - started}ms try ${tries}`);
      return json;
    } catch (error) {
      if (stop.aborted) throw error;
      console.error(`study-engine ${part.name} try ${tries} after ${Date.now() - started}ms`, error);
      if (error instanceof WeakReply) weak = error.json ?? weak;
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
  private think: (piece: string) => void;
  private noted = 0;

  constructor(public emit: Emit, totals: Record<string, number>) {
    this.tally = new Tally(emit, totals);
    this.think = thoughts(emit);
  }

  wrote(part: Part, soFar: string): void {
    if (part.name === "section") {
      const count = (soFar.match(/"explanation"\s*:/g) ?? []).length;
      this.tally.set("questions", part.section ?? 0, count);
    } else if (part.name === "outline") {
      this.note(soFar);
      this.show("named", finished(soFar, "plan_name"));
      this.show("section", finished(soFar, "topic"));
      const names = finished(soFar, "name");
      this.tally.set("levels", 0, names.length);
      this.show("wrote", names);
    }
  }

  // Planning notes as they arrive
  private note(soFar: string): void {
    if (!this.noted && !soFar.includes('"notes"')) return;
    const text = partial(soFar, "notes") + (soFar.includes('"plan_name"') ? "\n" : "");
    if (text.length > this.noted) this.think(text.slice(this.noted));
    this.noted = Math.max(this.noted, text.length);
  }

  // Only what's new since last time
  private show(as: string, found: string[]): void {
    const had = this.shown.get(as) ?? 0;
    for (const text of found.slice(had)) this.emit({ step: "levels", [as]: text.slice(0, 120) });
    this.shown.set(as, Math.max(found.length, had));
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
  const started = Date.now();
  const deadline = started + DEADLINE_MS;
  const live = new Live(emit, {
    levels: plan.session_dates.length,
    questions: plan.session_dates.length * ASKED_QUESTIONS,
  });
  const passages = reading(plan, materials, deadline).catch((error) => {
    console.error("study-engine reading skipped", error);
    return [] as unknown[];
  });

  emit({ step: "levels", state: "started" });
  const part = outlinePart(plan);
  const outline = readOutline(
    await write(instructions(plan, materials, part), part, started + OUTLINE_MS, live), plan);
  emit({ step: "levels", state: "finished" });

  emit({ step: "questions", state: "started" });
  const settled = await Promise.allSettled(outline.sections.map((_, at) =>
    writeSection(plan, materials, outline, at, deadline, live)));
  emit({ step: "questions", state: "finished" });

  const sessions: Json[] = [], flashcards: Json[] = [], practice_test: Json[] = [];
  const missing: string[] = [];
  settled.forEach((outcome, at) => {
    const { topic, levels } = outline.sections[at];
    if (outcome.status === "rejected") {
      console.error(`study-engine skipped section ${at + 1}`, outcome.reason);
      missing.push(topic);
      return;
    }
    levels.forEach(({ name, focus, practice, mode }, i) => {
      const level = sessions.length;
      const { tasks, items } = outcome.value[i];
      sessions.push({ title: name, focus, practice, mode, tasks, section: topic });
      for (const { question, answer, wrong, explanation } of items) {
        if (mode === "test") {
          const choices = shuffled([answer, ...wrong]);
          practice_test.push({ question, choices, answer: choices.indexOf(answer), explanation, level });
        } else {
          flashcards.push({ front: question, back: answer, distractors: wrong, level });
        }
      }
    });
  });
  if (missing.length * 2 > settled.length || !sessions.length) {
    throw (settled.find((o) => o.status === "rejected") as PromiseRejectedResult).reason;
  }
  const left = missing.length
    ? ` This plan is missing ${missing.join(" and ")}, which couldn't be written this time.`
    : "";
  return {
    title: outline.name, summary: outline.summary + left, sessions, flashcards, practice_test,
    readings: await passages,
  };
}

function shuffled<T>(items: T[]): T[] {
  const out = [...items];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

function readPlan(body: any): Plan | string {
  if (!body || typeof body !== "object") return "Send the plan as JSON.";
  const topic = String(body.topic ?? "").trim();
  if (!topic) return "Say what the test or project covers.";
  const dates = Array.isArray(body.session_dates) ? body.session_dates.map(String) : [];
  if (!dates.length) return "The plan has no study days.";
  const count = Math.min(dates.length, MAX_SESSIONS);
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
    sections: sectionSizes(count, body.sections),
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
