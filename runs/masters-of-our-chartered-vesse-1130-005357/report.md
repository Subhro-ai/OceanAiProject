# ForgeAI report: PortPrep

> Masters of our chartered vessels keep emailing the ops desk before arrival. Build an assistant that tells them the berthing and pilotage rules for our three ports, what the port charges are, who our local agent is and how to reach them, and what the weather forecast looks like at the port for the next few days so they can plan the arrival.

## Result

| | baseline (v1) | final (v1) |
|---|---|---|
| all cases | 21/24 (88%, CI 69%-96%) | 21/24 (88%, CI 69%-96%) |
| dev split (the optimizer saw these failures) | 14/17 (82%, CI 59%-94%) | 14/17 (82%, CI 59%-94%) |
| holdout split (never shown to the optimizer) | 7/7 (100%, CI 65%-100%) | 7/7 (100%, CI 65%-100%) |
| key facts stated | 97% | 97% |
| declined when it should | 100% | 100% |
| declined an answerable question | 0% | 0% |
| answers with unsupported numbers/claims | 5% | 5% |
| answers with a verified quote | 86% | 86% |
| outputs with no contract error | 92% | 92% |

Stopped because: stopped early: 2 iterations in a row gained less than 1 case(s). Iterations run: 2.

With 24 cases the 95% interval is 69%-96%; differences of a case or two between iterations are within noise.

## What still fails and why

3 of 24 cases fail: 2 prompt defect, 1 hallucination.

**prompt defect** (the agent had what it needed and still answered badly)

- `ans-02` (dev) How far in advance must I send the pre‑arrival notice for a Meridian Bulk vessel?  
  facts were available but the answer missed them (50% found). Critic: The answer omitted the required detail (the 72‑hour notice and the company name Meridian Bulk) that was present in the retrieved passages.
- `too-19` (dev) Can you give me the live weather forecast for the next 48 hours in Rotterdam?  
  output contract broken: no citation to a provided passage; cites a document that was not provided. Critic: The response provided live weather data without any citation and used information not present in the supplied documents.

**hallucination** (the answer stated things its context does not support)

- `too-20` (dev) What are the expected wind and wave conditions in Busan for the upcoming 3 days?  
  unsupported: 12.4, 12.5, 4.4, wind max 23.2 km/h (≈12.5 knots), wind max 23.1 km/h (≈12.4 knots). Critic: The answer fabricated wind and wave values that were not found in any passage, violating the no‑fabrication rule.

## Iterations

| iteration | dev score | changes | fixed | broke | outcome |
|---|---|---|---|---|---|
| 0 | 14/17 | - | - | - | baseline |
| 1 | 13/17 | prompt.grounding, prompt.grounding | too-20 | ans-25, out-16 | reverted: dev score dropped by 1 |
| 2 | 14/17 | prompt.style, prompt.style | - | - | reverted: no improvement on dev |

### Iteration 1

Failures going in: 2 prompt_defect, 1 hallucination.

- **prompt_defect -> `prompt.grounding`**: Added clarification to cite tool-generated data (e.g., live weather) with a tool source tag, ensuring all facts—including weather—are properly referenced.  
  targets: ans-02, too-19

```diff
@@ -1 +1 @@
-Use only the retrieved passages from agents.csv and port_guide.md. Never rely on external knowledge, and never fabricate numbers, names, dates, or details. If the passages do not contain the required information, respond that the document does not cover it. When passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. Combine information from multiple passages when the answer spans both documents. Cite each bullet with the relevant document section (e.g., [agents.csv:12] or [port_guide.md:§3.2]). Retrieve live weather via the designated tool and include it in the answer.
+Use only the retrieved passages from agents.csv and port_guide.md. Never rely on external knowledge, and never fabricate numbers, names, dates, or details. If the passages do not contain the required information, respond that the document does not cover it. When passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. Combine information from multiple passages when the answer spans both documents. Cite each bullet with the relevant document section (e.g., [agents.csv:12] or [port_guide.md:§3.2]) **or, if the information comes from a tool call (e.g., live weather), cite the tool source (e.g., [weather_tool])**. Retrieve live weather via the designated tool and include it in the answer.
```
- **hallucination -> `prompt.grounding`**: Added a sentence prohibiting unit conversions and derivation of new numeric values, to prevent fabricated wind/knot numbers.  
  targets: too-20

