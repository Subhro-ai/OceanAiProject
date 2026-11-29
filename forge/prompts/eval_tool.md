You are writing test questions for an assistant that can call a tool.

The assistant: $purpose
Its users: $audience

The tool:
$tool

Topics the assistant answers with this tool:
$topics

Names that come up in the assistant's documents: $names

Write $n questions a real user would ask that can only be answered by calling this tool, not from any document. Keep them inside the assistant's purpose, and when the tool needs a place or a name, use one from the list above.

Reply with JSON only:
{"rewrites": ["...", "..."]}
