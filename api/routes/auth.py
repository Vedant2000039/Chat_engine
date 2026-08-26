from fastapi import APIRouter
from pydantic import BaseModel, Field

from api.auth import login_user, register_user

router = APIRouter(prefix="/auth", tags=["auth"])


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)


class AuthResponse(BaseModel):
    token: str
    user_id: str
    username: str


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(credentials: Credentials) -> AuthResponse:
    return AuthResponse(**await register_user(credentials.username, credentials.password))


@router.post("/login", response_model=AuthResponse)
async def login(credentials: Credentials) -> AuthResponse:
    return AuthResponse(**await login_user(credentials.username, credentials.password))
