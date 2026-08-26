import hashlib

from llm.base import EmbeddingClient

_DIM = 384


class MockEmbeddingClient(EmbeddingClient):
    """Deterministic stub so the pipeline is runnable with zero API key.
    Same text always maps to the same vector; has no real semantic meaning.
    """

    async def embed(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        return [(digest[i % len(digest)] / 255.0) * 2 - 1 for i in range(_DIM)]
