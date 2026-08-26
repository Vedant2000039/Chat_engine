def working_memory_key(session_id: str) -> str:
    return f"working_memory:{session_id}"


def eviction_count_key(session_id: str) -> str:
    return f"working_memory_evictions:{session_id}"


def pending_episode_key(session_id: str) -> str:
    return f"pending_episode_buffer:{session_id}"
