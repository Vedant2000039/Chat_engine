from config import settings
from graph.state import ContextEngineState
from llm.factory import get_embedding_client
from memory.episode_buffer import append_pending, pop_batch
from memory.episodic import summarize_batch, write_episode


async def episodic_writer(state: ContextEngineState) -> dict:
    evicted_messages = state.get("evicted_messages", [])
    if not evicted_messages:
        return {}

    session_id = state["session_id"]
    await append_pending(session_id, evicted_messages)
    batch = await pop_batch(session_id, settings.episodic_summary_batch_size)
    if batch is None:
        return {}

    summary = await summarize_batch(batch)
    embedding_client = get_embedding_client()
    embedding = await embedding_client.embed(summary)
    from_id = batch[0].get("message_id")
    to_id = batch[-1].get("message_id")
    await write_episode(session_id, summary, embedding, from_id, to_id)
    return {}
