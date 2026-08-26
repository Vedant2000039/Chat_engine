# Context Engineering Prototype — Project Spec

## Purpose

A standalone portfolio project (independent of any other work) whose sole goal is to
demonstrate the full set of context engineering concepts for LLM-powered chatbots in a
working, demoable system. The domain/content of the chatbot is intentionally low-stakes —
focus is on the plumbing, not the subject matter.

## Stack

- **FastAPI** — API layer, session endpoints, streaming chat responses (SSE)
- **LangGraph** — orchestration layer; each pipeline stage is an explicit graph node with
  conditional edges (not hidden inside opaque chains)
- **PostgreSQL** — durable storage: messages, episodic summaries, semantic facts, feedback log
- **pgvector** — Postgres extension for embedding storage + cosine similarity search on
  semantic facts
- **Redis** — cache layer (episodic summary cache, retrieval result cache) and working-memory
  session store (fast last-N-turns read/write without hitting Postgres every turn)

## Core Principle

An LLM is stateless between calls. "Memory" is not inside the model — it lives in external
storage and is reassembled into the prompt/context on every call. A context engine is the
system that decides **what** goes into that context, **how fresh** it needs to be, and
**how much** of the token budget it's worth, before anything reaches the LLM.

---

## Memory Tiers (by purpose)

| Tier | Purpose | Storage | Read trigger | Write trigger |
|---|---|---|---|---|
| **Working memory** | Turn-to-turn coherence within the current conversation | Redis (session-keyed) | Every turn | Every turn |
| **Episodic memory** | Remember *this conversation's* history once too long to keep raw | Postgres (`episodic_summaries`) + Redis cache | When working memory exceeds budget | Threshold-triggered (token count / turn count), **incremental** — summarize existing summary + only new turns since last summarization, not the whole history |
| **Semantic memory** | Facts about the user/domain that persist *across* conversations | Postgres + pgvector (`semantic_facts`) + Redis cache for hot retrieval results | Every turn (similarity search, top-k) | After extraction step post-turn/post-conversation, with dedupe against existing facts |
| **Procedural memory** *(stretch goal)* | Learned adjustments to the bot's own behavior (tone, format preferences) | Folded into system prompt / preferences table | On session start | On explicit feedback signal |
| **Retrieval/grounding memory** *(optional, if RAG is added)* | External knowledge unrelated to conversation history | Separate vector index from user memory | Per query | On document ingestion |

For a minimal-but-real first build: **working + episodic + semantic** only. Procedural and
grounding memory are later additions.

---

## Pipeline (LangGraph State Graph)

```
input_guardrail
  → context_assembler (fans out to memory reads, budget-managed)
      ├─ working_memory_read      (Redis)
      ├─ episodic_memory_read     (Redis cache → Postgres fallback)
      └─ semantic_memory_read     (Redis cache → pgvector fallback)
  → rerank                        (relevance + recency re-weighting)
  → prompt_formatter               (labeled/structured context blocks)
  → scratchpad_reasoning           (ephemeral planning, not persisted)
  → llm_call
  → output_guardrail                (conditional edge: loop back to llm_call with
                                      correction instruction if flagged, else continue)
  → memory_writer
      ├─ episodic_writer           (incremental re-summarization)
      └─ semantic_writer           (embed + dedupe + clash/supersede check)
  → feedback_logger                (use_count / last_used_at updates)
```

Conditional edges to implement:
- **Output guardrail failure** → route back to `llm_call` with a correction instruction,
  instead of hard-failing.
- **Episodic threshold met** → route to `episodic_writer`; otherwise skip straight to raw
  turn storage in `working_memory`.

---

## Postgres Schema (initial)

- **`sessions`** — `id`, `user_id`, `created_at`
- **`messages`** — `id`, `session_id`, `role`, `content`, `token_count`, `created_at`
- **`episodic_summaries`** — `session_id`, `summary_text`, `covers_up_to_message_id`, `updated_at`
- **`semantic_facts`** — `id`, `user_id`, `fact_text`, `embedding (vector)`, `source_session_id`,
  `confidence`, `last_used_at`, `use_count`, `superseded_by` *(nullable FK to another fact —
  used for clash resolution)*
- **`feedback_log`** — `id`, `session_id`, `fact_id` / `summary_id`, `was_referenced_in_response`,
  `created_at`

`last_used_at` / `use_count` on `semantic_facts` is what powers self-improving memory:
context that's retrieved but never actually used in a response gets down-weighted over time.

---

## Context Engineering Failure Modes (must be explicitly demoed, not just avoided)

