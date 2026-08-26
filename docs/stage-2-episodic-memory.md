# Stage 2 — Episodic Memory

## What this stage does

Gives the bot continuity beyond the working-memory window. Stage 1's Redis window is small and strictly recent — anything older than `WORKING_MEMORY_MAX_MESSAGES` is gone. Stage 2 catches what falls out of that window, compresses it, and makes it recallable again: when the user asks about something from earlier in the conversation, the bot can answer correctly even though the raw messages are no longer in working memory and are **never read back from Postgres** to answer the question.

The mechanism is retrieval, not replay: evicted turns get batched, summarized, and embedded as standalone "episodes." On every new turn, the incoming message is embedded and compared against stored episodes; only the ones that clear a similarity threshold get spliced into the prompt alongside working memory. Most turns retrieve nothing and cost nothing extra — episodic context is opt-in per turn, not a permanent tax on every prompt.

## Where it fits in the overall pipeline

Stage 1 was 3 nodes. Stage 2 adds 2 more:

```
START → working_memory_read → episodic_memory_retrieve → llm_call → working_memory_write → (episodic_writer if evicted) → END
```

`episodic_memory_retrieve` runs before `llm_call` (it needs to inject context into the prompt). `episodic_writer` runs conditionally after `working_memory_write`, only on turns where eviction actually happened — most turns skip it entirely.

## Request lifecycle

For a single `POST /context/chat` call, once past Stage 1's `working_memory_read`:

1. **`episodic_memory_retrieve`** embeds the incoming message, calls `retrieve_relevant_episodes(session_id, query_embedding, top_k, min_similarity)`, and sets `state["retrieved_episodes"]` — usually `[]`.
2. **`llm_call`** builds the prompt as: system message → one system message per retrieved episode (if any) → raw working memory (projected to `role`/`content` only) → the new user message.
3. **`working_memory_write`** (unchanged from Stage 1) persists the turn, appends to Redis (now carrying `message_id` on each entry), and computes `evicted_messages` if the window overflowed.
4. **`episodic_writer`** (only if `evicted_messages` is non-empty) pushes those messages into a temp Redis buffer, then checks whether the buffer has reached `EPISODIC_SUMMARY_BATCH_SIZE`. If not, it does nothing this turn. If it has, it pops the oldest batch, summarizes it standalone, embeds the summary, and writes one row to `episodic_summaries`.

## Key design shift: batched, standalone episodes — not a folded rolling summary

The first version of this stage (since replaced) worked differently and had two real problems, both fixed by the current design:

**Problem 1 — folding lost old detail.** The original `summarize()` took the *existing* summary plus newly evicted messages and asked the LLM to produce one *updated* summary, capped at 100 words, every eviction. Detail from early in the conversation had to compete for space with everything summarized after it, and lost that competition over time — a fact from turn 2 would get silently squeezed out by turn 30.

**Fix:** each eviction batch is summarized **once, standalone**, via `summarize_batch()` (`memory/episodic.py`) — no prior summary is ever fed back in. Every episode is a permanent, independent row. Nothing ever gets re-compressed.

