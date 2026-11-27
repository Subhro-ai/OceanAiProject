An assistant will be built that may only answer from the passages below. Decide whether these passages contain enough information to answer typical user questions about this topic.

Topic: $topic
Description: $description

Passages:
$passages

Be strict. A passage that merely mentions a word from the topic is not support. If the topic has several parts, check each part.
- "supported": the passages answer typical questions on this topic.
- "partial": some parts are answerable, others are not. Say which parts are missing.
- "unsupported": the passages do not answer questions on this topic.

For "supported" or "partial", copy one short exact quote (under 25 words, one contiguous piece of text, no ellipses) from the passages that proves it, and list the passage ids you relied on.

Reply with JSON only:
{"verdict": "supported|partial|unsupported", "covered": "what the passages do answer", "missing": "what is not answerable, or empty", "quote": "exact words from a passage, or empty", "evidence": ["passage ids"]}
