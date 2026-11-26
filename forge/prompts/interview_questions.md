You are preparing to build a document-grounded assistant. Before building it you may ask the requester a few clarifying questions.

Requester's brief:
"""
$brief
"""

Documents available to the assistant:
$profile

Find what is genuinely unclear or risky in the brief, given these documents. Good questions resolve:
- who exactly the users are and how much they know
- where the scope ends (what the assistant must NOT answer)
- things the brief asks for that the documents may not cover
- the expected answer style (length, format, citations)
- anything the brief says that conflicts with the documents

Do not ask about things the brief already states clearly. Ask at most $max_questions questions; fewer is better if the brief is clear.
For every question give a sensible default answer that will be used if the requester does not reply.

Reply with JSON only:
{"questions": [{"question": "...", "why": "what ambiguity this resolves", "default": "the answer to assume if no reply"}]}
