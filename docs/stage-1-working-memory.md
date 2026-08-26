# Stage 1 — Working Memory

## What this stage does

Gives the bot turn-to-turn coherence within a single conversation. Without it, every message would be answered in isolation — "how would I invalidate it?" would mean nothing, because the bot wouldn't know "it" refers to something said two messages ago. This is the simplest form of context engineering: a sliding window of recent turns, kept in Redis, replayed into every LLM call.

This is the foundation the rest of the context engine builds on. Episodic memory (Stage 2) exists specifically to compress what falls out of this window instead of losing it; everything after that (semantic memory, budgeting, guardrails) adds more tiers on top of the same pattern established here.

## Where it fits in the overall pipeline

The full context engine is a 15-node LangGraph pipeline (see the project plan). Stage 1 implements the first 3 of those nodes only:

```
START → working_memory_read → llm_call → working_memory_write → END
```

Everything else (episodic/semantic reads, reranking, budgeting, guardrails, feedback) is unbuilt — later stages insert more nodes into this same graph, they don't replace it.

## Request lifecycle

For a single `POST /context/chat` call with `{session_id, user_id, message}`:

1. **`api/routes/chat.py`** receives the request, invokes the compiled graph with `{session_id, user_id, message}` as the initial state.
2. **`working_memory_read`** node reads `working_memory:{session_id}` from Redis — the prior turns of *this* conversation — and puts them in `state["working_memory"]`.
3. **`llm_call`** node builds the full message list (`working_memory` + the new message), passes it to whichever `LLMClient` is configured, and puts the reply in `state["response"]`.
4. **`working_memory_write`** node appends the new user message and the assistant's reply to Redis (2 writes), trims to the configured cap if over, and returns.
5. The route returns `{"response": ...}` to the caller.

## What a "turn" means, and how "prior message(s)" is counted

A **turn** is one round trip: you send a message, the bot replies. A turn is always exactly **2 stored messages** — 1 `user` entry and 1 `assistant` entry — never 1.

The mock LLM's `"N prior message(s) in context"` text (`llm/mock_client.py`) is counting **messages already in Redis before this turn started**, not turns and not "how many times you've typed something." The actual computation, in `graph/nodes/llm_call.py`:

```python
messages = state.get("working_memory", []) + [{"role": "user", "content": state["message"]}]
```

`working_memory` here is whatever `working_memory_read` fetched from Redis — i.e. everything from *previous* turns. The new message being sent right now is appended on top of that, then `mock_client.py` computes `len(messages) - 1`, which subtracts off that just-appended current message — leaving exactly the count of messages that existed *before* this turn.

Walking through a fresh session:

| Turn | You send | Working memory read (before this turn) | Reported "prior message(s)" | Working memory after write |
|---|---|---|---|---|
| 1 | "hello" | 0 | 0 | 2 |
| 2 | "hi" | 2 | 2 | 4 |
| 3 | "how are you" | 4 | 4 | 6 |
| 4 | "hello" | 6 | 6 | 8 |
| 5 | "hey" | 8 | 8 | 10 (cap reached) |
| 6 | anything | 10 | 10 | 10 (oldest turn evicted) |

