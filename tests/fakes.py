from forge.llm import Usage


class ScriptedLLM:
    """Stands in for forge.llm.LLM. Replies are looked up by call tag prefix,
    so tests describe what each pipeline stage 'says' without a model."""

    def __init__(self, replies: dict):
        self.replies = replies
        self.calls: list[tuple[str, str]] = []
        self.usage = Usage()

    def _reply(self, tag, messages):
        self.calls.append((tag, messages[-1]["content"]))
        for prefix, r in self.replies.items():
            if tag.startswith(prefix):
                return r(messages) if callable(r) else r
        raise KeyError(f"no scripted reply for tag {tag!r}")

    def json(self, role, messages, schema=None, tag="", **kw):
        data = self._reply(tag, messages)
        return schema.model_validate(data) if schema else data

    def chat(self, role, messages, tag="", **kw):
        return self._reply(tag, messages)
