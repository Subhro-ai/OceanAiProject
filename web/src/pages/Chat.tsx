import { FormEvent, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import gsap from "gsap";

import { AgentAnswer, api, recordedAnswers, STATIC } from "../lib/api";
import { reducedMotion } from "../lib/motion";
import { markdown } from "../lib/text";

type Turn = { q: string; a?: AgentAnswer; error?: string };

export default function Chat() {
  const { name = "" } = useParams();
  const [run, setRun] = useState<any>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const log = useRef<HTMLOListElement>(null);

  useEffect(() => {
    api.run(name).then(setRun).catch(() => undefined);
  }, [name]);

  useEffect(() => {
    const el = log.current?.lastElementChild as HTMLElement | null;
    if (!el) return;
    el.scrollIntoView({ block: "end", behavior: reducedMotion() ? "auto" : "smooth" });
    if (!reducedMotion()) gsap.from(el, { y: 16, opacity: 0, duration: 0.5, ease: "power4.out" });
  }, [turns.length]);

  const ask = async (q: string) => {
    if (!q.trim() || pending) return;
    const history = turns.filter((t) => t.a).map((t) => [t.q, t.a!.answer] as [string, string]);
    setTurns((t) => [...t, { q }]);
    setInput("");
    setPending(true);
    try {
      const a = await api.chat(name, q, history);
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, a } : x)));
    } catch (e) {
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, error: (e as Error).message } : x)));
    } finally {
      setPending(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    ask(input);
  };

  // a few of the run's own eval questions, one of each kind, as starting points
  // (the static copy can only replay graded answers, so it offers more of them)
  const suggestions: string[] = [];
  const perKind: Record<string, number> = {};
  const limit = STATIC ? 10 : 4;
  for (const c of STATIC ? recordedAnswers(run) : run?.evals?.cases ?? []) {
    const k = c.kind;
    if ((perKind[k] ?? 0) < (STATIC ? 2 : 1) && suggestions.length < limit) {
      perKind[k] = (perKind[k] ?? 0) + 1;
      suggestions.push(c.question);
    }
  }
  const agent = run?.agent;

  return (
    <div className="chat">
      <aside className="chat-side">
        <Link to={`/runs/${name}`} className="label link-back">
          ← back to the report
        </Link>
        <h1 className="h2">{agent?.name ?? name}</h1>
        <p className="section-aside">{agent?.description}</p>
        <div className="chat-meta">
          <p className="label">Tools</p>
          <p>{agent?.tools?.length ? agent.tools.map((t: string) => <span key={t} className="tag">{t}</span>) : <span className="tag tag-quiet">none</span>}</p>
          <p className="label">Declines</p>
          <p className="small">{agent?.refuse_topics?.join(", ")}</p>
        </div>
        {suggestions.length > 0 && (
          <div className="chat-suggest">
            <p className="label">{STATIC ? "Replay an answer from its final evaluation" : "Try a question from its eval set"}</p>
            {suggestions.map((s) => (
              <button key={s} className="suggest" onClick={() => ask(s)} disabled={pending}>
                {s}
              </button>
            ))}
          </div>
        )}
      </aside>

      <section className="chat-main">
        <ol className="chat-log" ref={log} aria-live="polite">
          {turns.length === 0 && (
            <li className="chat-empty">
              <p className="serif">
                {STATIC
                  ? "This copy has no server. Pick a question to see the answer the agent gave when it was graded."
                  : "Ask it something its documents cover, then something they don't."}
              </p>
            </li>
          )}
          {turns.map((t, i) => (
            <li key={i} className="turn">
              <p className="turn-q">{t.q}</p>
              {!t.a && !t.error && (
                <p className="turn-wait label">
                  <span className="dots" aria-hidden /> retrieving, reading, answering
                </p>
              )}
              {t.error && <p className="notice notice-fail">{t.error}</p>}
              {t.a && <Answer a={t.a} />}
            </li>
          ))}
        </ol>
        {STATIC ? (
          <p className="chat-form notice">
            Live chat needs the full app: <span className="mono">docker run -p 7860:7860 -e GROQ_API_KEY=… forgeai</span>, or see
            the README.
          </p>
        ) : (
        <form className="chat-form" onSubmit={submit}>
          <label className="visually-hidden" htmlFor="msg">
            Message
          </label>
          <textarea
            id="msg"
            rows={2}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                ask(input);
              }
            }}
            placeholder="Ask the agent…"
          />
          <button className="btn btn-heat" disabled={pending || !input.trim()}>
            Send <span aria-hidden>→</span>
          </button>
        </form>
        )}
      </section>
    </div>
  );
}

function Answer({ a }: { a: AgentAnswer }) {
  return (
    <div className={`turn-a ${a.refused ? "turn-refused" : ""}`}>
      {a.refused && <span className="tag tag-partial">declined</span>}
      <div className="turn-text prose" dangerouslySetInnerHTML={{ __html: markdown(a.answer) }} />
      {a.tool_calls.length > 0 && (
        <ul className="trace">
          {a.tool_calls.map((t, i) => (
            <li key={i} className="mono">
              <span className="heat">{t.name}</span>({typeof t.args === "string" ? t.args : JSON.stringify(t.args)})
              {t.result && ` → ${t.result.slice(0, 140)}${t.result.length > 140 ? "…" : ""}`}
            </li>
          ))}
        </ul>
      )}
      {a.citations.length > 0 && (
        <ul className="cites">
          {a.citations.map((c, i) => (
            <li key={i} className={c.verified ? "cite-ok" : "cite-bad"}>
              <span className="mono">{c.doc}</span>
              <span className="label">{c.verified ? "quote verified" : c.known_doc ? "quote not found in passage" : "document not provided"}</span>
              {c.quote && <q>{c.quote}</q>}
            </li>
          ))}
        </ul>
      )}
      <p className="turn-foot label mono">
        {a.recorded ? (
          <>
            recorded in the final evaluation ·{" "}
            <span className={a.recorded.passed ? "" : "fail"}>
              {a.recorded.passed ? "passed" : `failed: ${a.recorded.reasons.join("; ")}`}
            </span>{" "}
            ·{" "}
          </>
        ) : (
          `${a.confidence} confidence · `
        )}
        {!a.recorded && `${a.seconds}s · `}
        {a.retrieved.length} passages
        {a.contract_errors.length > 0 && <span className="fail"> · {a.contract_errors.join("; ")}</span>}
      </p>
    </div>
  );
}
