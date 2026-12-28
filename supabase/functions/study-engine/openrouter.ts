// Warning, OpenRouter key stays server-side

const OPENROUTER = "https://openrouter.ai/api/v1";
// Free models with strict JSON, router last
const FREE_MODELS = [
  "particle-ai/particle-1:free",
  "nvidia/nemotron-3.5-super-vl:free",
  "openrouter/free",
];
// Reasoning counts toward this
const MAX_TOKENS = 16_000;

export type ChatRequest = {
  name: string;
  messages: unknown[];
  schema: object;
  useSchema: boolean;
  stream?: boolean;
  tries?: number;
  signal: AbortSignal;
};

// Setup problems, retrying won't help
export class KeyProblem extends Error {
  constructor(public status: number, detail: string) {
    super(`openrouter ${status}: ${detail}`);
  }

  get userMessage(): string {
    if (this.status === 429) {
      return "The study engine has used up its free AI requests for now. Try again later.";
    }
    if (this.status === 402) {
      return "The study engine's AI account is out of credit. Tell whoever runs the app.";
    }
    return "The study engine's AI key is missing or was refused. Tell whoever runs the app.";
  }
}

// Retries start with another model
export function modelOrder(tries: number, pinned = ""): string[] {
  if (pinned) return [pinned];
  const shift = (tries - 1) % (FREE_MODELS.length - 1);
  const named = FREE_MODELS.slice(0, -1);
  return [...named.slice(shift), ...named.slice(0, shift), FREE_MODELS[FREE_MODELS.length - 1]];
}

export function chatBody(request: ChatRequest, pinned = ""): Record<string, unknown> {
  return {
    models: modelOrder(request.tries ?? 1, pinned),
    messages: request.messages,
    stream: request.stream ?? false,
    max_tokens: MAX_TOKENS,
    // Some free models default to max
    reasoning: { effort: "low", exclude: true },
    provider: { sort: "throughput" },
    ...(request.useSchema
      ? {
        response_format: {
          type: "json_schema",
          json_schema: { name: request.name, strict: true, schema: request.schema },
        },
      }
      : {}),
  };
}

// Account limit, not one busy model
export function accountLimit(detail: string): boolean {
  return /free-models-per-(day|min)|key limit|limit exceeded/i.test(detail);
}

export async function chat(request: ChatRequest): Promise<Response> {
  const key = (Deno.env.get("OPENROUTER_API_KEY") ?? "").trim();
  if (!key) throw new KeyProblem(401, "OPENROUTER_API_KEY is not set");
  const response = await fetch(`${OPENROUTER}/chat/completions`, {
    method: "POST",
    signal: request.signal,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${key}`,
      "X-Title": "ThinkFirst",
    },
    body: JSON.stringify(chatBody(request, Deno.env.get("OPENROUTER_MODEL") ?? "")),
  });
  if ([401, 402, 403, 429].includes(response.status)) {
    const detail = await response.text();
    const setup = response.status === 401 || response.status === 402 || accountLimit(detail);
    if (setup) throw new KeyProblem(response.status === 403 ? 429 : response.status, detail);
    throw new Error(`${request.name} ${response.status}: ${detail}`);
  }
  return response;
}