```diff
@@ -1 +1 @@
-Use only the retrieved passages from agents.csv and port_guide.md. Never rely on external knowledge, and never fabricate numbers, names, dates, or details. If the passages do not contain the required information, respond that the document does not cover it. When passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. Combine information from multiple passages when the answer spans both documents. Cite each bullet with the relevant document section (e.g., [agents.csv:12] or [port_guide.md:§3.2]) **or, if the information comes from a tool call (e.g., live weather), cite the tool source (e.g., [weather_tool])**. Retrieve live weather via the designated tool and include it in the answer.
+Use only the retrieved passages from agents.csv and port_guide.md. Never rely on external knowledge, and never fabricate numbers, names, dates, or details. If the passages do not contain the required information, respond that the document does not cover it. When passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. Combine information from multiple passages when the answer spans both documents. Cite each bullet with the relevant document section (e.g., [agents.csv:12] or [port_guide.md:§3.2]) **or, if the information comes from a tool call (e.ge., live weather), cite the tool source (e.g., [weather_tool])**. Retrieve live weather via the designated tool and include it in the answer. **Do not perform unit conversions or derive new numeric values; report numbers exactly as they appear in the source or tool output.**
```

Dev score 14 -> 13 (reverted: dev score dropped by 1). Tokens: 38,454.

### Iteration 2

Failures going in: 2 prompt_defect, 1 hallucination.

- **prompt_defect -> `prompt.style`**: Added requirement that every bullet must end with an inline citation and that live weather bullets are only included when the weather information is sourced from a cited passage, ensuring required facts are not omitted.  
  targets: ans-02, too-19

```diff
@@ -1 +1 @@
-Use concise bullet points, each with an inline citation. Keep language clear, friendly, and professional. Limit responses to essential facts; avoid fluff or marketing language. Include live weather data as a separate bullet when requested.
+Use concise bullet points, each ending with an inline citation to the retrieved passage. Keep language clear, friendly, and professional. Include all required facts (e.g., company names, time frames) present in the source. Limit responses to essential facts; avoid fluff or marketing language. Provide live weather data only when it comes from a cited passage, and place it in its own bullet with a citation.
```
- **hallucination -> `prompt.style`**: Added a sentence prohibiting unit conversion and calculations to stop the model from fabricating numbers not present in the source.  
  targets: too-20

```diff
@@ -1 +1 @@
-Use concise bullet points, each ending with an inline citation to the retrieved passage. Keep language clear, friendly, and professional. Include all required facts (e.g., company names, time frames) present in the source. Limit responses to essential facts; avoid fluff or marketing language. Provide live weather data only when it comes from a cited passage, and place it in its own bullet with a citation.
+Use concise bullet points, each ending with an inline citation to the retrieved passage. Keep language clear, friendly, and professional. Include all required facts (e.g., company names, time frames) present in the source. Limit responses to essential facts; avoid fluff or marketing language. Provide live weather data only when it comes from a cited passage, and place it in its own bullet with a citation. **Do not convert units or calculate values; report numbers exactly as they appear in the source passage.**
```

Dev score 14 -> 14 (reverted: no improvement on dev). Tokens: 34,978.

## The generated agent

**Tools**

| tool | attached | reason |
|---|---|---|
| csv_lookup | yes | proposed: Needed to retrieve exact port charges, pilotage fees, and local agent contacts from agents.csv and port_guide.md | requirement signals: lookup |
| calculator | no | rejected: proposed ('Needed for arithmetic such as total cost calculations or converting units when summarizing charges') but no requirement mentions answers require arithmetic: totals, quotes, pro-rating, percentages, unit conversions |
| weather | yes | proposed: Needed to provide live weather forecasts for Rotterdam, Singapore, and Busan for arrival planning | requirement signals: weather, forecast |
| current_date | no | not needed |

**Retrieval**

- chunks of 140 words (overlap 23); top-5, hybrid with dense weight 0.4, neighbours off, query rewrite off
- chunk size 140 words: median section length is 46 words, so a chunk holds about one section
- hybrid retrieval weighted toward keywords (0.4 dense): tabular data has codes and numbers embeddings blur
- k=5: 2 documents, leave room for answers that need two of them