| Failure mode | Definition | Where it's caused | Where it's caught/prevented |
|---|---|---|---|
| **Context poisoning** | A hallucination or error gets written into memory, then repeated/reinforced in later turns as if fact | Ungated writes to episodic/semantic memory | `memory_writer` — validate a fact is traceable to source text before storing; `output_guardrail` — flag responses asserting things not grounded in retrieved context |
| **Context distraction** | Context grows so large the model over-indexes on accumulated history instead of reasoning fresh (loops, repeats past actions) | No budget enforcement in `context_assembler` | Budget manager — demo side-by-side: no trimming (degraded output) vs. trimming (stays sharp) |
| **Context confusion** | Irrelevant retrieved content influences the response even though it's not relevant to the current query | Raw similarity search with no relevance filtering | `rerank` node — demo same query with/without reranking, compare answer quality |
| **Context clash** | New information contradicts earlier information already in context/memory, and the model doesn't know which to trust | Naive append-only writes to semantic memory | `semantic_writer` — embed-compare new fact against existing; on high similarity + contradictory content, timestamp both and mark old one `superseded_by`, don't silently overwrite |

## Scratchpad

Ephemeral reasoning/planning space for the model, distinct from memory because it is
**not persisted** across turns unless explicitly promoted. Sits between `prompt_formatter`
and the final response — lets the model plan/reason (e.g. for multi-step tool use) without
polluting conversation memory with intermediate reasoning.

## Guardrails

Distinct from memory management — this is validation on what goes in and what comes out.

- **Input guardrail** — screens the raw user message before it touches memory: blocks
  prompt injection attempts, PII, off-topic content. First line of defense against poisoning
  since malicious input is the most common poisoning vector.
- **Output guardrail** — checks the response against retrieved context before returning it:
  flags responses that assert facts not grounded in what was actually retrieved. Last line
  of defense against poisoning propagating further.

---

## Caching Layer (Phase 2 — after core loop works)

Sits between `context_assembler` and its data sources. Purpose: avoid recomputing/re-embedding/
re-summarizing the same thing repeatedly.

**What to cache:**
- Embedding lookups for repeated/similar queries — key: normalized query text or embedding hash
- Rendered episodic summaries — invalidate only when new messages push past the
  summarization threshold
- Reranked retrieval results per session — short TTL (a few turns), since relevance shifts
  as the conversation moves

**Key convention:**
- `summary:{session_id}:{up_to_message_id}`
- `retrieval:{session_id}:{query_hash}`

**Precomputed vs. on-demand tradeoff:**
- Precomputed = write to cache eagerly on message write (fresher-adjacent, more compute upfront)
- On-demand = compute lazily on first read, cache the result (simpler, get real hit/miss
  data before deciding what's worth precomputing)
- **Start on-demand.**

**Invalidation triggers:**
- New message written → invalidate episodic cache for that session
- New/updated semantic fact → invalidate any cached retrieval results touching that fact's
  embedding neighborhood

## Incremental Updates (Phase 2)

- **Episodic**: feed the LLM the *existing summary* + only new turns since last
  summarization — never re-summarize the full conversation from scratch. Also reduces
  poisoning-propagation risk from reprocessing already-drifted text repeatedly.
- **Semantic**: on new fact extraction, embed only the new fact, check against nearby
  existing vectors (the clash-detection step), then insert / update / mark-superseded.
  Never re-embed and re-index the whole table.
- **Feedback/weighting**: `use_count` and `last_used_at` updates are single `UPDATE`
  statements on read — never a batch recompute job.

---

## Build Order

1. Working memory + raw chat loop (FastAPI + LangGraph, no persistence yet)
2. Episodic summary with threshold-triggered re-summarization
3. Semantic memory: extraction step + pgvector store + retrieval
4. Budget manager that trims/prioritizes across all three tiers
5. Feedback loop that adjusts fact weighting based on actual usage
6. **Caching layer + incremental update logic** — retrofit onto steps 2 and 3 once real
   latency/recompute cost can be measured
7. Guardrails + failure-mode checks (poisoning / clash / confusion / distraction) hardened
   throughout the whole pipeline

## Suggested Repo Structure

```
context_engine/
  api/                # FastAPI app, routes, streaming
  graph/
    nodes/
      input_guardrail.py
      assembler.py       # budget + tier selection, fans out to memory reads
      rerank.py
      formatter.py
      scratchpad.py
      output_guardrail.py
      memory_writer.py   # poisoning + clash checks live here
      feedback.py        # use_count / last_used_at logging
    state.py             # shared graph state schema
    graph.py             # LangGraph StateGraph definition + conditional edges
  memory/
    working.py           # Redis read/write
    episodic.py           # Postgres + Redis cache, incremental re-summarization
    semantic.py           # pgvector + Redis cache, embed/dedupe/supersede
  cache/
    redis_client.py
    keys.py               # key convention helpers
  db/
    schema.sql            # sessions, messages, episodic_summaries, semantic_facts, feedback_log
    models.py
  config.py
  main.py
```

---

## Open Decisions / Things to Nail Down During Build

- Exact confidence/validation check for the poisoning gate in `semantic_writer` (LLM-based
  re-derivation check vs. simpler heuristic?)
- Similarity threshold for triggering the clash check in `semantic_writer`
- Token budget allocation policy across the three memory tiers when over budget (what gets
  trimmed first?)
- Demo domain for the chatbot itself (generic assistant vs. a toy domain like a study
  buddy or recipe assistant — kept intentionally low-stakes so the concepts stay the focus)
