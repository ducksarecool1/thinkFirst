// Warning, OpenRouter key stays server-side, needs OPENROUTER_API_KEY, OPENROUTER_MODEL optional

import { BOOKS, fetchPassage, readsBooks, shelfText } from "./readings.ts";
import { skillsFor } from "./skills/index.ts";

const OPENROUTER = "https://openrouter.ai/api/v1";
const DEFAULT_MODEL = "openrouter/free";
// Warning, 150 s wall limit
const DEADLINE_MS = 135_000;
const TRY_MS = 70_000;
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

const SESSION = {
  type: "object",
  additionalProperties: false,
  required: ["title", "focus", "mode", "tasks"],
  properties: {
    title: { type: "string" },
    focus: { type: "string" },
    mode: { type: "string", enum: ["flashcards", "test", "learn"] },
    tasks: { type: "array", items: { type: "string" } },
  },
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
type Part = { name: string; schema: object; brief: string };

// Split topic for shorter replies
const HALVES = [
  "Cover the first half of the topic, the basics and earlier material.",
  "Cover the second half of the topic, the later and harder material.",
];

function parts(plan: Plan): Part[] {
  const dates = plan.session_dates.slice(0, MAX_SESSIONS);
  const list: Part[] = [{
    name: "roadmap",
    schema: shape({ summary: { type: "string" }, sessions: { type: "array", items: SESSION } }),
    brief: [
      `- summary: two or three sentences on what to focus on and why, written to the student.`,
      `- sessions: exactly ${dates.length} items, one per level above in that order. Each has a short ` +
      `title, a one-sentence focus, a mode, and 2 to 4 concrete tasks that fit in ${plan.minutes} ` +
      `minutes. Build from basics to harder material, and leave the last sessions for review.`,
      modeBrief(plan, dates.length),
    ].join("\n"),
  }];
  if (plan.modes.includes("flashcards") || plan.modes.includes("learn")) {
    for (const half of HALVES) {
      list.push({
        name: "flashcards",
        schema: shape({ flashcards: { type: "array", items: CARD } }),
        brief: `- flashcards: 10 to 15 cards. ${half} Front: a term, question or prompt. ` +
          "Back: a short, exact answer (a few words to one sentence) that could be typed " +
          "from memory. Distractors: 3 believable wrong answers of the same kind as the back.",
      });
    }
  }
  if (plan.modes.includes("test")) {
    for (const half of HALVES) {
      list.push({
        name: "practice_test",
        schema: shape({ practice_test: { type: "array", items: QUESTION } }),
        brief: `- practice_test: 6 to 8 multiple choice questions like the real test. ${half} ` +
          "Each has 4 choices, answer as the 0-based index of the right choice, and a " +
          "one-sentence explanation.",
      });
    }
  }
  return list;
}

// Fixed modes, spaced mix
function modeBrief(plan: Plan, count: number): string {
  const fixed = plan.session_modes.slice(0, count);
  if (fixed.length !== count) {
    return `  Pick each mode from [${plan.modes.join(", ")}] to suit that point in the plan ` +
      `(learning new material early, practice tests nearer the date).`;
  }
  return `  The modes are already set, in order: ${fixed.join(", ")}. Use exactly these, and make ` +
    `each session's tasks fit its mode (learn: new material and Learn mode, flashcards: recall ` +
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
async function ask(
  key: string,
  prompt: string,
  part: Part,
  useSchema: boolean,
  signal: AbortSignal,
): Promise<Response> {
  return await fetch(`${OPENROUTER}/chat/completions`, {
    method: "POST",
    signal,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${key}`,
      "X-Title": "ThinkFirst",
    },
    body: JSON.stringify({
      model: Deno.env.get("OPENROUTER_MODEL") || DEFAULT_MODEL,
      messages: [
        {
          role: "system",
          content: `${skillsFor(part.name)}\n\n# Output\nOne JSON object matching this ` +
            `schema: ${JSON.stringify(part.schema)}`,
        },
        { role: "user", content: prompt },
      ],
      ...(useSchema
        ? {
          response_format: {
            type: "json_schema",
            json_schema: { name: part.name, strict: true, schema: part.schema },
          },
        }
        : {}),
    }),
  });
}

