import json

from cache.keys import pending_episode_key
from cache.redis_client import get_redis_client


async def append_pending(session_id: str, messages: list[dict]) -> list[dict]:
    """Add newly evicted messages to the temp buffer, return the full buffer."""
    client = get_redis_client()
    key = pending_episode_key(session_id)
    raw = await client.get(key)
    buffer = json.loads(raw) if raw else []
    buffer.extend(messages)
    await client.set(key, json.dumps(buffer))
    return buffer


async def pop_batch(session_id: str, batch_size: int) -> list[dict] | None:
    """If the buffer holds >= batch_size messages, pop+return the oldest
    batch_size of them and write the remainder back. Otherwise return None
    (still accumulating).
    """
    client = get_redis_client()
    key = pending_episode_key(session_id)
    raw = await client.get(key)
    buffer = json.loads(raw) if raw else []
    if len(buffer) < batch_size:
        return None
    batch, remainder = buffer[:batch_size], buffer[batch_size:]
    await client.set(key, json.dumps(remainder))
    return batch
