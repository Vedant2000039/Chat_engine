import logging

from cache.keys import eviction_count_key
from cache.redis_client import get_redis_client
from config import settings
from graph.state import ContextEngineState
from memory.episodic import persist_turn
from memory.working import append_working_memory

logger = logging.getLogger("context_engine.working_memory")


async def working_memory_write(state: ContextEngineState) -> dict:
    session_id = state["session_id"]
    pre_turn_count = len(state.get("working_memory", []))

    user_message_id, assistant_message_id = await persist_turn(
        session_id,
        state.get("user_id"),
        state["message"],
        state["response"],
    )
    await append_working_memory(session_id, "user", state["message"], message_id=user_message_id)
    await append_working_memory(
        session_id, "assistant", state["response"], message_id=assistant_message_id
    )

    # This turn writes 2 messages (user + assistant) — check once, after both,
    # whether that pushed the window over the cap. This is the same check M2's
    # threshold-trigger for episodic summarization will hook into.
    overflow = (pre_turn_count + 2) - settings.working_memory_max_messages
    evicted_messages = []
    if overflow > 0:
        evicted_messages = state.get("working_memory", [])[:overflow]
        client = get_redis_client()
        total_overflows = await client.incr(eviction_count_key(session_id))
        logger.info(
            "working memory overflowed session_id=%s dropped=%d total_overflows=%d",
            session_id,
            overflow,
            total_overflows,
        )

    return {
        "evicted_messages": evicted_messages,
        "last_user_message_id": user_message_id,
        "last_message_id": assistant_message_id,
    }
