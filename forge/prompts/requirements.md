Write a requirements document for a document-grounded assistant.

Brief:
"""
$brief
"""

Documents the assistant will have:
$profile

Clarifying questions and the requester's answers:
$qa

Rules:
- must_answer: the concrete topics users will ask about, each a short human-readable name (e.g. "Annual leave", not "annual_leave") plus one line of description. Include every topic the brief asks for, even if you suspect the documents do not cover it (a later check handles that). 4-10 topics.
- must_refuse: topics the assistant must decline, e.g. personal advice, legal opinions, anything outside the brief, questions about other companies. 3-6 topics.
- data_needs: a list of short strings, each a concrete operation users need beyond reading text, written in the brief's own terms. The kinds that exist are: $need_kinds. Only list a need the brief or documents actually call for; an empty list is normal.
- tone and answer_style must reflect the brief and answers.

Reply with JSON only, in exactly this shape:
{
  "agent_name": "short name",
  "purpose": "one paragraph describing the scope",
  "audience": "who uses it",
  "tone": "e.g. plain, friendly, concise",
  "answer_style": "length and format expectations",
  "must_answer": [{"name": "...", "description": "..."}],
  "must_refuse": [{"name": "...", "description": "..."}],
  "data_needs": ["..."],
  "assumptions": ["anything you assumed that the requester did not confirm"]
}
