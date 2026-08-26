import logging
import os

from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")


class Settings:
    postgres_url: str = os.getenv(
        "POSTGRES_URL",
        "postgresql://context_engine:context_engine@localhost:5432/context_engine",
    )
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    llm_provider: str = os.getenv("LLM_PROVIDER", "mock")
    frontend_url: str = os.getenv("FRONTEND_URL", "http://localhost:5173")

    hf_token: str = os.getenv("HF_TOKEN", "")
    hf_model: str = os.getenv("HF_MODEL", "deepseek-ai/DeepSeek-V4-Flash-0731:novita")

    # Working-memory sliding window (messages, not turns — each turn writes 2:
    # user + assistant). Tunable per business use case without a code change;
    # this is a naive count-based cap for now — real token-aware budgeting is
    # M4's budget_manager, and the threshold for episodic compression (M2)
    # will be its own deliberate decision, informed by real usage.
    working_memory_max_messages: int = int(
        os.getenv("WORKING_MEMORY_MAX_MESSAGES", "10")
    )

    # Episodic-memory embeddings: separate provider switch from LLM_PROVIDER
    # since generation and embedding are independent capabilities. "mock"
    # keeps local dev fully offline (deterministic fake vectors).
    embedding_provider: str = os.getenv("EMBEDDING_PROVIDER", "mock")
    hf_embedding_model: str = os.getenv(
        "HF_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
    )

    # How many episodes episodic retrieval may pull into a single prompt, and
    # how similar (cosine) a query must be to an episode before it counts as
    # relevant enough to inject.
    episodic_retrieval_top_k: int = int(os.getenv("EPISODIC_RETRIEVAL_TOP_K", "3"))
    episodic_retrieval_min_similarity: float = float(
        os.getenv("EPISODIC_RETRIEVAL_MIN_SIMILARITY", "0.45")
    )

    # Evicted messages accumulate in a temp buffer rather than being
    # summarized immediately — one episode gets written per 5 turns
    # (10 messages) of evicted content, not one per eviction.
    episodic_summary_batch_size: int = int(
        os.getenv("EPISODIC_SUMMARY_BATCH_SIZE", "6")
    )


settings = Settings()
