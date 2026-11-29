# ForgeAI

ForgeAI takes a one-paragraph brief and a folder of documents and builds a working, tested agent from them. It interviews
the requester, checks that the documents can actually support what was asked, writes a declarative agent definition
(prompt, chunking and retrieval settings, tools, output contract), generates its own exam from the documents, grades
the agent, fixes what fails, and writes a report that says what still doesn't work and why.

Everything runs on small open models (gpt-oss-20b/120b and Qwen 3.8 27B on Groq's free tier, or anything you serve with
Ollama). The design assumption throughout is that every one of those models will sometimes be wrong, including the ones
doing the grading, so each stage is checked by something other than the model that produced it.

**Demo video:** [watch on Google Drive](https://drive.google.com/file/d/1s_iC-aevsenMmJyOgazvS0aDg1lyB2Bu/view?usp=sharing)

![ForgeAI home page](docs/screenshots/home.jpg)

## Results

Both demo runs are committed in full under `runs/`, unattended (`--auto`), on Groq's free tier.

| | HR policy assistant | Ship spares procurement |
|---|---|---|
| documents | 3 policy PDFs | catalogue CSV + 2 supplier terms PDFs + procurement procedure |
| tools the factory attached | none (`csv_lookup` blocked: no table; `calculator`, `current_date` rejected: no requirement needs them) | `csv_lookup`, `calculator` |
| final score, 24 cases | **21/24 (88%)**, 95% CI 69-96% | **18/24 (75%)**, 95% CI 55-88% |
| dev (the critic saw these) / holdout (never shown) | 16/17 / 5/7 | 13/17 / 5/7 |
| by kind | refusals 5/5, ambiguous 3/3, answerable 11/13, cross-document 2/3 | table lookups 4/4, refusals 3/3, cross-document 3/3, answerable 7/11, ambiguous 1/3 |
| fix loop | 2 iterations, stopped early | 2 iterations, both reverted (no dev gain), stopped early |
| judge audit: broken answers caught | 23/24 | 19/23 |
| wall time | 36 min | 46 min |

What still fails, from the reports:

- **HR:** two holdout cases where the agent declined although the answer was in its retrieved passages (lost corporate card, notice period and leave payout), and one cross-document question that only got half the facts.
- **Spares:** two wrong refusals (force majeure notice, a supplier contact), one answer missing half its facts, one retrieval miss on an informally worded holdout question, and two marked as hallucinations. Those last two were reviewed afterwards and are the judge's mistakes, not the agent's: one answer wrote "USD 74 999" with a space as the thousands separator, which the number check split into 74 and 999; in the other the LLM judge listed the supplier names "Nord Marine" and "Kowa" as unsupported claims. Both answers are correct. Both checks were fixed afterwards (`forge/textmatch.py`, `forge/evals/judge.py`, with tests); the committed run keeps the numbers the factory produced at the time, so read its 18/24 as 20/24 with those two cases counted correctly.
- **The judge itself:** on the spares run it caught every dropped fact, wrong number, fake citation and wrongly answered refusal, but marked 3 of 4 correct-but-padded answers as failing and missed one swapped unit. It errs on the strict side; the audit puts that next to the scores rather than hiding it.

The stretch goals have their own committed evidence:

- **Factory vs hand-written agent** (`runs/hr-policy/factory_vs_human.md`): the hand-written HR agent scored 23/24 against the factory's 21/24 on the same eval set. The factory lost the two holdout cases above by declining with the facts in its context, which the hand-written agent answered; the factory won no case the hand-written agent lost, and both missed the same cross-document question. The factory's prompt is more cautious than it needs to be, and that caution costs it on unseen questions.
- **Regression** (`runs/hr-policy-regression/`): after the leave policy was revised, replaying the old eval set against the regenerated agent found 17 cases still passing, 1 that broke, 1 that got fixed, 2 still failing, and 3 that went stale because the policy text they tested had changed.
- **Unseen brief rehearsal:** a port-operations brief and document set the factory was never tuned on, run unattended on local Ollama models (3B/7B), finished at 20/24 (83%). It is not committed (it was a rehearsal, not a demo), but it is where several fixes in the history came from.
- **Port operations, built live for the demo video** (`runs/masters-of-our-chartered-vesse-1130-005357`, brief and documents in `demos/port-ops/`): built through the web UI with the interview answered by hand, 21/24 (88%), holdout 7/7. The factory attached `csv_lookup` and `weather` and rejected `calculator`. Two of the three failures are forecast questions the agent answered correctly from the weather tool, marked as citing a document that wasn't provided: the output contract only counted table lookups as tool evidence, a gap in the runtime rather than in the agent. That was fixed afterwards (`forge/runtime/agent.py`, `forge/evals/judge.py`, with a test); the committed run keeps the numbers it produced at the time. An earlier build of the same brief is in `runs/masters-of-our-chartered-vesse-1129-230833` (22/24).

## Screenshots

A live build on a port-operations brief: the interviewer asks its questions one at a time, then the requirements,
with each must-answer topic already checked against the documents, wait for sign-off before anything is generated.

| | |
|---|---|
| ![Interview question](docs/screenshots/interview.jpg) | ![Requirements sign-off](docs/screenshots/sign-off.jpg) |

A finished run (HR policy): the score with its interval and the dev/holdout split, what the critic changed in each
iteration, what still fails with the evidence for each category, and how often the judge caught answers that were
broken on purpose.

![HR run report](docs/screenshots/run-report.jpg)

| | |
|---|---|
| ![What the critic changed](docs/screenshots/critic.jpg) | ![What still fails](docs/screenshots/still-failing.jpg) |
| ![Judge audit](docs/screenshots/judge-audit.jpg) | ![Ship spares chat](docs/screenshots/chat.jpg) |

The last one is the ship-spares agent answering a price question with `csv_lookup` and `calculator`, its tool calls
shown under the answer and the quoted catalogue row verified against the file.

## Quick start

```
uv sync
cp .env.example .env          # add GROQ_API_KEY, or set FORGE_PROVIDER=ollama
uv run forge                  # the interactive session
```

`forge` on its own opens a session: describe the agent you need and point it at a documents folder, and it runs the
whole factory in place, with a live view of each stage and the interview questions and sign-off asked inline. From
there `/runs`, `/open`, `/report`, `/fails`, `/evals`, `/agent` and `/chat` look at any finished run, and `/compare`
and `/regress` run the stretch goals; `/help` lists everything, and Tab completes commands, run names and paths.

The same steps are also plain commands, for scripts and for the unattended review run:

```
uv run forge build demos/hr-policy            # interactive: interview + sign-off
uv run forge build path/to/folder --auto      # unattended, defaults assumed and reported
uv run forge chat runs/hr-policy              # talk to any generated agent
```

A folder with `brief.md` and `docs/` is the simplest input; `--brief` and `--docs` work too. Supported documents: PDF,
DOCX, Markdown, text, CSV, TSV and Excel (`.xlsx`, one table per sheet).
A brief kept beside the documents is left out of them, so it can't count as evidence for what it asks.

Web UI (factory, live run view, reports, chat):

```
cd web && npm ci && npm run build && cd ..
uv run uvicorn server.app:app --port 7860
```

Or `docker build -t forgeai . && docker run -p 7860:7860 -e GROQ_API_KEY=... forgeai`.

A static copy of the UI with the committed runs is hosted at https://huggingface.co/spaces/subhro30/forgeai: reports,
scorecards, eval cases and iteration changes can all be browsed, and the chat pages replay the answers each agent gave
when it was graded. Building and live chat need the full app above (free Hugging Face hosting no longer runs Docker
apps). To make that copy: `cd web && npm run build:static && cd .. && uv run python -m server.export_static web/dist-static`.

## What happens in a run

| stage | what it does | what could go wrong | what checks it |
|---|---|---|---|
| interview | profiles the documents, asks at most 5 questions (hard cap in code), writes `requirements.json/.md` | the model invents scope, or assumes the documents cover things they don't | the groundability guard below; unanswered questions are recorded as assumed defaults |
| groundability | retrieves evidence for every must-answer topic and asks for a verdict with a supporting quote | the model says "supported" for something the documents never mention | the quote must exist in the retrieved passages, the cited passage ids must be ones it was shown, very low retrieval similarity downgrades the verdict. Unsupported topics move to must-refuse, unless a live tool answers them (a forecast is never in the documents), and then only if that tool really gets attached |
| sign-off | the requester approves or edits the requirements (CLI or web) | - | unattended runs say "approved by nobody" in the requirements |
| generate | writes a sectioned system prompt, picks chunk size from section lengths and retrieval weighting from the data type, proposes tools | the model attaches tools the brief doesn't need (an HR agent with a weather tool), or drops a refusal topic | tools pass a deterministic gate: a precondition (no CSV, no `csv_lookup`) and an explicit need in the requirements. Missing refusal topics are appended |
| evals | 20+ cases: answerable, cross-document, ambiguous, out-of-scope, gap, tool | questions whose "expected facts" aren't in the source, questions that leak the answer, "must refuse" cases the documents (or a table) actually answer, too few cases from a short document set | every key fact is matched against its source chunk; leaks and near-duplicates are rejected; borderline refusal cases go through the groundability check, and refusal cases that name a table row and column are dropped. Table cases are templated from real rows, so their answers are computed, not guessed; live-tool cases only pass if the tool was called. Short document sets are drawn from again for different facts until there are 20. Rejections are logged with reasons |
| judge | deterministic checks plus an LLM rubric | position, verbosity and self-preference bias; the judge crediting facts that aren't there | per-fact binary questions instead of a holistic score, answers capped in length, judge from a different model family than the agent, pairwise comparisons asked in both orders. Every "fact stated" claim needs a span that exists in the answer with the right numbers and units; "unsupported claim" findings whose numbers are in the context are thrown out |
| fix | classifies each failure as retrieval miss, wrong refusal, hallucination or prompt defect, changes one setting or one prompt section per category, re-runs | fitting the fixes to the test questions | the critic only sees dev-split failures; the holdout split is scored for the baseline and the final agent only. A change that doesn't improve dev is reverted. At most 3 iterations, early stop when an iteration stops paying, optional token/time budget |
| audit | corrupts passing answers (wrong number, wrong unit, dropped fact, padding, fake citation, answering a refusal case) and re-scores them | a judge that waves bad answers through | detection rates are printed in the report next to the scores they qualify |
| report | `report.md`, `scorecard.json`, per-iteration logs and diffs | a factory that reports 100% | 95% intervals on every score, dev vs holdout, and a "what still fails and why" section built from measured evidence |

The failure categories are decided from evidence the judge collected, not from the critic's opinion: whether the key
facts were in the retrieved context, whether the agent refused, whether it stated numbers that appear nowhere in its
context. The critic model only adds the one-line explanation and points at a prompt section.

## Requirements map

| | where |
|---|---|
| 1. intake interviewer | `forge/intake/interviewer.py`, `forge/intake/profile.py` |
| 2. groundability guard | `forge/intake/groundability.py` |
| 3. agent generator | `forge/agent/generator.py`, `forge/agent/spec.py`, tools in `forge/tools/registry.py` |
| 4. eval generator (prompts committed) | `forge/evals/generator.py`, `forge/prompts/eval_*.md` |
| 5. judge and its defences | `forge/evals/judge.py`, `forge/evals/audit.py`, `forge/textmatch.py` |
| 6. critic-optimizer loop | `forge/optimize/critic.py`, `forge/optimize/fixes.py`, `forge/optimize/loop.py` |
| 7. honest reporting | `forge/report.py`, `runs/*/report.md` |
| 8. runnable product | `forge/runtime/agent.py`, the `forge` session (`forge/shell.py`), `forge chat`, the chat page in the web UI |
| 9. two demonstrations | `runs/hr-policy`, `runs/ship-spares` (inputs in `demos/`, synthesis prompts in `demos/*/synthesis.json`) |
| prompt tournament | `forge/optimize/tournament.py` (`--tournament 3`) |
| budget enforcement | `forge/optimize/loop.py` (`--max-tokens`, `--max-minutes`, early stop) |
| human checkpoint | `forge build` without `--auto`, or the web UI |
| factory vs human | `baseline/hr_handwritten.json`, `forge compare`, `runs/hr-policy/factory_vs_human.md` |
| regression mode | `forge/regress.py`, `forge regress`, `runs/hr-policy-regression` |
| UI and hosting | `server/app.py`, `web/`, `Dockerfile`, static copy via `server/export_static.py` |

Every LLM call of a run (prompt, output, model, tokens, latency) is in its `trace.jsonl`. Deterministic calls are cached,
so a run can be replayed without spending tokens.

## Models

Stages ask for a model by role, so the provider is swappable (`FORGE_PROVIDER=groq|ollama`, or `FORGE_MODEL_JUDGE=...`
for a single role):

| role | Groq | Ollama |
|---|---|---|
| interviewer, agent | openai/gpt-oss-20b | qwen2.5:3b |
| generator, critic | openai/gpt-oss-120b | qwen2.5:7b |
| judge | qwen/qwen3.8-27b | llama3.2:3b |

Groq's free tier allows about 8k tokens per minute and 200k tokens per day per model, so roles are spread over three
models and the client paces itself. A full run takes 20-40 minutes, most of it waiting on the agent model's per-minute
limit, and uses 100-180k agent tokens: about one full run per day on a free key. `--max-tokens` stops a run cleanly
before that (no new iteration starts past the budget, and one cut off by the hard limit is discarded, never half-applied). If a run can't finish after the agent has been\ngenerated (daily limit, budget, a crash), it still saves `agent.json` and a partial `report.md` saying how far it got. On a paid tier raise the
pacing with `FORGE_RPM` / `FORGE_TPM`.

Small models fail in mundane ways, and a run is expected to survive them: replies that aren't valid JSON are repaired
or re-asked, a provider that rejects a generation outright ("parsing failed") gets one retry and then the raw text, and
a case whose answer still breaks is scored as a failure rather than stopping the run. On Ollama, the first call to each
model can take a minute or two while it loads; local requests get a 10 minute timeout.

## Layout

```
forge/        the factory (intake, agent, evals, optimize, runtime, rag, tools, prompts)
server/       FastAPI: build jobs with SSE progress, interview and sign-off endpoints, runs, chat
web/          Vite + React UI
demos/        the two demo briefs and document sets, plus the revised policy for the regression demo
runs/         complete committed artifacts of the demo runs
baseline/     the hand-written agent used for the factory vs human comparison
tests/        deterministic parts, with a scripted fake LLM for the stages that call one
```

## Limitations

- About 24 cases per run is a small sample; the intervals are wide and the report says so.
- The eval set is generated from the same documents the agent reads. It checks the agent against what the documents
  say, which is not the same as what real users will ask.
- Fact matching is strict on numbers and units and loose on wording; a correct answer phrased very differently can be
  marked as missing a fact. The LLM judge can credit it, but only with a span that verifiably exists in the answer.
- The demo documents are LLM-generated (prompts in `demos/*/synthesis.json`) and contain some contradictions between
  documents. Those are left in; a couple of eval cases exercise them.
