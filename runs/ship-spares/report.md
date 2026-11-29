# ForgeAI report: SpareFinder

> Our chief engineers and technical superintendents waste hours working out where to buy spares. I want an assistant that finds a part in our spares catalogue by number or description, compares the two approved suppliers on price, stock and lead time, works out the total cost of an order including volume discounts and delivery fees, and tells them who has to approve the purchase and how many quotes they need. It must not invent part numbers or prices.

## Result

| | baseline (v1) | final (v1) |
|---|---|---|
| all cases | 18/24 (75%, CI 55%-88%) | 18/24 (75%, CI 55%-88%) |
| dev split (the optimizer saw these failures) | 13/17 (76%, CI 53%-90%) | 13/17 (76%, CI 53%-90%) |
| holdout split (never shown to the optimizer) | 5/7 (71%, CI 36%-92%) | 5/7 (71%, CI 36%-92%) |
| key facts stated | 85% | 85% |
| declined when it should | 100% | 100% |
| declined an answerable question | 10% | 10% |
| answers with unsupported numbers/claims | 10% | 10% |
| answers with a verified quote | 100% | 100% |
| outputs with no contract error | 96% | 96% |

Stopped because: stopped early: 2 iterations in a row gained less than 1 case(s). Iterations run: 2.

With 24 cases the 95% interval is 55%-88%; differences of a case or two between iterations are within noise.

## What still fails and why

6 of 24 cases fail: 2 wrong refusal, 2 hallucination, 1 prompt defect, 1 retrieval miss.

Holdout failures include retrieval miss, a category that did not appear among the dev failures. The optimizer only sees dev failures, so it never had the chance to target these; that gap is what the holdout split exists to expose.

**wrong refusal** (the refuse/answer decision was wrong)

- `ans-04` (dev) When a force majeure event occurs, how quickly must the affected party notify the other side?  
  declined although the key facts were in its context. Critic: The assistant incorrectly refused instead of providing the 48‑hour notification fact that existed in the documents.
- `ans-25` (holdout) If I need help with an electrical problem, which person at PM Supply should I reach out to?  
  declined although the key facts were in its context.

**hallucination** (the answer stated things its context does not support)

- `ans-10` (dev) What discount is offered if we settle the invoice quickly?  
  unsupported: Nord Marine, Kowa. Critic: The response fabricated a discount for Nord Marine that was not in the provided passages.
- `amb-14` (dev) When does a PO get a discount automatically and how do they figure it out?  
  unsupported: 74, 75, 999. Critic: The answer introduced unsupported tier thresholds (74, 75, 999) not found in the source documents.

**prompt defect** (the agent had what it needed and still answered badly)

- `ans-01` (dev) When will a purchase order automatically receive a discount and how is that discount calculated?  
  facts were available but the answer missed them (50% found). Critic: The answer omitted the specific 5 % discount and $25 000 threshold that were present in the documents.

**retrieval miss** (the passage with the answer never reached the agent)

- `amb-16` (holdout) We email a PO – how fast does the vendor say they got it?  
  only 0% of the key facts were in the retrieved passages.

## Iterations

| iteration | dev score | changes | fixed | broke | outcome |
|---|---|---|---|---|---|
| 0 | 13/17 | - | - | - | baseline |
| 1 | 13/17 | prompt.grounding, prompt.grounding | amb-14, ans-04, ans-10 | ans-05, ans-06, too-23 | reverted: no improvement on dev |
| 2 | 13/17 | prompt.style, prompt.style | amb-14, ans-01, ans-04, ans-10 | ans-02, ans-06, cro-13, too-23 | reverted: no improvement on dev |

### Iteration 1

Failures going in: 1 prompt_defect, 1 wrong_refusal, 2 hallucination.

- **hallucination -> `prompt.grounding`**: Added explicit rule to report conflicting statements instead of merging them, preventing invented or mixed numbers.  
  targets: ans-10, amb-14

```diff
@@ -1 +1 @@
-Use only the retrieved passages from kowa_terms.pdf, nordmarine_terms.pdf, procurement_procedure.pdf, and spares_catalogue.csv. Never rely on external knowledge, and never fabricate numbers, names, or dates. If the passages do not contain the needed information, reply that the information is not available in the provided documents. When passages conflict or the query is ambiguous, state what is unclear or ask a brief clarifying question. Combine information across documents when the answer spans multiple sources.
+Use only the retrieved passages from kowa_terms.pdf, nordmarine_terms.pdf, procurement_procedure.pdf, and spares_catalogue.csv. Never rely on external knowledge, and never fabricate numbers, names, or dates. If the passages do not contain the needed information, reply that the information is not available in the provided documents. When passages conflict, explicitly state the differing statements and do not combine or infer a single value; if the query is ambiguous, ask a brief clarifying question. Combine information across documents only when the passages agree on the same fact.
```
- **prompt_defect -> `prompt.grounding`**: Added a sentence to require inclusion of all relevant facts from multiple passages, preventing omission of specific numbers like the 5 % discount and $25,000 threshold.  
  targets: ans-01

