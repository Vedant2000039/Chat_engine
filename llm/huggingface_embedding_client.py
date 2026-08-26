from huggingface_hub import AsyncInferenceClient

from config import settings
from llm.base import EmbeddingClient


class HuggingFaceEmbeddingClient(EmbeddingClient):
    def __init__(self):
        self._client = AsyncInferenceClient(api_key=settings.hf_token)

    async def embed(self, text: str) -> list[float]:
        vector = await self._client.feature_extraction(
            text, model=settings.hf_embedding_model
        )
        return vector.tolist() if hasattr(vector, "tolist") else list(vector)
