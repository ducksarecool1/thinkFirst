// The study engine behind the Study screen. The app sends a plan (topic, dates, which ways to
// study); this reads the caller's course materials with the caller's own token, so row-level
// security limits it to courses they teach or are enrolled in, and asks a model through
// OpenRouter to turn them into roadmap sessions, flashcards and a practice test. The app never
// talks to OpenRouter itself and never sees the key.
//
// Secrets (Edge Functions > Secrets in the dashboard, or `supabase secrets set`):
//   OPENROUTER_API_KEY  required
//   OPENROUTER_MODEL    optional, pins a model id. Defaults to openrouter/free, which routes
//                       each request to whichever free model is up
// SUPABASE_URL and SUPABASE_ANON_KEY are provided by the platform.
//
// What the model is told about how to work (be an engine, stay grounded, write plainly, the
// notation the app draws, and how to write each part) lives in skills/, one file per skill.
//
// Deploy: supabase functions deploy study-engine   (JWT verification stays on)

import { skillsFor } from "./skills/index.ts";

const OPENROUTER = "https://openrouter.ai/api/v1";
const DEFAULT_MODEL = "openrouter/free";
// Supabase stops the function at 150 s of wall time and the app only sees "546". A free model
// can stall far longer than that, so each try gets a time limit and the whole job a deadline
const DEADLINE_MS = 135_000;
const TRY_MS = 70_000;
const MATERIALS_LIMIT = 60_000; // characters of course material sent along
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
};

function reply(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// what the user sees if something goes wrong. Never names the model or the provider
function failure(message: string, status: number): Response {
  return reply({ error: message }, status);
}

async function rest(path: string, auth: string): Promise<unknown[]> {
  const response = await fetch(`${Deno.env.get("SUPABASE_URL")}/rest/v1/${path}`, {
    headers: { apikey: Deno.env.get("SUPABASE_ANON_KEY") ?? "", Authorization: auth },
  });
  if (!response.ok) return []; // a missing table (posts) shouldn't sink the whole plan
  const rows = await response.json();
  return Array.isArray(rows) ? rows : [];
}

async function courseMaterials(plan: Plan, auth: string): Promise<string> {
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
  required: ["front", "back"],
  properties: { front: { type: "string" }, back: { type: "string" } },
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

// One long reply (every session, all the cards and the whole test) took the free models
// 40+ seconds, nearly all of it spent writing. So the plan is written in up to three parts
// at once and put back together here: the wait is roughly the slowest part, not the sum
type Part = { name: string; schema: object; brief: string };

function parts(plan: Plan): Part[] {
  const dates = plan.session_dates.slice(0, MAX_SESSIONS);
  const list: Part[] = [{
    name: "roadmap",
    schema: shape({ summary: { type: "string" }, sessions: { type: "array", items: SESSION } }),
    brief: [
      `- summary: two or three sentences on what to focus on and why, written to the student.`,
      `- sessions: exactly ${dates.length} items, one per day above in that order. Each has a short ` +
      `title, a one-sentence focus, a mode from [${plan.modes.join(", ")}] that suits that point in ` +
      `the plan (learning new material early, practice tests nearer the date), and 2 to 4 concrete ` +
      `tasks that fit in ${plan.minutes} minutes. Build from basics to harder material, and leave ` +
      `the last sessions for review.`,
    ].join("\n"),
  }];
  if (plan.modes.includes("flashcards") || plan.modes.includes("learn")) {
    list.push({
      name: "flashcards",
      schema: shape({ flashcards: { type: "array", items: CARD } }),
      brief: "- flashcards: 20 to 30 cards covering the whole topic. Front: a term, question or " +
        "prompt. Back: a short, exact answer (a few words to one sentence) that could be typed " +
        "from memory.",
    });
  }
  if (plan.modes.includes("test")) {
    list.push({
      name: "practice_test",
      schema: shape({ practice_test: { type: "array", items: QUESTION } }),
      brief: "- practice_test: 12 to 15 multiple choice questions like the real test, covering the " +
        "whole topic, each with 4 choices, answer as the 0-based index of the right choice, and " +
        "a one-sentence explanation.",
    });
  }
  return list;
}

function instructions(plan: Plan, materials: string, part: Part): string {
  const dates = plan.session_dates.slice(0, MAX_SESSIONS);
  return [
    `A student is preparing for a ${plan.kind === "test" ? "test" : "project"} called "${plan.title}", ` +
      `due ${plan.due_date}. What it covers, in their words: ${plan.topic}`,
    `They will study ${plan.minutes} minutes per session, on these ${dates.length} days: ` +
      `${dates.join(", ")}. Pace they chose: ${plan.pace}.`,
    "",
    "Write this part of their study materials:",
    part.brief,
    "",
    "COURSE MATERIALS",
    materials || "(none shared for this course yet)",
  ].join("\n");
}

// free models come and go, and not all of them honour a JSON schema, so the schema is also
// spelled out in the prompt and the reply is read leniently. The app checks every item again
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

// the first {...} in the reply, so a stray code fence or a sentence around it doesn't matter
function readJson(text: string): Record<string, unknown> {
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start < 0 || end <= start) throw new Error(`no JSON in reply: ${text.slice(0, 300)}`);
  return JSON.parse(text.slice(start, end + 1));
}

async function attempt(key: string, prompt: string, part: Part, signal: AbortSignal) {
  let response = await ask(key, prompt, part, true, signal);
  // 400 here usually means the routed model doesn't take response_format: ask again without it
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

// a second try usually lands on a different free model, so a stalled or broken one costs
// one time limit instead of the whole request
async function write(key: string, plan: Plan, materials: string, part: Part, deadline: number) {
  const prompt = instructions(plan, materials, part);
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

async function generate(plan: Plan, materials: string): Promise<unknown> {
  const key = Deno.env.get("OPENROUTER_API_KEY");
  if (!key) throw new Error("OPENROUTER_API_KEY is not set");
  const deadline = Date.now() + DEADLINE_MS;
  const written = await Promise.all(
    parts(plan).map((part) => write(key, plan, materials, part, deadline)),
  );
  return Object.assign({ summary: "", sessions: [], flashcards: [], practice_test: [] }, ...written);
}

function readPlan(body: any): Plan | string {
  if (!body || typeof body !== "object") return "Send the plan as JSON.";
  const topic = String(body.topic ?? "").trim();
  if (!topic) return "Say what the test or project covers.";
  const dates = Array.isArray(body.session_dates) ? body.session_dates.map(String) : [];
  if (!dates.length) return "The plan has no study days.";
  const modes = (Array.isArray(body.modes) ? body.modes : [])
    .filter((m: unknown) => ["flashcards", "test", "learn"].includes(String(m)));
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
  };
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return failure("Use POST.", 405);
  const auth = req.headers.get("Authorization") ?? "";
  if (!auth.startsWith("Bearer ")) return failure("Log in again to make study materials.", 401);
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return failure("Send the plan as JSON.", 400);
  }
  const plan = readPlan(body);
  if (typeof plan === "string") return failure(plan, 400);
  try {
    const materials = await courseMaterials(plan, auth);
    return reply(await generate(plan, materials));
  } catch (error) {
    console.error("study-engine", error); // the details stay in the function logs
    return failure("The study engine couldn't make materials right now. Try again in a minute.", 502);
  }
});
