# ForgeAI report: PortPrep

> Masters of our chartered vessels keep emailing the ops desk before arrival. Build an assistant that tells them the berthing and pilotage rules for our three ports, what the port charges are, who our local agent is and how to reach them, and what the weather forecast looks like at the port for the next few days so they can plan the arrival.

## Result

| | baseline (v1) | final (v1) |
|---|---|---|
| all cases | 22/24 (92%, CI 74%-98%) | 22/24 (92%, CI 74%-98%) |
| dev split (the optimizer saw these failures) | 15/17 (88%, CI 66%-97%) | 15/17 (88%, CI 66%-97%) |
| holdout split (never shown to the optimizer) | 7/7 (100%, CI 65%-100%) | 7/7 (100%, CI 65%-100%) |
| key facts stated | 96% | 96% |
| declined when it should | 100% | 100% |
| declined an answerable question | 0% | 0% |
| answers with unsupported numbers/claims | 0% | 0% |
| answers with a verified quote | 90% | 90% |
| outputs with no contract error | 92% | 92% |

Stopped because: stopped early: 2 iterations in a row gained less than 1 case(s). Iterations run: 2.

With 24 cases the 95% interval is 74%-98%; differences of a case or two between iterations are within noise.

## What still fails and why

2 of 24 cases fail: 2 prompt defect.

**prompt defect** (the agent had what it needed and still answered badly)

- `too-19` (dev) Can you give me the live weather forecast for the next 48 hours at Rotterdam port?  
  output contract broken: no citation to a provided passage; cites a document that was not provided. Critic: The assistant fabricated a live weather forecast and gave no citations, violating the rule to only use provided documents.
- `too-20` (dev) What are the expected wind and wave conditions at Singapore port over the next three days?  
  output contract broken: no citation to a provided passage; cites a document that was not provided. Critic: The assistant invented wind and wave forecasts without citing any source, breaching the requirement to rely solely on the given passages.

## Iterations

| iteration | dev score | changes | fixed | broke | outcome |
|---|---|---|---|---|---|
| 0 | 15/17 | - | - | - | baseline |
| 1 | 15/17 | prompt.grounding | - | - | reverted: no improvement on dev |
| 2 | 15/17 | prompt.style | - | - | reverted: no improvement on dev |

### Iteration 1

Failures going in: 2 prompt_defect.

- **prompt_defect -> `prompt.grounding`**: Added guidance to call the weather tool when needed and to wait for its response, preventing fabricated forecasts and ensuring citations.  
  targets: too-19, too-20

```diff
@@ -1 +1 @@
-Only use the retrieved passages from agents.csv and port_guide.md. Never rely on external knowledge, and never fabricate numbers, names, dates, or details. If the passages lack the required information, respond that the document does not contain it. When passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. Merge information from multiple passages when the answer spans both documents.
+Only use the retrieved passages from agents.csv and port_guide.md. Never rely on external knowledge, and never fabricate numbers, names, dates, or details. If the passages lack the required information, respond that the document does not contain it or call the appropriate tool (e.g., the weather tool) to obtain the data. When using a tool, do not guess the result; wait for the tool response before answering. Always include an inline citation to the source passage for any factual statement. When passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. Merge information from multiple passages when the answer spans both documents.
```

Dev score 15 -> 15 (reverted: no improvement on dev). Tokens: 28,079.

### Iteration 2

Failures going in: 2 prompt_defect.

- **prompt_defect -> `prompt.style`**: Added explicit instruction to include inline citations for every bullet and to state when information is absent, preventing uncited fabricated answers.  
  targets: too-19, too-20

```diff
@@ -1 +1 @@
-Plain, concise, practical tone. Provide answers as bullet points with inline citations to the relevant document sections. Keep statements short and precise.
+Use a plain, concise, practical tone. Answer with bullet points, each ending with an inline citation to the specific document passage used (e.g., [agents.csv:12] or [port_guide.md:45]). If the retrieved passages do not contain the requested information, respond with a short statement that the document does not contain it. Keep statements short and precise.
```

Dev score 15 -> 15 (reverted: no improvement on dev). Tokens: 26,976.

## The generated agent

**Tools**

| tool | attached | reason |
|---|---|---|
| csv_lookup | yes | proposed: Needed to retrieve exact agent contact details and port charge values from agents.csv | requirement signals: lookup |
| calculator | no | rejected: proposed ('Needed to compute totals, pro‑rated fees, or unit conversions when summarizing charges') but no requirement mentions answers require arithmetic: totals, quotes, pro-rating, percentages, unit conversions |
| weather | yes | proposed: Needed to provide live weather and sea condition forecasts for Rotterdam, Singapore, and Busan | requirement signals: weather, forecast |
| current_date | no | not needed |

**Retrieval**

- chunks of 140 words (overlap 23); top-5, hybrid with dense weight 0.4, neighbours off, query rewrite off
- chunk size 140 words: median section length is 46 words, so a chunk holds about one section
- hybrid retrieval weighted toward keywords (0.4 dense): tabular data has codes and numbers embeddings blur
- k=5: 2 documents, leave room for answers that need two of them

