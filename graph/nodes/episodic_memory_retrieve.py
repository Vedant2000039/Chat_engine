from config import settings
from graph.state import ContextEngineState
from llm.factory import get_embedding_client
from memory.episodic import retrieve_relevant_episodes


async def episodic_memory_retrieve(state: ContextEngineState) -> dict:
    embedding_client = get_embedding_client()
    query_embedding = await embedding_client.embed(state["message"])
    episodes = await retrieve_relevant_episodes(
        state["session_id"],
        query_embedding,
        top_k=settings.episodic_retrieval_top_k,
        min_similarity=settings.episodic_retrieval_min_similarity,
    )
    return {"retrieved_episodes": episodes}
