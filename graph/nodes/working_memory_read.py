from graph.state import ContextEngineState
from memory.working import get_working_memory


async def working_memory_read(state: ContextEngineState) -> dict:
    return {"working_memory": await get_working_memory(state["session_id"])}
