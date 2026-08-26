from typing import TypedDict


class ContextEngineState(TypedDict, total=False):
    session_id: str
    user_id: str | None
    message: str
    working_memory: list[dict]
    response: str
    retrieved_episodes: list[str]
    evicted_messages: list[dict]
    last_user_message_id: int
    last_message_id: int
