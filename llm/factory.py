from config import settings
from llm.base import EmbeddingClient, LLMClient
from llm.huggingface_client import HuggingFaceClient
from llm.huggingface_embedding_client import HuggingFaceEmbeddingClient
from llm.mock_client import MockLLMClient
from llm.mock_embedding_client import MockEmbeddingClient


def get_llm_client() -> LLMClient:
    provider = settings.llm_provider
    if provider == "mock":
        return MockLLMClient()
    if provider == "huggingface":
        return HuggingFaceClient()
    raise ValueError(f"Unknown LLM_PROVIDER: {provider}")


def get_embedding_client() -> EmbeddingClient:
    provider = settings.embedding_provider
    if provider == "mock":
        return MockEmbeddingClient()
    if provider == "huggingface":
        return HuggingFaceEmbeddingClient()
    raise ValueError(f"Unknown EMBEDDING_PROVIDER: {provider}")