**Problem 2 — one episode per eviction was too granular, and always-inject was wasteful.** Once working memory is at cap, *every single turn* evicts something (2 messages, the sliding window's oldest turn). Summarizing on every eviction meant a new episode every turn — very fine-grained, and (in the version before that) the single latest summary was unconditionally injected into every prompt regardless of relevance.

**Fix, two parts:**
- **Batching**: evicted messages accumulate in a Redis staging buffer (`memory/episode_buffer.py`, key `pending_episode_buffer:{session_id}`) rather than being summarized immediately. Only once the buffer reaches `EPISODIC_SUMMARY_BATCH_SIZE` messages does it get popped and summarized as one episode; any remainder stays for the next round. Default batch size is 6 (3 whole turns) — deliberately a multiple of 2 so a batch never splits a user question from its own answer across two episodes.
- **Retrieval instead of always-inject**: `episodic_memory_retrieve` embeds the current query and only pulls in episodes whose cosine similarity clears `EPISODIC_RETRIEVAL_MIN_SIMILARITY`. An irrelevant question retrieves nothing; the prompt costs exactly what plain working memory costs.

### Why the similarity threshold is 0.45, not something higher

Cosine similarity between a **question** and its matching **declarative answer** is not close to 1.0, even when the answer is exactly correct — a question ("what was the codename?") and its answer ("the codename is Falcon...") are different speech acts that only partially overlap in meaning. Measured against the real embedding model in use (`sentence-transformers/all-MiniLM-L6-v2`), a genuinely relevant question/episode pair scored **0.67**, while an unrelated pair scored **0.12**. The threshold was set empirically at 0.45 — comfortably inside that gap — rather than picked from a "feels right" number; 0.75 (the original guess) filtered out real matches. See `LEARNING_LOG.md` for the full writeup of this — it's a general property of sentence-embedding models, not a bug in this codebase.

## File-by-file reference

### Config

| File | Purpose |
|---|---|
| `config.py` | Adds `embedding_provider`, `hf_embedding_model`, `episodic_retrieval_top_k`, `episodic_retrieval_min_similarity`, `episodic_summary_batch_size` — same `os.getenv` class-attribute pattern as Stage 1's settings. |

### LLM / embedding abstraction

| File | Purpose |
|---|---|
| `llm/base.py` | Adds `EmbeddingClient` ABC (`embed(text) -> list[float]`) alongside Stage 1's `LLMClient`. Embedding is a separate capability from generation — a session can mix providers (e.g. real HF generation, mock embeddings) independently. |
| `llm/mock_embedding_client.py` | Deterministic hash-seeded fake vector (384-dim). Same text always maps to the same vector; **has no real semantic meaning** — proves the pipeline runs, doesn't prove retrieval quality. |
| `llm/huggingface_embedding_client.py` | Real embeddings via `AsyncInferenceClient.feature_extraction()`. Requires `numpy` (a runtime dependency of `huggingface_hub`'s embedding path, not obvious from imports — added to `requirements.txt`). |
| `llm/factory.py` | Adds `get_embedding_client()` next to `get_llm_client()`, same provider-switch pattern keyed off `EMBEDDING_PROVIDER`. |

### Database layer

| File | Purpose |
|---|---|
| `db/schema.sql` | Adds `CREATE EXTENSION IF NOT EXISTS vector;` and, via idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, `embedding vector(384)` and `covers_from_message_id` on `episodic_summaries`. |
| `db/connection.py` | Registers pgvector's type adapter (`register_vector_async`) on the connection pool via the `configure` callback, so Python `list[float]` maps to/from Postgres `vector`. Handles a real cold-start ordering problem: the `vector` type doesn't exist until `schema.sql` runs, which happens *after* the pool opens its first connection — so `configure` swallows the failure on that first attempt, and `initialize_database()` explicitly re-registers on its own connection right after the extension is created. |

### Memory layer

| File | Purpose |
|---|---|
| `memory/working.py` | `append_working_memory` gains a `message_id` parameter — each Redis entry is now `{"role", "content", "message_id"}` instead of just `{"role", "content"}`. This makes episode ID-ranges free later, instead of needing to be reconstructed. |
| `memory/episode_buffer.py` | New. `append_pending(session_id, messages)` adds newly evicted messages to the Redis staging buffer. `pop_batch(session_id, batch_size)` returns and removes the oldest `batch_size` messages once the buffer is large enough, or `None` if still accumulating. |
| `memory/episodic.py` | `summarize_batch(turns)` replaces the old fold-based `summarize()`. `write_episode(session_id, summary_text, embedding, from_id, to_id)` replaces `write_summary()` — now stores an embedding (wrapped as `pgvector.Vector`, required for psycopg to serialize it as `vector` rather than a plain Postgres array) and the ID range. `retrieve_relevant_episodes(session_id, query_embedding, top_k, min_similarity)` replaces `get_latest_summary()` — a pgvector `<=>` cosine-distance query, scoped to the session, converted to similarity (`1 - distance`) and threshold-filtered. `get_evicted_message_id()` (the old fragile `OFFSET`-based ID lookup) is gone entirely, superseded by carrying `message_id` through working memory. |

### Graph layer

| File | Purpose |
|---|---|
| `graph/state.py` | `episodic_summary: str \| None` → `retrieved_episodes: list[str]`. |
| `graph/nodes/episodic_memory_retrieve.py` | New, replaces `episodic_memory_read.py`. Embeds the query, retrieves relevant episodes, returns `[]` most turns. |
| `graph/nodes/episodic_writer.py` | Pushes evicted messages into the pending buffer; only summarizes+embeds+writes when a full batch is available. Returns `{}` when still accumulating — nothing else in state changes. |
| `graph/nodes/llm_call.py` | Loops over `retrieved_episodes`, emitting one system message per episode ahead of raw working memory. Projects working-memory entries down to `{"role", "content"}` before sending to the LLM client — `message_id` is for internal bookkeeping only, never sent to the model. |
| `graph/nodes/working_memory_write.py` | Passes `message_id` (from `persist_turn`'s return values) into `append_working_memory` for both the user and assistant message. |
| `graph/graph.py` | Registers `episodic_memory_retrieve` and `episodic_writer`, wires the updated edge list above. |

## Redis key schema (additions)

| Key | Type | Written by | Meaning |
|---|---|---|---|
| `pending_episode_buffer:{session_id}` | string (JSON array) | `memory/episode_buffer.py` | Evicted messages waiting to reach `EPISODIC_SUMMARY_BATCH_SIZE` before being summarized. Cleared (down to any remainder) each time a batch is popped. Namespaced per session, same as everything else. |

`working_memory:{session_id}` entries now include `message_id` alongside `role`/`content` (see Stage 1's schema table for the base format).

## Postgres schema (additions to `episodic_summaries`)

| Column | Type | Meaning |
|---|---|---|
| `embedding` | `vector(384)` | The episode's embedding, used for `<=>` similarity search. `NULL` on rows written before this stage (they're simply unreachable by retrieval — no backfill). |
| `covers_from_message_id` | `BIGINT` | First message ID in the batch this episode summarizes. |
| `covers_up_to_message_id` | `BIGINT` | Last message ID in the batch (pre-existing column, previously computed via a fragile `OFFSET` query — now trivial since `message_id` is carried through). |

## Config / environment variables (additions)

| Var | Default | Used for |
|---|---|---|
| `EMBEDDING_PROVIDER` | `mock` | Selects the `EmbeddingClient` implementation — independent of `LLM_PROVIDER` |
| `HF_EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Model used when `EMBEDDING_PROVIDER=huggingface` |
| `EPISODIC_RETRIEVAL_TOP_K` | `3` | Max episodes retrieval may pull into one prompt |
| `EPISODIC_RETRIEVAL_MIN_SIMILARITY` | `0.45` | Cosine similarity floor for an episode to count as relevant (see the deep-dive above for why 0.45, not a "rounder" number) |
| `EPISODIC_SUMMARY_BATCH_SIZE` | `6` | Evicted messages accumulated before one episode gets written (3 turns' worth, at 2 messages/turn) |

## Known limitations (deliberate, not bugs)

- **Mock embeddings have no real semantic meaning.** `EMBEDDING_PROVIDER=mock` proves the pipeline runs end-to-end without a Hugging Face token, but retrieval *quality* can only be evaluated with `EMBEDDING_PROVIDER=huggingface`.
- **Episodic memory is strictly per-session.** `retrieve_relevant_episodes` always filters `WHERE session_id = %s` — nothing persists across a "New chat." A user-level long-term memory that survives across sessions (sketched as `semantic_facts` in the original prototype spec) is a distinct, unbuilt feature, not an extension of this one.
- **No ANN index on `embedding` yet.** Retrieval does an exact `<=>` scan per session, which is fine at prototype scale. An `ivfflat`/`hnsw` index is a later optimization once episode counts per session get large.
- **The 0.45 threshold is calibrated against one embedding model and a handful of real examples, not a large evaluation set.** It's a reasonable empirical starting point, not a tuned constant — expect to revisit it as real usage accumulates.
- **No automated tests.** Everything in this stage was verified via live manual testing (real Postgres/Redis/HF calls), not unit tests — deliberate for now, since the design was still moving during this build; see the project's recommended-next-work notes for when to revisit.
