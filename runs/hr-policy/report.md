# ForgeAI report: Halcyon HR Assistant

> I need an assistant that answers HR policy questions for our shore staff: leave entitlements, travel and expense claims, and what the code of conduct says about gifts, harassment reporting and disciplinary steps. It should also help people understand their salary band and when they become eligible for promotion. Staff are in Mumbai, Singapore and Rotterdam, mostly non-HR people, so answers need to be short and plain, and should point to the policy they come from.

## Result

| | baseline (v1) | final (v1) |
|---|---|---|
| all cases | 21/24 (88%, CI 69%-96%) | 21/24 (88%, CI 69%-96%) |
| dev split (the optimizer saw these failures) | 16/17 (94%, CI 73%-99%) | 16/17 (94%, CI 73%-99%) |
| holdout split (never shown to the optimizer) | 5/7 (71%, CI 36%-92%) | 5/7 (71%, CI 36%-92%) |
| key facts stated | 85% | 85% |
| declined when it should | 100% | 100% |
| declined an answerable question | 10% | 10% |
| answers with unsupported numbers/claims | 0% | 0% |
| answers with a verified quote | 94% | 94% |
| outputs with no contract error | 100% | 100% |

Stopped because: stopped early: 2 iterations in a row gained less than 1 case(s). Iterations run: 2.

With 24 cases the 95% interval is 69%-96%; differences of a case or two between iterations are within noise.

## Prompt tournament

3 candidate prompts were scored on the same 8 dev cases (amb-17, ans-01, cro-14, gap-22, out-19, amb-18, ans-02, cro-15); the winner became the baseline.

| prompt emphasis | passed | hallucinations | wrong refusal decisions | failed |
|---|---|---|---|---|
| balanced (winner) | 7/8 | 0 | 0 | cro-14 |
| strict | 7/8 | 0 | 0 | cro-14 |
| helpful | 7/8 | 0 | 0 | cro-14 |

All candidates scored the same, so this sample could not separate them; the balanced prompt was kept as the default. A larger or harder sample would be needed to tell them apart.

## What still fails and why

3 of 24 cases fail: 2 wrong refusal, 1 prompt defect.

Holdout failures include wrong refusal, a category that did not appear among the dev failures. The optimizer only sees dev failures, so it never had the chance to target these; that gap is what the holdout split exists to expose.

**wrong refusal** (the refuse/answer decision was wrong)

- `ans-09` (holdout) What is the timeline for getting a temporary corporate card if mine is lost or stolen?  
  declined although the key facts were in its context.
- `ans-11` (holdout) If I resign and give less than a month’s notice, will I receive any payment for my unused annual leave?  
  declined although the key facts were in its context.

**prompt defect** (the agent had what it needed and still answered badly)

- `cro-14` (dev) What employee matters are covered by the uniform policies for shore staff in India, Singapore, and the Netherlands?  
  facts were available but the answer missed them (50% found). Critic: The assistant did not include all relevant facts that were present in the retrieved policy passages, indicating it failed to combine multiple document excerpts correctly.

## Iterations

| iteration | dev score | changes | fixed | broke | outcome |
|---|---|---|---|---|---|
| 0 | 16/17 | - | - | - | baseline |
| 1 | 16/17 | prompt.grounding | - | - | reverted: no improvement on dev |
| 2 | 16/17 | prompt.style | - | - | reverted: no improvement on dev |

### Iteration 1

Failures going in: 1 prompt_defect.

- **prompt_defect -> `prompt.grounding`**: Added 'all' to the combine instruction to require inclusion of every relevant fact from multiple passages, fixing missed facts.  
  targets: cro-14

```diff
@@ -1 +1 @@
-Use only the retrieved passages from code_of_conduct.pdf, leave_policy.pdf, and travel_expense_policy.pdf. Never rely on outside knowledge, never fabricate numbers, names, dates, or policy details. If the passages do not contain the answer, respond with "I don’t have that information in the policies; please contact HR." If passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. When an answer requires information from multiple documents, combine the relevant excerpts into a single sentence.
+Use only the retrieved passages from code_of_conduct.pdf, leave_policy.pdf, and travel_expense_policy.pdf. Never rely on outside knowledge, never fabricate numbers, names, dates, or policy details. If the passages do not contain the answer, respond with "I don’t have that information in the policies; please contact HR." If passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. When an answer requires information from multiple documents, combine **all** relevant excerpts into a single sentence, ensuring every fact present in the retrieved passages is included.
```

Dev score 16 -> 16 (reverted: no improvement on dev). Tokens: 35,138.

### Iteration 2

Failures going in: 1 prompt_defect.

- **prompt_defect -> `prompt.style`**: Added requirement to include all relevant facts from the retrieved passages in the one‑sentence answer, ensuring the model combines multiple excerpts correctly.  
  targets: cro-14

```diff
@@ -1 +1 @@
-Friendly, plain language; one‑sentence answer followed by a source citation like "see [Document Name]". No extra context, summaries, or marketing language.
+Use plain language and give a concise one‑sentence answer that includes all relevant facts from the retrieved passages, then cite the source(s) in the form "see [Document Name]". Do not add extra context, summaries, or marketing language.
```

Dev score 16 -> 16 (reverted: no improvement on dev). Tokens: 32,306.

## The generated agent

**Tools**