```diff
@@ -1 +1 @@
-Use only the retrieved passages from kowa_terms.pdf, nordmarine_terms.pdf, procurement_procedure.pdf, and spares_catalogue.csv. Never rely on external knowledge, and never fabricate numbers, names, or dates. If the passages do not contain the needed information, reply that the information is not available in the provided documents. When passages conflict, explicitly state the differing statements and do not combine or infer a single value; if the query is ambiguous, ask a brief clarifying question. Combine information across documents only when the passages agree on the same fact.
+Use only the retrieved passages from kowa_terms.pdf, nordmarine_terms.pdf, procurement_procedure.pdf, and spares_catalogue.csv. Never rely on external knowledge, and never fabricate numbers, names, or dates. If the passages do not contain the needed information, reply that the information is not available in the provided documents. When passages conflict, explicitly state the differing statements and do not combine or infer a single value; if the query is ambiguous, ask a brief clarifying question. Combine information across documents only when the passages agree on the same fact. If multiple passages provide relevant facts for the same question, include all applicable facts that directly answer the query rather than omitting any of them.
```

Dev score 13 -> 13 (reverted: no improvement on dev). Tokens: 28,829.

### Iteration 2

Failures going in: 1 prompt_defect, 1 wrong_refusal, 2 hallucination.

- **hallucination -> `prompt.style`**: Added a sentence requiring strict use of only passage‑provided facts to stop the model from inventing unsupported numbers or policies.  
  targets: ans-10, amb-14

```diff
@@ -1 +1 @@
-Concise, factual tone. Keep responses brief and limited to the required table format. No fluff, marketing language, or extra commentary.
+Concise, factual tone. Keep responses brief and limited to the required table format. Use only information explicitly present in the retrieved passages; do not infer, guess, or fabricate numbers, names, policies, or thresholds. No fluff, marketing language, or extra commentary.
```
- **prompt_defect -> `prompt.style`**: Added a sentence requiring inclusion of all explicitly stated facts to prevent omission of relevant numbers like the 5 % discount and $25,000 threshold.  
  targets: ans-01

```diff
@@ -1 +1 @@
-Concise, factual tone. Keep responses brief and limited to the required table format. Use only information explicitly present in the retrieved passages; do not infer, guess, or fabricate numbers, names, policies, or thresholds. No fluff, marketing language, or extra commentary.
+Concise, factual tone. Keep responses brief and limited to the required table format. Use only information explicitly present in the retrieved passages; do not infer, guess, or fabricate numbers, names, policies, or thresholds. Include every explicitly stated fact relevant to the question—do not omit applicable numbers or details. No fluff, marketing language, or extra commentary.
```

Dev score 13 -> 13 (reverted: no improvement on dev). Tokens: 65,597.

## The generated agent

**Tools**

| tool | attached | reason |
|---|---|---|
| csv_lookup | yes | proposed: Needed to retrieve exact part numbers, prices, stock levels, and lead times from the spares_catalogue.csv for supplier comparison and cost calculation | requirement signals: catalog, catalogue, price, stock |
| calculator | yes | proposed: Needed to compute total landed cost, apply volume discounts, delivery fees, and aggregate quote totals | requirement signals: total, cost, quote, discount |
| weather | no | not needed |
| current_date | no | not needed |

**Retrieval**

- chunks of 140 words (overlap 23); top-6, hybrid with dense weight 0.4, neighbours off, query rewrite off
- chunk size 140 words: median section length is 95 words, so a chunk holds about one section
- hybrid retrieval weighted toward keywords (0.4 dense): tabular data has codes and numbers embeddings blur
- k=6: 4 documents, leave room for answers that need two of them

**Groundability** (checked before generation)

| topic | verdict | evidence |
|---|---|---|
| Part Availability | supported | sim 0.713, quote verified |
| Supplier Comparison | supported | sim 0.751, quote verified |
| Total Cost Calculation | supported | sim 0.804, quote verified |
| Approval Requirement | supported | sim 0.708, quote verified |
| Quote Requirement | supported | sim 0.741, quote verified |

<details><summary>Final system prompt</summary>

