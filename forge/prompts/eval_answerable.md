You are writing test questions for an assistant used by: $audience

Passage from $doc_id:
"""
$passage
"""

Questions already written about this passage (ask about a different fact):
$avoid

Write one realistic question this user would ask that the passage answers. Requirements:
- Phrase it the way a real user would, in your own words. Do not copy sentences from the passage.
- The question must not contain the answer.
- key_facts: 1-3 short facts (a number, an amount, a name, a duration) that any correct answer must contain. Copy each one exactly as it is written in the passage, keep each under 8 words.

Reply with JSON only:
{"question": "...", "key_facts": ["..."]}