So the count climbs by 2 per turn — not 1 — because each turn you complete adds 2 messages (yours + the bot's) to what the *next* turn will see as "prior." Once `WORKING_MEMORY_MAX_MESSAGES` is reached, it holds steady instead of climbing further, since the window is now sliding (oldest turn drops off as the newest one is added).

This is a different count from the **eviction counter** described below, which counts *turns that caused an overflow*, not messages — see the next section for why those two are deliberately not the same number.

## File-by-file reference

### Infra / config

| File | Purpose |
|---|---|
| `docker-compose.yml` | Runs Postgres+pgvector, Redis, and RedisInsight as containers. Postgres/pgvector aren't used yet (that starts Stage 2/3) but are provisioned now per the plan. |
| `requirements.txt` | Python deps: fastapi, uvicorn, langgraph, redis, asyncpg, pgvector, python-dotenv, pydantic. |
| `config.py` | Single source of all env-driven settings (`settings` object). Also where `logging.basicConfig` is set up, so `logger.info(...)` calls anywhere in the app actually print. |
| `.env.example` | Documents every env var; copy to `.env` to override defaults. |

### API layer

| File | Purpose |
|---|---|
| `api/main.py` | FastAPI app entrypoint. CORS restricted to `settings.frontend_url`. Mounts `/health` and the chat router. |
| `api/routes/chat.py` | `POST /context/chat`. Pydantic request/response models; invokes the compiled graph and returns its `response` field. |

### LLM abstraction

| File | Purpose |
|---|---|
| `llm/base.py` | `LLMClient` abstract interface — one method, `generate(messages) -> str`. Nothing else in the codebase talks to a vendor SDK directly. |
| `llm/mock_client.py` | Default implementation. Doesn't call any real model — reports how many prior messages it received and echoes the latest one. Exists so the whole pipeline is runnable with zero API key. **Real language understanding (pronoun resolution, actual reasoning) does not work with this client** — it's a plumbing stand-in, not a placeholder for quality. |
| `llm/factory.py` | Reads `settings.llm_provider` (env var `LLM_PROVIDER`, currently `"mock"`) and returns the matching client. Single switch point for adding a real provider later. |

### Cache layer

| File | Purpose |
|---|---|
| `cache/redis_client.py` | Opens one Redis connection (singleton) and hands it out on request, rather than reconnecting per call. |
| `cache/keys.py` | Centralizes Redis key naming: `working_memory_key(session_id)` → `working_memory:{session_id}`; `eviction_count_key(session_id)` → `working_memory_evictions:{session_id}`. All key formats live here so nothing constructs a key ad hoc elsewhere. |

### Memory layer

| File | Purpose |
|---|---|
| `memory/working.py` | `get_working_memory(session_id)` — reads and JSON-decodes the Redis blob (`[]` if none exists yet). `append_working_memory(session_id, role, content)` — appends one message, trims to `settings.working_memory_max_messages`, writes back. This function does **not** know or care whether trimming happened — that check lives one layer up (see below). |

### Graph layer

| File | Purpose |
|---|---|
| `graph/state.py` | `ContextEngineState` (TypedDict) — the shared state every node reads/writes: `session_id`, `user_id`, `message`, `working_memory`, `response`. |
| `graph/nodes/working_memory_read.py` | Reads Redis for this session, sets `state["working_memory"]`. |
| `graph/nodes/llm_call.py` | Combines `working_memory` + the new message, calls the configured `LLMClient`, sets `state["response"]`. |
| `graph/nodes/working_memory_write.py` | Writes both messages of the turn to Redis via `append_working_memory` (called twice — once per message). Also detects window overflow **once per turn** (see "Eviction tracking" below) and logs/counts it. |
| `graph/graph.py` | Builds and compiles the `StateGraph`: registers the 3 nodes above, wires `START → working_memory_read → llm_call → working_memory_write → END`. `context_engine_graph` is the compiled, ready-to-invoke object the API route calls. |

### Frontend (minimal test UI, not the original Delphi clone)

A separate decision was made mid-build: rather than wiring the previously-cloned Delphi frontend (`d:\Delphi`), a minimal purpose-built React (Vite) chat UI lives in `frontend/` inside this repo, just enough to demo/verify each stage.

| File | Purpose |
|---|---|
| `frontend/src/App.jsx` | The entire UI: message list, input box, a debug bar showing the current `user_id`/`session_id`, and a "New chat" button. Generates and persists both IDs in `localStorage` (`context_engine_user_id`, `context_engine_session_id`) so a page refresh does **not** lose the conversation — `user_id` never changes; "New chat" only rotates `session_id`. |
| `frontend/vite.config.js` | Dev server pinned to port 5173 (`strictPort: true`). |

## Redis key schema

| Key | Type | Written by | Meaning |
|---|---|---|---|
| `working_memory:{session_id}` | string (JSON array) | `memory/working.py` | The actual sliding-window conversation content: `[{"role": "user"\|"assistant", "content": str}, ...]`, capped at `WORKING_MEMORY_MAX_MESSAGES` entries. |
| `working_memory_evictions:{session_id}` | string (integer, via `INCR`) | `graph/nodes/working_memory_write.py` | How many **turns** have caused the window to overflow for this session. Only created on the first overflow — absent means it's never overflowed. |

Both are namespaced per `session_id` — memory never leaks across sessions.

## Config / environment variables

| Var | Default | Used for |
|---|---|---|
| `REDIS_URL` | `redis://localhost:6379/0` | Working memory storage |
| `POSTGRES_URL` | `postgresql://context_engine:context_engine@localhost:5432/context_engine` | Not used yet — provisioned for Stage 2/3 |
| `LLM_PROVIDER` | `mock` | Selects the `LLMClient` implementation |
| `FRONTEND_URL` | `http://localhost:5173` | CORS allow-origin |
| `WORKING_MEMORY_MAX_MESSAGES` | `10` | Sliding-window cap, in **messages** (5 user+assistant pairs), not tokens |

## Why the eviction check lives where it does

`append_working_memory` deliberately does **not** track or log overflow — it only knows about one message at a time, so it can't tell whether an overflow happened because of the user's message, the assistant's reply, or both. Since one turn always writes exactly 2 messages, checking inside that function would double-count every overflowing turn (this was tried, then corrected).

Instead, `working_memory_write` — which already knows the pre-turn message count from `state["working_memory"]` (read earlier in the same graph run) — checks once, after both messages are written:

```python
overflow = (pre_turn_count + 2) - settings.working_memory_max_messages
if overflow > 0:
    ...increment + log...
```

This is deliberate groundwork, not just a counting fix: **this is the exact spot Stage 2's threshold-trigger conditional edge will hook into** ("if working memory hasn't hit its eviction limit yet, skip episodic summarization entirely that turn"). Building the per-turn check here now means Stage 2 extends this node rather than reworking it.

## Known limitations (deliberate, not bugs)

- **Mock LLM has no real language understanding.** It cannot resolve pronouns, summarize, or reason — it only proves the pipeline correctly assembles and passes context. Swapping in a real provider is required starting Stage 2 (see `llm/factory.py`).
- **`WORKING_MEMORY_MAX_MESSAGES` is a message-count cap, not a token budget.** Real token-aware trimming across multiple memory tiers is Stage 4's `budget_manager`.
- **Nothing is durable yet.** Postgres is provisioned but unused — if Redis is lost (crash, TTL, restart), the conversation is gone. Stage 8 (rehydration) is what fixes this, once Stage 2 gives Postgres something to rehydrate from.
