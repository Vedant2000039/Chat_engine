from llm.base import LLMClient


class MockLLMClient(LLMClient):
    """Deterministic stub so the pipeline is runnable with zero API key.
    Echoes back how much prior context it received, so working-memory
    plumbing is verifiable even without real language understanding.
    """

    async def generate(self, messages: list[dict]) -> str:
        prior_turns = len(messages) - 1
        last_user = messages[-1]["content"] if messages else ""
        return (
            f'[mock LLM] {prior_turns} prior message(s) in context. '
            f'You just said: "{last_user}"'
        )