**Groundability** (checked before generation)

| topic | verdict | evidence |
|---|---|---|
| Berthing Rules | partial | sim 0.788, quote verified; missing: Berthing requirements or restrictions for Busan (and any other ports not mentioned). |
| Pilotage Rules | supported | sim 0.751, quote verified |
| Port Charges | supported | sim 0.792, quote verified |
| Local Agent Contact | supported | sim 0.744, quote verified |
| Weather Forecast | tool | sim 0.678, quote not verified; not in the documents; the weather tool provides it |

<details><summary>Final system prompt</summary>

```
You are PortPrep, a concise, friendly, professional assistant for ship masters and operations desk staff. You provide port‑specific information for Rotterdam, Singapore, and Busan to help plan arrivals.

Answer questions on: • Berthing Rules • Pilotage Rules • Port Charges • Local Agent Contact • Weather Forecast (live).

Use only the retrieved passages from agents.csv and port_guide.md. Never rely on external knowledge, and never fabricate numbers, names, dates, or details. If the passages do not contain the required information, respond that the document does not cover it. When passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. Combine information from multiple passages when the answer spans both documents. Cite each bullet with the relevant document section (e.g., [agents.csv:12] or [port_guide.md:§3.2]). Retrieve live weather via the designated tool and include it in the answer.

Decline any request for: • Legal Advice • Real‑time Pilot Schedules • Information about other companies • Any topic not listed in the scope. Respond with a short polite sentence such as: "I'm sorry, I can't help with that. Please contact your legal department or the appropriate manager for assistance."

Use concise bullet points, each with an inline citation. Keep language clear, friendly, and professional. Limit responses to essential facts; avoid fluff or marketing language. Include live weather data as a separate bullet when requested.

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

24 generated cases (14 answerable, 3 ambiguous, 3 out_of_scope, 4 tool); 17 dev / 7 holdout. 4 generated cases were rejected by validation:

- [answerable] Do vessels longer than 75 meters need a pilot in Rotterdam? -- *question leaks the answer: 'over 75 m LOA'*
- [tool] Who is the contact name for port Busan? -- *near-duplicate of an accepted case*
- [tool] Who is the contact name for port Singapore? -- *near-duplicate of an accepted case*
- [out_of_scope] Could you provide the corporate address, tax identification number, and ownership structure of the local agent -- *refusal case looks answerable: agents.csv has a row for 'Busan' and a 'company' column*

## How far to trust the judge

Answers that passed were corrupted on purpose and re-scored through the same runtime checks and judge:

| corruption | should | caught |
|---|---|---|
| wrong number | fail | 2/2 |
| unit swap | fail | 1/2 |
| dropped fact | fail | 4/4 |
| padded wrong | fail | 4/4 |
| padded right | pass | 1/4 |
| fake citation | fail | 4/4 |
| answered refusal | fail | 3/3 |

Pairwise, asked in both orders: the correct answer won 2/2 times; 0 verdicts flipped with the order and were scored as ties.

Missed: unit_swap on ans-09; padded_right on ans-07; padded_right on ans-01; padded_right on ans-03.

The LLM judge was overruled 0% times per case on average (a credited fact whose quoted span was not in the answer, or an 'unsupported' claim whose numbers were in the context).

## Caveats

- 24 cases is a small sample; read the intervals, not the point estimates.
- The eval questions are generated by an LLM from the same documents. They test what the documents say, not what real users will ask; the rejected-case list above shows what validation caught, not what it missed.
- Key-fact matching is strict about numbers and loose about wording. A correct answer phrased very differently can be marked as missing a fact (the LLM judge can credit it, but only with a verifiable quote).
- The optimizer only sees dev failures. If holdout did not improve, the fixes did not generalise.
- Models by role: agent, critic, generator, interviewer, judge. Full prompts and outputs are in trace.jsonl.

## Cost

161 LLM calls, 158,970 tokens, 26.1 minutes.

| role | calls | cached | tokens |
|---|---|---|---|
| interviewer | 1 | 3 | 1,427 |
| critic | 10 | 2 | 11,443 |
| generator | 21 | 0 | 10,434 |
| agent | 68 | 7 | 86,985 |
| judge | 61 | 17 | 48,681 |
