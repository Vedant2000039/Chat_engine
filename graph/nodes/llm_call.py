from graph.state import ContextEngineState
from llm.factory import get_llm_client


async def llm_call(state: ContextEngineState) -> dict:
    client = get_llm_client()
    messages = [
        {
            "role": "system",
            "content": (
                "You are the helpful Context Engine assistant, powered by DeepSeek. "
                "Do not claim to be Gemini, Google, OpenAI, or another model/provider."
            ),
        }
    ]
    for episode in state.get("retrieved_episodes", []):
        messages.append(
            {"role": "system", "content": f"Relevant earlier context:\n{episode}"}
        )
    messages += [
        {"role": m["role"], "content": m["content"]} for m in state.get("working_memory", [])
    ] + [{"role": "user", "content": state["message"]}]
    return {"response": await client.generate(messages)}
