from pgvector import Vector

from db.connection import get_pool
from llm.factory import get_llm_client
from memory.tokens import estimate_tokens
from uuid import uuid4


async def ensure_session(session_id: str, user_id: str | None) -> None:
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute(
            """
            INSERT INTO sessions (id, user_id)
            VALUES (%s, %s)
            ON CONFLICT (id) DO UPDATE SET last_active_at = now()
            """,
            (session_id, user_id),
        )


async def create_session(user_id: str) -> dict:
    session_id = str(uuid4())
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute("INSERT INTO sessions (id, user_id) VALUES (%s, %s)", (session_id, user_id))
    return {"id": session_id, "title": "New chat"}


async def session_belongs_to_user(session_id: str, user_id: str) -> bool:
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT 1 FROM sessions WHERE id = %s AND user_id = %s", (session_id, user_id))
            return await cur.fetchone() is not None


async def insert_message(session_id: str, role: str, content: str) -> int:
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO messages (session_id, role, content, token_count)
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (session_id, role, content, estimate_tokens(content)),
            )
            row = await cur.fetchone()
            return row[0]


async def persist_turn(
    session_id: str, user_id: str | None, user_message: str, assistant_message: str
) -> tuple[int, int]:
    """Durably store a complete chat turn before it can fall out of Redis."""
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(
                """
                UPDATE sessions SET last_active_at = now()
                WHERE id = %s AND user_id = %s
                """,
                (session_id, user_id),
            )
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO messages (session_id, role, content, token_count)
                    VALUES (%s, 'user', %s, %s), (%s, 'assistant', %s, %s)
                    RETURNING id
                    """,
                    (
                        session_id,
                        user_message,
                        estimate_tokens(user_message),
                        session_id,
                        assistant_message,
                        estimate_tokens(assistant_message),
                    ),
                )
                user_row, assistant_row = await cur.fetchall()
                return user_row[0], assistant_row[0]


async def get_messages(session_id: str, user_id: str) -> list[dict]:
    """Return the complete transcript for one session in conversation order."""
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT m.role, m.content, m.token_count
                FROM messages m
                JOIN sessions s ON s.id = m.session_id
                WHERE m.session_id = %s AND s.user_id = %s
                ORDER BY m.id ASC
                """,
                (session_id, user_id),
            )
            return [
                {"role": role, "content": content, "token_count": token_count}
                for role, content, token_count in await cur.fetchall()
            ]


async def get_sessions(user_id: str) -> list[dict]:
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT s.id,
                    COALESCE((
                        SELECT LEFT(m.content, 60) FROM messages m
                        WHERE m.session_id = s.id AND m.role = 'user'
                        ORDER BY m.id ASC LIMIT 1
                    ), 'New chat') AS title,
                    s.last_active_at
                FROM sessions s
                WHERE s.user_id = %s
                ORDER BY s.last_active_at DESC
                """,
                (user_id,),
            )
            return [
                {"id": session_id, "title": title, "last_active_at": last_active_at}
                for session_id, title, last_active_at in await cur.fetchall()
            ]


async def summarize_batch(turns: list[dict]) -> str:
    """Summarize one evicted batch standalone — never folded with any prior summary."""
    turns_text = "\n".join(f'{m["role"]}: {m["content"]}' for m in turns)
    prompt = (
        "Summarize this excerpt of a conversation in under 100 words. "
        "Preserve any decisions, commitments, or stated facts exactly.\n\n"
        f"Messages:\n{turns_text}\n\n"
        "Summary:"
    )
    client = get_llm_client()
    return await client.generate([{"role": "user", "content": prompt}])


async def write_episode(
    session_id: str,
    summary_text: str,
    embedding: list[float],
    from_message_id: int | None,
    to_message_id: int | None,
) -> None:
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute(
            """
            INSERT INTO episodic_summaries
                (session_id, summary_text, embedding, covers_from_message_id, covers_up_to_message_id)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (session_id, summary_text, Vector(embedding), from_message_id, to_message_id),
        )


async def retrieve_relevant_episodes(
    session_id: str, query_embedding: list[float], top_k: int, min_similarity: float
) -> list[str]:
    vector = Vector(query_embedding)
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT summary_text, 1 - (embedding <=> %s) AS similarity
                FROM episodic_summaries
                WHERE session_id = %s AND embedding IS NOT NULL
                ORDER BY embedding <=> %s
                LIMIT %s
                """,
                (vector, session_id, vector, top_k),
            )
            rows = await cur.fetchall()
    return [text for text, similarity in rows if similarity >= min_similarity]
