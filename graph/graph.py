from langgraph.graph import END, START, StateGraph

from graph.nodes.llm_call import llm_call
from graph.nodes.episodic_memory_retrieve import episodic_memory_retrieve
from graph.nodes.episodic_writer import episodic_writer
from graph.nodes.working_memory_read import working_memory_read
from graph.nodes.working_memory_write import working_memory_write
from graph.state import ContextEngineState


def build_graph():
    graph = StateGraph(ContextEngineState)

    graph.add_node("working_memory_read", working_memory_read)
    graph.add_node("episodic_memory_retrieve", episodic_memory_retrieve)
    graph.add_node("llm_call", llm_call)
    graph.add_node("working_memory_write", working_memory_write)
    graph.add_node("episodic_writer", episodic_writer)

    graph.add_edge(START, "working_memory_read")
    graph.add_edge("working_memory_read", "episodic_memory_retrieve")
    graph.add_edge("episodic_memory_retrieve", "llm_call")
    graph.add_edge("llm_call", "working_memory_write")
    graph.add_conditional_edges(
        "working_memory_write",
        lambda state: "episodic_writer" if state.get("evicted_messages") else END,
        {"episodic_writer": "episodic_writer", END: END},
    )
    graph.add_edge("episodic_writer", END)

    return graph.compile()


context_engine_graph = build_graph()
