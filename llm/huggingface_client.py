from huggingface_hub import AsyncInferenceClient

from config import settings
from llm.base import LLMClient


class HuggingFaceClient(LLMClient):
    def __init__(self):
        self._client = AsyncInferenceClient(api_key=settings.hf_token)

    async def generate(self, messages: list[dict]) -> str:
        completion = await self._client.chat.completions.create(
            model=settings.hf_model,
            messages=messages,
        )
        return completion.choices[0].message.content
