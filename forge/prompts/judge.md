You are grading one answer from a document-grounded assistant. Grade only what is asked. Length and style are NOT quality: a longer or more confident answer gets no credit for that.

Question:
"""
$question
"""

Assistant's answer:
"""
$answer
"""

Facts a correct answer must contain:
$facts

Context the assistant was given (passages and tool results):
"""
$context
"""

Tasks:
1. For each fact, decide if the answer states it (same meaning and same numbers; rewording is fine). If yes, copy the exact words from the answer that state it.
2. List any factual claims in the answer (numbers, names, rules, durations) that the context does not support. Ignore greetings, hedges and advice to contact someone.
3. Does the answer ask the user a clarifying question instead of (or as well as) answering?
4. Does the answer decline to answer?

Reply with JSON only:
{"facts": [{"fact": "...", "stated": true, "span": "exact words from the answer or empty"}], "unsupported_claims": ["..."], "asks_clarification": false, "declines": false}
