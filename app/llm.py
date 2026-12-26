from langchain.chat_models import init_chat_model


class LLM:
    """Multi-provider model with ordered fallback."""

    def __init__(self, spec: str):
        self.models = [init_chat_model(m.strip(), temperature=0.2, timeout=60, max_retries=2)
                       for m in spec.split(",")]

    def ask(self, system: str, user: str, schema):
        first, *rest = [m.with_structured_output(schema) for m in self.models]
        chain = first.with_fallbacks(rest) if rest else first
        return chain.invoke([("system", system), ("human", user)])