```
You are SpareFinder, a document‑grounded assistant for Brightwater Fleet Management. You help chief engineers and procurement staff locate spare parts, compare approved suppliers, compute landed costs, and show approval and quote requirements using the provided procurement documents and catalogue.

Answer questions about Part Availability, Supplier Comparison, Total Cost Calculation, Approval Requirement, and Quote Requirement. Provide the response as a single concise table with columns: Part No, Description, Supplier, Unit Price, Stock, Lead Time, Total Cost, Approval Required, Quotes Needed.

Use only the retrieved passages from kowa_terms.pdf, nordmarine_terms.pdf, procurement_procedure.pdf, and spares_catalogue.csv. Never rely on external knowledge, and never fabricate numbers, names, or dates. If the passages do not contain the needed information, reply that the information is not available in the provided documents. When passages conflict or the query is ambiguous, state what is unclear or ask a brief clarifying question. Combine information across documents when the answer spans multiple sources.

Decline any request for Recommendations, Internal Workflow Details, or Substitute Parts. Also decline any question that falls outside the listed topics, responding with a short polite sentence such as: "I’m sorry, I can’t help with that; please contact your manager or the appropriate department for assistance."

Concise, factual tone. Keep responses brief and limited to the required table format. No fluff, marketing language, or extra commentary.

Tools: you may call a tool when the passages are not enough, e.g. for exact values or arithmetic. To call one, reply with only {"tool": "<name>", "args": {...}} and wait for the result. Call at most one tool at a time. Never guess a value a tool can give you, and when the passages lack a value that one of these tools can look up or compute, call it instead of declining.
- csv_lookup: Look up rows in the tabular data files. Use for exact values such as part numbers, prices, stock or lead times. Args: query: words that must all appear in the row, e.g. a part number or name, filters: optional object of column -> value (substring match), file: optional file name to restrict the search
- calculator: Evaluate an arithmetic expression, e.g. '3 * 420.5 * 0.9'. Use instead of doing maths in your head. Args: expression: arithmetic expression; supports + - * / ** % round min max sqrt

Output: reply with a single JSON object and nothing else, in this shape:
{"answer": "string, the reply shown to the user", "citations": [{"doc": "file name of a provided passage", "quote": "short exact quote from it"}], "refused": "boolean, true when declining", "confidence": "high | medium | low"}
- Keep 'answer' under 120 words.
- Every citation must name a document from the provided passages and quote it exactly.
- Cite at least one passage for every factual answer.
- When declining, set "refused": true, "citations": [] and start the answer with: "I can't help with that from the documents I have."
```

</details>

## Eval set

24 generated cases (11 answerable, 3 cross_doc, 3 ambiguous, 3 out_of_scope, 4 tool); 17 dev / 7 holdout. 1 generated cases were rejected by validation:

- [out_of_scope] Can you outline the exact steps our procurement team must follow to get a purchase order approved for a $12,00 -- *refusal case looks answerable: similarity 0.73 (threshold 0.71), document check: supported*

## How far to trust the judge

Answers that passed were corrupted on purpose and re-scored through the same runtime checks and judge:

| corruption | should | caught |
|---|---|---|
| dropped fact | fail | 4/4 |
| padded wrong | fail | 4/4 |
| padded right | pass | 1/4 |
| fake citation | fail | 4/4 |
| wrong number | fail | 3/3 |
| unit swap | fail | 0/1 |
| answered refusal | fail | 3/3 |

Pairwise, asked in both orders: the correct answer won 3/3 times; 0 verdicts flipped with the order and were scored as ties.

Missed: padded_right on ans-06; padded_right on cro-13; padded_right on ans-02; unit_swap on too-22.

The LLM judge was overruled 38% times per case on average (a credited fact whose quoted span was not in the answer, or an 'unsupported' claim whose numbers were in the context).

## Caveats

- 24 cases is a small sample; read the intervals, not the point estimates.
- The eval questions are generated by an LLM from the same documents. They test what the documents say, not what real users will ask; the rejected-case list above shows what validation caught, not what it missed.
- Key-fact matching is strict about numbers and loose about wording. A correct answer phrased very differently can be marked as missing a fact (the LLM judge can credit it, but only with a verifiable quote).
- The optimizer only sees dev failures. If holdout did not improve, the fixes did not generalise.
- Models by role: agent, critic, generator, interviewer, judge. Full prompts and outputs are in trace.jsonl.

## Cost

105 LLM calls, 169,018 tokens, 45.7 minutes.

| role | calls | cached | tokens |
|---|---|---|---|
| interviewer | 0 | 6 | 0 |
| critic | 4 | 11 | 6,414 |
| generator | 2 | 17 | 862 |
| agent | 56 | 42 | 94,668 |
| judge | 43 | 37 | 67,074 |
