import { FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import AssemblyLine from "../components/AssemblyLine";
import { ScoreDelta } from "../components/Score";
import { api, RunSummary, STATIC } from "../lib/api";
import { useLineReveal, useScrollReveal } from "../lib/motion";

const DEMOS = [
  { key: "hr-policy", label: "HR policy assistant", note: "3 policy PDFs" },
  { key: "ship-spares", label: "Ship spares procurement", note: "catalogue CSV + supplier PDFs" },
];

export default function Home() {
  const hero = useLineReveal<HTMLHeadingElement>();
  const page = useScrollReveal<HTMLDivElement>();
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.runs().then(setRuns).catch((e) => setError(e.message));
  }, []);

  return (
    <div ref={page}>
      <section className="hero">
        <p className="label hero-kicker">The agent that builds agents</p>
        <h1 className="hero-title" ref={hero}>
          <span data-line><span>One paragraph in.</span></span>
          <span data-line>
            <span>
              A <em className="serif heat">tested</em> agent
            </span>
          </span>
          <span data-line><span>out.</span></span>
        </h1>
        <div className="hero-foot">
          <p className="hero-lede">
            ForgeAI interviews you, writes the agent, generates its own exam from your documents, grades the
            answers, fixes what fails, and tells you plainly what it couldn't fix.
          </p>
          <a
            href="#start"
            className="btn btn-heat"
            onClick={
              STATIC
                ? (e) => {
                    // with hash routing the fragment is a route, so scroll by hand
                    e.preventDefault();
                    document.getElementById("start")?.scrollIntoView();
                  }
                : undefined
            }
          >
            {STATIC ? "Run it yourself" : "Start a run"} <span aria-hidden>→</span>
          </a>
        </div>
      </section>

      <section className="section section-line" aria-labelledby="how">
        <div className="section-head">
          <p className="label" id="how">How a run works</p>
          <p className="section-aside">Every stage is checked by something other than the model that produced it.</p>
        </div>
        <AssemblyLine />
      </section>

      <section className="section" aria-labelledby="runs-title">
        <div className="section-head">
          <h2 className="h2" id="runs-title" data-reveal>
            Finished runs
          </h2>
          <p className="section-aside" data-reveal>
            Scores are the share of generated cases passed, with a 95% interval. The tick marks the baseline before any fixes.
          </p>
        </div>
        {error && <p className="notice notice-fail">Couldn't load runs: {error}</p>}
        {runs === null && !error && <p className="label">loading runs…</p>}
        {runs && runs.length === 0 && <p className="section-aside">No runs yet. Start one below.</p>}
        <ul className="runs">
          {runs?.map((r) => (
            <li key={r.name} data-reveal>
              <Link to={`/runs/${r.name}`} className="run-row">
                <div className="run-id">
                  <span className="run-agent">{r.agent}</span>
                  <span className="label mono">{r.name}</span>
                </div>
                <p className="run-desc">{r.description}</p>
                <div className="run-tools">
                  {r.tools.length ? r.tools.map((t) => <span key={t} className="tag">{t}</span>) : <span className="tag tag-quiet">no tools</span>}
                </div>
                <div className="run-score">
                  <ScoreDelta baseline={r.baseline} final={r.final} />
                </div>
                <span className="run-arrow" aria-hidden>
                  →
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </section>

      {STATIC ? <RunItYourself /> : <StartRun />}
    </div>
  );
}

function RunItYourself() {
  return (
    <section className="section start" id="start" aria-labelledby="start-title">
      <div className="start-intro">
        <h2 className="h1" id="start-title" data-reveal>
          Run it <em className="serif heat">yourself</em>
        </h2>
        <p className="section-aside" data-reveal>
          This is a static copy: the runs above are the committed demo runs, and their chat pages replay the answers each
          agent gave when it was graded. Building a new agent needs the full app and a free Groq key (or Ollama). A run
          takes 20 to 40 minutes.
        </p>
      </div>
      <div className="start-form" data-reveal>
        <pre className="mono small">{`git clone https://github.com/Subhro-ai/OceanAiProject forgeai
cd forgeai && uv sync
cp .env.example .env     # GROQ_API_KEY, or FORGE_PROVIDER=ollama
uv run forge build demos/hr-policy
uv run forge chat runs/hr-policy

# or the web app
docker build -t forgeai .
docker run -p 7860:7860 -e GROQ_API_KEY=... forgeai`}</pre>
      </div>
    </section>
  );
}

function StartRun() {
  const nav = useNavigate();
  const fileInput = useRef<HTMLInputElement>(null);
  const [brief, setBrief] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [demo, setDemo] = useState("");
  const [interactive, setInteractive] = useState(true);
  const [tournament, setTournament] = useState(0);
  const [busy, setBusy] = useState(false);
  const [serverBusy, setServerBusy] = useState(false);
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    api.health().then((h) => setServerBusy(h.busy)).catch(() => undefined);
  }, []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    if (!demo && (!brief.trim() || files.length === 0)) {
      setError("Write a brief and add at least one document, or pick a demo.");
      return;
    }
    const form = new FormData();
    form.set("brief", brief);
    form.set("demo", demo);
    form.set("interactive", String(interactive));
    form.set("tournament", String(tournament));
    files.forEach((f) => form.append("files", f));
    setBusy(true);
    try {
      const { job, run } = await api.startBuild(form);
      nav(`/build/${job}?run=${encodeURIComponent(run)}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  const addFiles = (list: FileList | null) => {
    if (!list) return;
    setDemo("");
    setFiles((prev) => [...prev, ...Array.from(list)].filter((f, i, a) => a.findIndex((x) => x.name === f.name) === i));
  };

  return (
    <section className="section start" id="start" aria-labelledby="start-title">
      <div className="start-intro">
        <h2 className="h1" id="start-title" data-reveal>
          Start a <em className="serif heat">run</em>
        </h2>
        <p className="section-aside" data-reveal>
          A run takes 20 to 40 minutes on free-tier models. In interactive mode you answer the interview and sign off on the
          requirements; unattended runs take the defaults and say so in the report.
        </p>
        {serverBusy && <p className="notice">Another run is in progress. You can still browse finished runs.</p>}
      </div>

      <form className="start-form" onSubmit={submit} data-reveal>
        <fieldset className="field">
          <legend className="label">Use a demo</legend>
          <div className="chips">
            {DEMOS.map((d) => (
              <button
                type="button"
                key={d.key}
                className={`chip ${demo === d.key ? "chip-on" : ""}`}
                aria-pressed={demo === d.key}
                onClick={() => {
                  setDemo(demo === d.key ? "" : d.key);
                  setFiles([]);
                }}
              >
                {d.label}
                <span className="label">{d.note}</span>
              </button>
            ))}
          </div>
        </fieldset>

        <p className="or label" aria-hidden>
          or bring your own
        </p>

        <label className="field">
          <span className="label">Brief</span>
          <textarea
            rows={5}
            value={brief}
            onChange={(e) => {
              setBrief(e.target.value);
              if (e.target.value) setDemo("");
            }}
            placeholder="I need an assistant that answers HR policy questions for shore staff…"
          />
        </label>

        <div
          className={`drop ${dragging ? "drop-on" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            addFiles(e.dataTransfer.files);
          }}
        >
          <input ref={fileInput} type="file" multiple hidden accept=".pdf,.md,.txt,.docx,.csv,.tsv,.xlsx" onChange={(e) => addFiles(e.target.files)} />
          <button type="button" className="drop-btn" onClick={() => fileInput.current?.click()}>
            Drop documents here or <u>browse</u>
          </button>
          <span className="label">pdf · docx · md · txt · csv · tsv · xlsx</span>
          {files.length > 0 && (
            <ul className="files">
              {files.map((f) => (
                <li key={f.name} className="mono">
                  {f.name}
                  <button type="button" aria-label={`remove ${f.name}`} onClick={() => setFiles(files.filter((x) => x !== f))}>
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="options">
          <label className="toggle">
            <input type="checkbox" checked={interactive} onChange={(e) => setInteractive(e.target.checked)} />
            <span>Interview me and let me approve the requirements</span>
          </label>
          <label className="select">
            <span className="label">Prompt tournament</span>
            <select value={tournament} onChange={(e) => setTournament(Number(e.target.value))}>
              <option value={0}>off</option>
              <option value={2}>2 candidates</option>
              <option value={3}>3 candidates</option>
            </select>
          </label>
        </div>

        {error && <p className="notice notice-fail">{error}</p>}
        <button className="btn btn-heat btn-wide" disabled={busy || serverBusy}>
          {busy ? "Starting…" : "Forge the agent"} <span aria-hidden>→</span>
        </button>
      </form>
    </section>
  );
}
