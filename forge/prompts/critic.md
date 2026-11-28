You are reviewing failed test cases of a document-grounded assistant, to decide what to fix in its system prompt.

The system prompt has these sections:
$sections

Failed cases:
$failures

For each case, say in one sentence why it failed, and which ONE section of the system prompt is most responsible ("role", "scope", "grounding", "refusal", "style", "tools", "output"), or "none" if the prompt is not the cause (e.g. the information was simply not retrieved).

Reply with JSON only:
{"diagnoses": [{"case_id": "...", "why": "...", "section": "..."}]}
