You are fixing ONE section of a system prompt for a document-grounded assistant that runs on a small model. Change only what is needed to fix the failures below. Keep everything that is unrelated to these failures. Short, concrete, imperative instructions work best for small models.

Section to rewrite: $section
Current text:
"""
$current
"""

Other sections (for context only, do not rewrite them):
$others

Failures this change must fix:
$failures

Constraints:
$constraints

Reply with JSON only:
{"text": "the full new text of the $section section", "change": "one sentence: what you changed and why"}
