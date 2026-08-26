import hashlib
import hmac
import secrets
from uuid import uuid4

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from db.connection import get_pool

bearer = HTTPBearer(auto_error=False)
_ITERATIONS = 310_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    salt_hex, digest_hex = stored_hash.split("$", 1)
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), _ITERATIONS
    ).hex()
    return hmac.compare_digest(actual, digest_hex)


async def register_user(username: str, password: str) -> dict:
    user_id = str(uuid4())
    pool = await get_pool()
    try:
        async with pool.connection() as conn:
            await conn.execute(
                "INSERT INTO users (id, username, password_hash) VALUES (%s, %s, %s)",
                (user_id, username, hash_password(password)),
            )
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505":
            raise HTTPException(409, "That username is already in use.") from exc
        raise
    return await issue_token(user_id, username)


async def login_user(username: str, password: str) -> dict:
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT id, password_hash FROM users WHERE username = %s", (username,)
            )
            row = await cur.fetchone()
    if not row or not verify_password(password, row[1]):
        raise HTTPException(401, "Incorrect username or password.")
    return await issue_token(row[0], username)


async def issue_token(user_id: str, username: str) -> dict:
    token = secrets.token_urlsafe(32)
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute("INSERT INTO auth_tokens (token, user_id) VALUES (%s, %s)", (token, user_id))
    return {"token": token, "user_id": user_id, "username": username}


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> dict:
    if not credentials:
        raise HTTPException(401, "Sign in is required.")
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT u.id, u.username FROM auth_tokens t
                JOIN users u ON u.id = t.user_id WHERE t.token = %s
                """,
                (credentials.credentials,),
            )
            row = await cur.fetchone()
    if not row:
        raise HTTPException(401, "Your sign-in session has expired.")
    return {"id": row[0], "username": row[1]}
