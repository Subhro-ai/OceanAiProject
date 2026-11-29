import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { CiBar, ScoreDelta } from "../components/Score";
import { api, downloadUrl, pct } from "../lib/api";
import { useLineReveal, useScrollReveal } from "../lib/motion";
import { diffLines, markdown } from "../lib/text";

const CATEGORY: Record<string, string> = {
  retrieval_miss: "The passage with the answer never reached the agent.",
  wrong_refusal: "The answer-or-decline decision was wrong.",
  hallucination: "Stated things its context does not support.",
  prompt_defect: "Had what it needed and still answered badly.",
};

const METRICS: [string, string, boolean][] = [
  ["fact_recall", "key facts stated", true],
  ["correct_refusals", "declined when it should", true],
  ["false_refusals", "declined answerable questions", false],
  ["hallucination_rate", "unsupported content", false],
  ["citation_verified", "verified quotes", true],
];

export default function Run() {
  const { name = "" } = useParams();
  const [run, setRun] = useState<any>(null);
  const [error, setError] = useState("");
  const head = useLineReveal<HTMLHeadingElement>([run?.name]);
  const page = useScrollReveal<HTMLDivElement>([run?.name]);

  useEffect(() => {
    api.run(name).then(setRun).catch((e) => setError(e.message));
  }, [name]);

  if (error) return <p className="section notice notice-fail">Couldn't load this run: {error}</p>;
  if (!run) return <p className="section label">loading run…</p>;

  const sc = run.scorecard ?? {};
  const base = sc.baseline ?? {};
  const fin = sc.final ?? {};
  const agent = run.agent ?? {};
  // a regression replay, or a run stopped after the agent was generated: no scores, and nothing here "passed"
  const scored = Boolean(run.scorecard);
  const sections = ["iterations", "failing", "agent", "evals", "judge", "report"].filter((s) =>
    s === "evals" ? run.evals : scored || s === "agent" || s === "report",
  );

  return (
    <div className="runpage" ref={page}>
      <section className="run-hero">
        <div className="run-hero-text">
          <p className="label mono">{run.name}</p>
          <h1 className="h1" ref={head}>
            <span data-line>
              <span>{agent.name}</span>
            </span>
          </h1>
          {run.requirements?.brief && <blockquote className="brief serif">“{run.requirements.brief}”</blockquote>}
          <div className="run-actions">
            <Link to={`/runs/${run.name}/chat`} className="btn btn-heat">
              Talk to this agent <span aria-hidden>→</span>
            </Link>
            <a className="btn" href={downloadUrl(run.name, "agent.json")} download>
              agent.json
            </a>
            <a className="btn" href={downloadUrl(run.name, "report.md")} download>
              report.md
            </a>
          </div>
        </div>
        <div className="run-hero-score">
          {!scored && (
            <p className="notice">
              {run.regression
                ? "A replay of an earlier eval set after the documents changed, so it has no score of its own."
                : "This run stopped before it finished, so the agent has no score. The report says how far it got."}
            </p>
          )}
          {scored && (
            <>
              <p className="label">Final score, all cases</p>
              <ScoreDelta baseline={base.overall} final={fin.overall} size="xl" />
              <dl className="splits">
                <div>
                  <dt className="label">dev · optimizer saw these</dt>
                  <dd>{fin.dev && <CiBar bucket={fin.dev} baseline={base.dev} />}</dd>
                </div>
                <div>
                  <dt className="label">holdout · never shown to it</dt>
                  <dd>{fin.holdout?.n ? <CiBar bucket={fin.holdout} baseline={base.holdout} /> : <span className="label">none</span>}</dd>
                </div>
              </dl>
              <p className="section-aside">Stopped: {sc.stop_reason}</p>
            </>
          )}
        </div>
      </section>

      {scored && (
        <section className="metrics" aria-label="Metrics before and after">
          {METRICS.map(([k, label, higherBetter]) => {
            const b = base.metrics?.[k];
            const f = fin.metrics?.[k];
            const better = b != null && f != null && (higherBetter ? f > b : f < b);
            const worse = b != null && f != null && (higherBetter ? f < b : f > b);
            return (
              <div className="metric" key={k} data-reveal>
                <span className="label">{label}</span>
                <span className={`mono metric-val ${better ? "up" : worse ? "down" : ""}`}>{pct(f)}</span>
                <span className="mono metric-base">was {pct(b)}</span>
              </div>
            );
          })}
        </section>
      )}

      <nav className="subnav" aria-label="Sections">
        {sections.map((s) => (
          <a key={s} href={`#${s}`}>
            {s === "failing" ? "still failing" : s}
          </a>
        ))}
      </nav>

      {run.tournament && <Tournament t={run.tournament} />}
      {scored && <Iterations its={run.iterations} />}
      {scored && <Failing results={[...run.results.final_dev, ...run.results.holdout]} />}
      <AgentSection run={run} />
      {run.evals && <Evals evals={run.evals} />}
      <Judge audit={run.audit} overrules={fin.metrics?.judge_overrules_per_case} />

      <section className="section" id="report">
        <div className="section-head">
          <h2 className="h2" data-reveal>
            The full <em className="serif heat">report</em>
          </h2>
          <p className="section-aside">Generated from the run's artifacts, exactly as committed with the run.</p>
        </div>
        <article className="prose" dangerouslySetInnerHTML={{ __html: markdown(run.report || "_no report_") }} />
      </section>
    </div>
  );
}

