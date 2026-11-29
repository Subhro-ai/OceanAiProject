export type Bucket = { n: number; passed: number; rate: number; ci: [number, number] };

export type RunSummary = {
  name: string;
  agent: string;
  description: string;
  tools: string[];
  baseline: Bucket | null;
  final: Bucket | null;
  iterations: number | null;
  regression: boolean;
};

export type Citation = { doc: string; quote: string; known_doc: boolean; verified: boolean };
export type ToolCall = { name: string; args: Record<string, unknown>; result: string };
export type AgentAnswer = {
  question: string;
  answer: string;
  citations: Citation[];
  refused: boolean;
  confidence: string;
  retrieved: string[];
  tool_calls: ToolCall[];
  contract_errors: string[];
  seconds: number;
};

export type BuildEvent = { seq: number; kind: string; data: any; t: number };

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      msg = body.detail ?? msg;
    } catch {
      /* not json */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  runs: () => fetch("/api/runs").then((r) => json<RunSummary[]>(r)),
  run: (name: string) => fetch(`/api/runs/${encodeURIComponent(name)}`).then((r) => json<any>(r)),
  health: () => fetch("/api/health").then((r) => json<{ ok: boolean; busy: boolean }>(r)),
  chat: (name: string, message: string, history: [string, string][]) =>
    fetch(`/api/runs/${encodeURIComponent(name)}/chat`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ message, history }),
    }).then((r) => json<AgentAnswer>(r)),
  startBuild: (form: FormData) =>
    fetch("/api/build", { method: "POST", body: form }).then((r) => json<{ job: string; run: string }>(r)),
  answer: (job: string, answer: string) =>
    fetch(`/api/build/${job}/answer`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ answer }),
    }).then((r) => json(r)),
  approve: (job: string, requirements: unknown | null) =>
    fetch(`/api/build/${job}/approve`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ requirements, by: "requester (web)" }),
    }).then((r) => json(r)),
  events: (job: string, onEvent: (e: BuildEvent) => void): (() => void) => {
    const src = new EventSource(`/api/build/${job}/events`);
    const kinds = ["stage", "case", "changes", "iteration", "question", "answer", "checkpoint", "finished", "error"];
    kinds.forEach((k) => src.addEventListener(k, (m) => onEvent(JSON.parse((m as MessageEvent).data))));
    src.onerror = () => src.readyState === EventSource.CLOSED && src.close();
    return () => src.close();
  },
};

export const pct = (x: number | null | undefined, digits = 0) =>
  x === null || x === undefined ? "–" : `${(x * 100).toFixed(digits)}%`;
