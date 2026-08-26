from pathlib import Path

from pgvector.psycopg import register_vector_async
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from config import settings

_pool: AsyncConnectionPool | None = None


async def _configure(conn: AsyncConnection) -> None:
    try:
        await register_vector_async(conn)
    except Exception:
        # First-ever startup against an empty DB: the `vector` extension
        # hasn't been created yet (schema.sql runs after the pool opens).
        # initialize_database() re-registers on its own connection once
        # the extension exists; later pool growth hits this callback again
        # and succeeds normally.
        pass


async def get_pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        _pool = AsyncConnectionPool(
            settings.postgres_url, min_size=1, max_size=5, open=False, configure=_configure
        )
        await _pool.open()
    return _pool


async def initialize_database() -> None:
    """Create the durable-memory tables when the API starts."""
    schema = (Path(__file__).with_name("schema.sql")).read_text(encoding="utf-8")
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute(schema)
        await register_vector_async(conn)