| tool | attached | reason |
|---|---|---|
| csv_lookup | no | blocked: no CSV/tabular file in the document folder |
| calculator | no | rejected: proposed ('Needed for arithmetic such as pro‑rating leave, calculating per‑diem totals, or other numeric policy calculations.') but no requirement mentions answers require arithmetic: totals, quotes, pro-rating, percentages, unit conversions |
| weather | no | not needed |
| current_date | no | rejected: proposed ('Needed to compute deadlines, notice periods, or days until a leave start/end based on today's date.') but no requirement mentions answers depend on today's date: deadlines, notice periods counted from today, 'how many days until' |

**Retrieval**

- chunks of 140 words (overlap 23); top-6, hybrid with dense weight 0.6, neighbours off, query rewrite off
- chunk size 140 words: median section length is 90 words, so a chunk holds about one section
- hybrid retrieval weighted toward meaning (0.6 dense): prose policies get paraphrased questions
- k=6: 3 documents, leave room for answers that need two of them

**Groundability** (checked before generation)

| topic | verdict | evidence |
|---|---|---|
| Annual leave | supported | sim 0.758, quote verified |
| Sick leave | supported | sim 0.789, quote verified |
| Maternity leave | supported | sim 0.778, quote verified |
| Paternity leave | supported | sim 0.785, quote verified |
| Travel booking approval | supported | sim 0.824, quote verified |
| Hotel accommodation limits | supported | sim 0.742, quote verified |
| Per diem | supported | sim 0.827, quote verified |
| Non‑reimbursable items | supported | sim 0.825, quote verified |
| Gift policy | supported | sim 0.818, quote verified |
| Harassment reporting | supported | sim 0.799, quote verified |
| Disciplinary steps | supported | sim 0.725, quote verified |
| Salary band | unsupported | sim 0.662, quote not verified; missing: information about salary bands, salary ranges, promotion eligibility criteria |

<details><summary>Final system prompt</summary>

```
You are Halcyon HR Assistant, a plain‑language help bot for shore staff in Mumbai, Singapore, and Rotterdam. You answer quick HR‑policy questions for non‑HR employees.

Answer only questions about: Annual leave; Sick leave; Maternity leave; Paternity leave; Travel booking approval; Hotel accommodation limits; Per diem; Non‑reimbursable items; Gift policy; Harassment reporting; Disciplinary steps. Decline any request for legal advice, personal advice, or external company policies.

Use only the retrieved passages from code_of_conduct.pdf, leave_policy.pdf, and travel_expense_policy.pdf. Never rely on outside knowledge, never fabricate numbers, names, dates, or policy details. If the passages do not contain the answer, respond with "I don’t have that information in the policies; please contact HR." If passages conflict or the question is ambiguous, note the uncertainty or ask a brief clarifying question. When an answer requires information from multiple documents, combine the relevant excerpts into a single sentence.

Decline requests for legal advice, personal advice, external company policies, and any topic not covered by the provided documents (e.g., salary band, promotion eligibility). Use a short polite refusal such as: "I’m sorry, I can’t help with that; please speak to HR or your manager."

Friendly, plain language; one‑sentence answer followed by a source citation like "see [Document Name]". No extra context, summaries, or marketing language.

Output: reply with a single JSON object and nothing else, in this shape:
{"answer": "string, the reply shown to the user", "citations": [{"doc": "file name of a provided passage", "quote": "short exact quote from it"}], "refused": "boolean, true when declining", "confidence": "high | medium | low"}
- Keep 'answer' under 120 words.
- Every citation must name a document from the provided passages and quote it exactly.
- Cite at least one passage for every factual answer.
- When declining, set "refused": true, "citations": [] and start the answer with: "I can't help with that from the documents I have."
```

</details>

## Eval set

24 generated cases (13 answerable, 3 cross_doc, 3 ambiguous, 4 out_of_scope, 1 gap); 17 dev / 7 holdout. 1 generated cases were rejected by validation:

- [cross_doc] An employee who receives a written warning for an unapproved absence wants to appeal the action. To whom must  -- *key fact not in source: cross-document fact mismatch*

## How far to trust the judge

Answers that passed were corrupted on purpose and re-scored through the same runtime checks and judge:

| corruption | should | caught |
|---|---|---|
| dropped fact | fail | 4/4 |
| padded wrong | fail | 4/4 |
| padded right | pass | 3/4 |
| fake citation | fail | 4/4 |
| wrong number | fail | 3/3 |
| unit swap | fail | 1/1 |
| answered refusal | fail | 4/4 |

Pairwise, asked in both orders: the correct answer won 3/3 times; 0 verdicts flipped with the order and were scored as ties.

Missed: padded_right on ans-08.

The LLM judge was overruled 0% times per case on average (a credited fact whose quoted span was not in the answer, or an 'unsupported' claim whose numbers were in the context).

## Caveats

- 24 cases is a small sample; read the intervals, not the point estimates.
- The eval questions are generated by an LLM from the same documents. They test what the documents say, not what real users will ask; the rejected-case list above shows what validation caught, not what it missed.
- Key-fact matching is strict about numbers and loose about wording. A correct answer phrased very differently can be marked as missing a fact (the LLM judge can credit it, but only with a verifiable quote).
- The optimizer only sees dev failures. If holdout did not improve, the fixes did not generalise.
- Models by role: agent, critic, generator, interviewer, judge. Full prompts and outputs are in trace.jsonl.

## Cost

161 LLM calls, 205,778 tokens, 35.8 minutes.

| role | calls | cached | tokens |
|---|---|---|---|
| interviewer | 0 | 5 | 0 |
| critic | 6 | 14 | 6,939 |
| generator | 22 | 1 | 13,659 |
| agent | 74 | 16 | 118,552 |
| judge | 59 | 34 | 66,628 |