function readJson(text: string): Record<string, unknown> {
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start < 0 || end <= start) throw new Error(`no JSON in reply: ${text.slice(0, 300)}`);
  return JSON.parse(text.slice(start, end + 1));
}

async function attempt(key: string, prompt: string, part: Part, signal: AbortSignal) {
  let response = await ask(key, prompt, part, true, signal);
  // On 400, retry without schema
  if (response.status === 400 || response.status === 404) {
    console.error("study-engine schema refused", part.name, response.status, await response.text());
    response = await ask(key, prompt, part, false, signal);
  }
  if (!response.ok) {
    throw new Error(`${part.name} ${response.status}: ${await response.text()}`);
  }
  const data = await response.json();
  if (data.error) throw new Error(`${part.name} error: ${JSON.stringify(data.error)}`);
  const choice = data.choices?.[0] ?? {};
  const message = choice.message ?? {};
  if (message.refusal) throw new Error(`${part.name} refused: ${message.refusal}`);
  if (choice.finish_reason === "length") throw new Error(`${part.name} reply was cut off`);
  const json = readJson(String(message.content ?? ""));
  return { json, model: data.model ?? "?" };
}

// Retry on another model
async function write(key: string, prompt: string, part: Part, deadline: number) {
  for (let tries = 1; ; tries++) {
    const left = deadline - Date.now();
    const started = Date.now();
    try {
      const { json, model } = await attempt(
        key, prompt, part, AbortSignal.timeout(Math.min(TRY_MS, left)),
      );
      console.log(`study-engine ${part.name} ${model} ${Date.now() - started}ms try ${tries}`);
      return json;
    } catch (error) {
      console.error(`study-engine ${part.name} try ${tries} after ${Date.now() - started}ms`, error);
      if (tries >= 2 || deadline - Date.now() < 15_000) throw error;
    }
  }
}

// Reading passage with questions
async function reading(
  key: string, plan: Plan, materials: string, deadline: number,
): Promise<unknown[]> {
  if (!readsBooks(`${plan.title} ${plan.topic} ${materials.slice(0, 200)}`, materials)) return [];
  const about = `A student is preparing for "${plan.title}". What it covers, in their words: ` +
    plan.topic;
  const pick = await write(key, [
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
    const asked = await write(key, [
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

async function generate(plan: Plan, materials: string): Promise<unknown> {
  const key = Deno.env.get("OPENROUTER_API_KEY");
  if (!key) throw new Error("OPENROUTER_API_KEY is not set");
  const deadline = Date.now() + DEADLINE_MS;
  const list = parts(plan);
  const passages = reading(key, plan, materials, deadline).catch((error) => {
    console.error("study-engine reading skipped", error);
    return [] as unknown[];
  });
  const settled = await Promise.allSettled(
    list.map((part) => write(key, instructions(plan, materials, part), part, deadline)),
  );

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
  const key = Deno.env.get("OPENROUTER_API_KEY");
  if (!key) throw new Error("OPENROUTER_API_KEY is not set");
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
    return write(key, askPrompt(ask, materials, focuses[i], count), part, deadline);
  }));
  const questions: unknown[] = [];
  for (const outcome of settled) {
    if (outcome.status === "rejected") {
      console.error("study-engine questions half skipped", outcome.reason);
      continue;
    }
    const got = (outcome.value as Record<string, unknown>).practice_test;
    if (Array.isArray(got)) questions.push(...got);
  }
  if (!questions.length) throw new Error("no questions written");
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
      return failure("The study engine couldn't write new questions right now. Try again in a minute.", 502);
    }
  }
  const plan = readPlan(body);
  if (typeof plan === "string") return failure(plan, 400);
  try {
    const materials = await courseMaterials(plan, auth);
    return reply(await generate(plan, materials));
  } catch (error) {
    console.error("study-engine", error); // Details stay in logs
    return failure("The study engine couldn't make materials right now. Try again in a minute.", 502);
  }
});
