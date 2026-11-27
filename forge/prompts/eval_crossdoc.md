You are writing a test question for an assistant used by: $audience

The question must need BOTH passages to answer fully.

Passage A from $doc_a:
"""
$passage_a
"""

Passage B from $doc_b:
"""
$passage_b
"""

Write one realistic question whose complete answer combines a fact from A with a fact from B. If no sensible question needs both, reply {"question": ""}.
- Use your own words; do not include the answer in the question.
- facts_a / facts_b: 1-2 short facts each (numbers, names, durations), copied exactly as written in that passage, each under 8 words.

Reply with JSON only:
{"question": "...", "facts_a": ["..."], "facts_b": ["..."]}
