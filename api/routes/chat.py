from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from api.auth import get_current_user
from graph.graph import context_engine_graph
from memory.episodic import create_session, get_messages, get_sessions, session_belongs_to_user

router = APIRouter(prefix="/context", tags=["context"])


class ChatRequest(BaseModel):
    session_id: str
    message: str


class ChatResponse(BaseModel):
    response: str


class HistoryMessage(BaseModel):
    role: str
    content: str
    token_count: int | None = None


class ChatHistoryResponse(BaseModel):
    messages: list[HistoryMessage]


class SessionSummary(BaseModel):
    id: str
    title: str
    last_active_at: str


class SessionListResponse(BaseModel):
    sessions: list[SessionSummary]


class NewSessionResponse(BaseModel):
    id: str
    title: str


@router.post("/sessions", response_model=NewSessionResponse, status_code=201)
async def new_session(user: dict = Depends(get_current_user)) -> NewSessionResponse:
    return NewSessionResponse(**await create_session(user["id"]))


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, user: dict = Depends(get_current_user)) -> ChatResponse:
    if not await session_belongs_to_user(req.session_id, user["id"]):
        raise HTTPException(404, "Chat session not found.")
    result = await context_engine_graph.ainvoke(
        {
            "session_id": req.session_id,
            "user_id": user["id"],
            "message": req.message,
        }
    )
    return ChatResponse(response=result["response"])


@router.get("/sessions/{session_id}/messages", response_model=ChatHistoryResponse)
async def chat_history(
    session_id: str, user: dict = Depends(get_current_user)
) -> ChatHistoryResponse:
    if not await session_belongs_to_user(session_id, user["id"]):
        raise HTTPException(404, "Chat session not found.")
    return ChatHistoryResponse(messages=await get_messages(session_id, user["id"]))


@router.get("/sessions", response_model=SessionListResponse)
async def session_list(user: dict = Depends(get_current_user)) -> SessionListResponse:
    sessions = await get_sessions(user["id"])
    return SessionListResponse(
        sessions=[{**session, "last_active_at": session["last_active_at"].isoformat()} for session in sessions]
    )