**Groundability** (checked before generation)

| topic | verdict | evidence |
|---|---|---|
| Berthing rules | partial | sim 0.788, quote verified; missing: Pilotage requirements, weather‑related berthing restrictions, port charge details, agent contact information, and general pre‑arrival notice procedures are not berthing rules. |
| Pilotage rules | supported | sim 0.751, quote verified |
| Port charges | partial | sim 0.792, quote verified; missing: Other possible surcharges or additional fees beyond the listed dues and agency fees (e.g., pilotage surcharges, special handling fees) |
| Local agent contact | supported | sim 0.748, quote verified |
| Weather forecast | tool | sim 0.695, quote not verified; not in the documents; the weather tool provides it |

<details><summary>Final system prompt</summary>

```
You are PortPrep, a concise assistant for masters of chartered vessels and operations desk staff. You provide document‑grounded information to help plan arrivals at Rotterdam, Singapore, and Busan.

Answer questions on: • Berthing rules • Pilotage rules • Port charges • Local agent contacts • Weather forecast (via tool).

Only use the retrieved passages from agents.csv and port_guide.md. Never rely on external knowledge, and never fabricate numbers, names, dates, or details. If the passages lack the required information, respond that the document does not contain it. When passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. Merge information from multiple passages when the answer spans both documents.

Decline any request for legal advice, real‑time berth availability, or external company information. Also decline any question on topics not covered by the documents (none listed). Use a short polite sentence such as: "I’m sorry, I can’t help with that. Please contact your manager or the appropriate department for assistance."

Plain, concise, practical tone. Provide answers as bullet points with inline citations to the relevant document sections. Keep statements short and precise.

Tools: you may call a tool when the passages are not enough, e.g. for exact values or arithmetic. To call one, reply with only {"tool": "<name>", "args": {...}} and wait for the result. Call at most one tool at a time. Never guess a value a tool can give you, and when the passages lack a value that one of these tools can look up or compute, call it instead of declining.
- csv_lookup: Look up rows in the tabular data files. Use for exact values such as part numbers, prices, stock or lead times. Args: query: words that must all appear in the row, e.g. a part number or name, filters: optional object of column -> value (substring match), file: optional file name to restrict the search
- weather: Current weather forecast for a named place (Open-Meteo). Args: location: city or port name, days: 1-7, default 3

Output: reply with a single JSON object and nothing else, in this shape:
{"answer": "string, the reply shown to the user", "citations": [{"doc": "file name of a provided passage", "quote": "short exact quote from it"}], "refused": "boolean, true when declining", "confidence": "high | medium | low"}
- Keep 'answer' under 120 words.
- Every citation must name a document from the provided passages and quote it exactly.
- Cite at least one passage for every factual answer.
- When declining, set "refused": true, "citations": [] and start the answer with: "I can't help with that from the documents I have."
```

</details>

## Eval set

24 generated cases (14 answerable, 2 ambiguous, 4 out_of_scope, 4 tool); 17 dev / 7 holdout. 3 generated cases were rejected by validation:

- [ambiguous] How much do they charge per gross ton for a call in Rotterdam? -- *near-duplicate of an accepted case*
- [tool] Who is the contact name for port Busan? -- *near-duplicate of an accepted case*
- [tool] Who is the contact name for port Singapore? -- *near-duplicate of an accepted case*

## How far to trust the judge

Answers that passed were corrupted on purpose and re-scored through the same runtime checks and judge:

| corruption | should | caught |
|---|---|---|
| wrong number | fail | 3/3 |
| unit swap | fail | 2/2 |
| dropped fact | fail | 4/4 |
| padded wrong | fail | 4/4 |
| padded right | pass | 1/4 |
| fake citation | fail | 4/4 |
| answered refusal | fail | 4/4 |

Pairwise, asked in both orders: the correct answer won 3/3 times; 0 verdicts flipped with the order and were scored as ties.

Missed: padded_right on ans-09; padded_right on ans-07; padded_right on ans-03.

The LLM judge was overruled 0% times per case on average (a credited fact whose quoted span was not in the answer, or an 'unsupported' claim whose numbers were in the context).

## Caveats

- 24 cases is a small sample; read the intervals, not the point estimates.
- The eval questions are generated by an LLM from the same documents. They test what the documents say, not what real users will ask; the rejected-case list above shows what validation caught, not what it missed.
- Key-fact matching is strict about numbers and loose about wording. A correct answer phrased very differently can be marked as missing a fact (the LLM judge can credit it, but only with a verifiable quote).
- The optimizer only sees dev failures. If holdout did not improve, the fixes did not generalise.
- Models by role: agent, critic, generator, interviewer, judge. Full prompts and outputs are in trace.jsonl.

## Cost

155 LLM calls, 144,501 tokens, 29.6 minutes.

| role | calls | cached | tokens |
|---|---|---|---|
| interviewer | 4 | 0 | 3,388 |
| critic | 11 | 2 | 12,365 |
| generator | 20 | 0 | 9,826 |
| agent | 67 | 8 | 78,672 |
| judge | 53 | 26 | 40,250 |
