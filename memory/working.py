import json

from cache.keys import working_memory_key
from cache.redis_client import get_redis_client
from config import settings


async def get_working_memory(session_id: str) -> list[dict]:
    client = get_redis_client()
    raw = await client.get(working_memory_key(session_id))
    if not raw:
        return []
    return json.loads(raw)


async def append_working_memory(
    session_id: str, role: str, content: str, message_id: int | None = None
) -> list[dict]:
    client = get_redis_client()
    history = await get_working_memory(session_id)
    history.append({"role": role, "content": content, "message_id": message_id})
    history = history[-settings.working_memory_max_messages :]
    await client.set(working_memory_key(session_id), json.dumps(history))
    return history
