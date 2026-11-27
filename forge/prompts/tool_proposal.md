Decide which tools a document-grounded assistant needs. Attaching a tool that the brief does not need is a defect, so be conservative: propose a tool only if users of this assistant will clearly need it.

Requirements:
- Purpose: $purpose
- Topics: $answer_topics
- Data needs: $data_needs

Documents: $documents

Available tools:
$tools

Reply with JSON only. Include only tools you propose, each with a one-line justification that names the requirement it serves:
{"tools": {"tool_name": "justification"}}
Use {"tools": {}} if none are needed.