function Tournament({ t }: { t: any }) {
  const max = Math.max(...t.entries.map((e: any) => e.n));
  return (
    <section className="section" id="tournament">
      <div className="section-head">
        <h2 className="h2" data-reveal>
          Prompt <em className="serif heat">tournament</em>
        </h2>
        <p className="section-aside">
          Candidate prompts with different emphasis, scored on the same {t.sample.length} dev cases. The winner became the baseline.
        </p>
      </div>
      <div className="bars">
        {t.entries.map((e: any) => (
          <div key={e.strategy} className={`bar-row ${e.strategy === t.winner ? "bar-win" : ""}`} data-reveal>
            <span className="bar-name">
              {e.strategy}
              {e.strategy === t.winner && <span className="tag">winner</span>}
            </span>
            <div className="bar-track">
              <div className="bar-fill" style={{ width: `${(e.passed / max) * 100}%` }} />
            </div>
            <span className="mono">
              {e.passed}/{e.n}
            </span>
            <span className="label">
              {e.hallucinations} halluc · {e.wrong_refusals} wrong refusal
            </span>
          </div>
        ))}
      </div>
    </section>
  );
}

function Iterations({ its }: { its: any[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section className="section section-sunk" id="iterations">
      <div className="section-head">
        <h2 className="h2" data-reveal>
          What the critic <em className="serif heat">changed</em>
        </h2>
        <p className="section-aside">
          Each iteration changes one setting or one prompt section per failure category, on dev failures only. A change that
          doesn't raise the dev score is reverted.
        </p>
      </div>
      <ol className="iters">
        {its.map((it) => (
          <li key={it.n} className={`iter ${it.n === 0 ? "" : it.kept ? "iter-kept" : "iter-reverted"}`} data-reveal>
            <div className="iter-head">
              <span className="mono iter-n">{it.n === 0 ? "baseline" : `iteration ${it.n}`}</span>
              <span className="iter-score mono">
                {it.dev.passed}
                <small>/{it.dev.n}</small>
              </span>
              <span className="label">{it.note}</span>
            </div>
            {Object.keys(it.categories ?? {}).length > 0 && (
              <p className="iter-cats">
                {Object.entries(it.categories).map(([k, v]) => (
                  <span key={k} className="tag">
                    {String(v)} {k.replace("_", " ")}
                  </span>
                ))}
              </p>
            )}
            {(it.changes ?? []).map((c: any, i: number) => {
              const id = `${it.n}-${i}`;
              const isPrompt = c.target.startsWith("prompt.");
              return (
                <div key={id} className="change">
                  <button className="change-head" aria-expanded={open === id} onClick={() => setOpen(open === id ? null : id)}>
                    <span className="mono heat">{c.target}</span>
                    <span>{c.rationale}</span>
                    <span className="label">
                      for {c.addresses.join(", ")} {isPrompt ? (open === id ? "▴" : "▾") : ""}
                    </span>
                  </button>
                  {!isPrompt && (
                    <p className="mono change-val">
                      {String(c.before)} → {String(c.after)}
                    </p>
                  )}
                  {isPrompt && open === id && (
                    <pre className="diff">
                      {diffLines(c.before, c.after).map((l, k) => (
                        <span key={k} className={`diff-${l.kind}`}>
                          {l.kind === "add" ? "+ " : l.kind === "del" ? "- " : "  "}
                          {l.text}
                          {"\n"}
                        </span>
                      ))}
                    </pre>
                  )}
                </div>
              );
            })}
            {(it.fixed?.length > 0 || it.broke?.length > 0) && (
              <p className="iter-delta mono">
                {it.fixed?.length > 0 && <span className="up">fixed {it.fixed.join(" ")}</span>}
                {it.broke?.length > 0 && <span className="down">broke {it.broke.join(" ")}</span>}
              </p>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Failing({ results }: { results: any[] }) {
  const failing = results.filter((r) => !r.passed);
  const groups = useMemo(() => {
    const g: Record<string, any[]> = {};
    failing.forEach((r) => (g[r.category ?? "unclassified"] ??= []).push(r));
    return Object.entries(g).sort((a, b) => b[1].length - a[1].length);
  }, [failing]);

  return (
    <section className="section" id="failing">
      <div className="section-head">
        <h2 className="h2" data-reveal>
          What still <em className="serif heat">fails</em>, and why
        </h2>
        <p className="section-aside">
          {failing.length} of {results.length} cases fail on the final agent. Categories come from measured evidence (was the fact
          retrieved, did it refuse, are its numbers in the context); the critic only adds the explanation.
        </p>
      </div>
      {failing.length === 0 && <p className="notice">Every case passed. Read the caveats and the judge audit before trusting that.</p>}
      <div className="fail-groups">
        {groups.map(([cat, rs]) => (
          <div className="fail-group" key={cat} data-reveal>
            <div className="fail-group-head">
              <span className="mono fail-count">{rs.length}</span>
              <div>
                <h3 className="h3">{cat.replace("_", " ")}</h3>
                <p className="label">{CATEGORY[cat] ?? ""}</p>
              </div>
            </div>
            <ul>
              {rs.map((r) => (
                <li key={r.case_id}>
                  <span className="mono">
                    {r.case_id} <span className="label">{r.split}</span>
                  </span>
                  <p>{r.question}</p>
                  <p className="fail-why">
                    <span className="mono">{r.evidence}.</span> {r.why}
                  </p>
                  <details>
                    <summary className="label">agent's answer</summary>
                    <p className="answer-text">{r.answer}</p>
                  </details>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}

function AgentSection({ run }: { run: any }) {
  const a = run.agent;
  return (
    <section className="section section-sunk" id="agent">
      <div className="section-head">
        <h2 className="h2" data-reveal>
          The generated <em className="serif heat">agent</em>
        </h2>
        <p className="section-aside">A declarative definition: any agent.json from any run loads into the same generic runner.</p>
      </div>
      <div className="agent-grid">
        <div data-reveal>
          <p className="label">Tools</p>
          <ul className="tools">
            {a.tool_decisions.map((t: any) => (
              <li key={t.name} className={t.attached ? "tool-on" : ""}>
                <span className="mono">{t.name}</span>
                <span className={`tag ${t.attached ? "tag-supported" : "tag-quiet"}`}>{t.attached ? "attached" : "not attached"}</span>
                <p>{t.reason}</p>
              </li>
            ))}
          </ul>
        </div>
        <div data-reveal>
          <p className="label">Retrieval</p>
          <dl className="kv mono">
            <dt>chunk size</dt>
            <dd>{a.chunking.size} words</dd>
            <dt>overlap</dt>
            <dd>{a.chunking.overlap}</dd>
            <dt>top-k</dt>
            <dd>{a.retrieval.k}</dd>
            <dt>dense weight</dt>
            <dd>{a.retrieval.dense_weight}</dd>
            <dt>neighbours</dt>
            <dd>{a.retrieval.expand_neighbors ? "on" : "off"}</dd>
            <dt>query rewrite</dt>
            <dd>{a.retrieval.query_rewrite ? "on" : "off"}</dd>
          </dl>
          <ul className="rationale">
            {(run.baseline_agent ?? a).config_rationale.map((w: string) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
        <div className="agent-ground" data-reveal>
          <p className="label">Groundability, checked before generation</p>
          <ul className="ground">
            {run.groundability.map((g: any) => (
              <li key={g.topic}>
                <span>{g.topic}</span>
                <span className={`tag tag-${g.final}`}>{g.final}</span>
                {g.reasons.length > 0 && <p className="label">{g.reasons.join("; ")}</p>}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <details className="prompt" data-reveal>
        <summary>
          <span className="label">Final system prompt</span> <span className="mono">v{a.version}</span>
        </summary>
        <pre>{a.system_prompt_rendered}</pre>
      </details>
    </section>
  );
}

function Evals({ evals }: { evals: any }) {
  const [kind, setKind] = useState("all");
  const kinds = useMemo(() => Array.from(new Set(evals.cases.map((c: any) => c.kind))) as string[], [evals]);
  const shown = evals.cases.filter((c: any) => kind === "all" || c.kind === kind);
  return (
    <section className="section" id="evals">
      <div className="section-head">
        <h2 className="h2" data-reveal>
          The exam it <em className="serif heat">wrote</em>
        </h2>
        <p className="section-aside">
          {evals.cases.length} cases generated from the documents; {evals.rejected.length} more were thrown out by validation (facts not
          in the source, answer leaked in the question, duplicates, refusal cases the documents actually answer).
        </p>
      </div>
      <div className="chips-row" role="tablist">
        {["all", ...kinds].map((k) => (
          <button key={k} role="tab" aria-selected={kind === k} className={`chip-s ${kind === k ? "chip-on" : ""}`} onClick={() => setKind(k)}>
            {k.replace("_", " ")}
          </button>
        ))}
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>id</th>
              <th>split</th>
              <th>question</th>
              <th>expects</th>
              <th>key facts</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((c: any) => (
              <tr key={c.id}>
                <td className="mono">{c.id}</td>
                <td className="label">{c.split}</td>
                <td>{c.question}</td>
                <td className="label">{c.expect.replaceAll("_", " ")}</td>
                <td className="mono small">{c.key_facts.join(" · ") || "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {evals.rejected.length > 0 && (
        <details className="rejected">
          <summary className="label">{evals.rejected.length} rejected while generating</summary>
          <ul>
            {evals.rejected.map((r: any, i: number) => (
              <li key={i}>
                <span className="tag">{r.kind}</span> {r.question} <span className="fail">{r.reason}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function Judge({ audit, overrules }: { audit: any; overrules?: number }) {
  if (!audit) return null;
  return (
    <section className="section section-sunk" id="judge">
      <div className="section-head">
        <h2 className="h2" data-reveal>
          Who judges the <em className="serif heat">judge</em>
        </h2>
        <p className="section-aside">
          Passing answers were corrupted on purpose and pushed back through the same runtime checks and judge. A judge that waves these
          through would wave real failures through too.
        </p>
      </div>
      <div className="bars">
        {Object.entries(audit.detection).map(([k, v]: [string, any]) => (
          <div key={k} className="bar-row" data-reveal>
            <span className="bar-name">{k.replaceAll("_", " ")}</span>
            <div className="bar-track">
              <div className={`bar-fill ${v.rate < 1 ? "bar-warn" : ""}`} style={{ width: `${v.rate * 100}%` }} />
            </div>
            <span className="mono">
              {v.caught}/{v.n}
            </span>
            <span className="label">{k === "padded_right" ? "should still pass" : "should fail"}</span>
          </div>
        ))}
      </div>
      <p className="section-aside judge-foot">
        Pairwise with the order swapped: the correct answer won {audit.pairwise?.correct_wins ?? 0}/{audit.pairwise?.n ?? 0};{" "}
        {audit.pairwise?.ties_from_inconsistency ?? 0} verdicts flipped with position. The LLM judge was overruled {overrules?.toFixed(2) ?? "–"}{" "}
        times per case by the deterministic checks.
      </p>
    </section>
  );
}
