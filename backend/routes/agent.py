"""Agent chat (SSE streaming + sync), conversation history, and Groq Whisper STT routes."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from groq import AsyncGroq

from backend.agents.genie_agent import run_genie_turn, stream_genie_turn
from backend.agents.memory import get_conversation_detail, list_conversations
from backend.config import get_settings
from backend.database import get_database
from backend.routes.deps import get_bearer_token, get_current_user
from backend.schemas.agent import ChatRequest, ConversationDetail, ConversationSummary

router = APIRouter(prefix="/api", tags=["agent"])


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatRequest,
    user: Dict[str, Any] = Depends(get_current_user),
    bearer_token: str = Depends(get_bearer_token),
) -> StreamingResponse:
    db = get_database()
    return StreamingResponse(
        stream_genie_turn(
            db=db,
            user=user,
            message=payload.message,
            bearer_token=bearer_token,
            conversation_id=payload.conversation_id,
            explicit_confirmation_id=payload.confirmation_id,
            preview_ref=payload.preview_ref,
            acknowledged_total=payload.acknowledged_total,
            trusted_ui_action=payload.trusted_ui_action,
            high_value_confirmation_token=payload.high_value_confirmation_token,
            budget_override=payload.budget_override,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/chat")
async def chat_sync(
    payload: ChatRequest,
    user: Dict[str, Any] = Depends(get_current_user),
    bearer_token: str = Depends(get_bearer_token),
) -> Dict[str, Any]:
    return await run_genie_turn(
        db=get_database(),
        user=user,
        message=payload.message,
        bearer_token=bearer_token,
        conversation_id=payload.conversation_id,
        explicit_confirmation_id=payload.confirmation_id,
        preview_ref=payload.preview_ref,
        acknowledged_total=payload.acknowledged_total,
        trusted_ui_action=payload.trusted_ui_action,
        high_value_confirmation_token=payload.high_value_confirmation_token,
        budget_override=payload.budget_override,
    )


@router.get("/conversations", response_model=List[ConversationSummary])
async def get_conversations(
    user: Dict[str, Any] = Depends(get_current_user),
) -> List[ConversationSummary]:
    items = await list_conversations(get_database(), user["id"])
    return [ConversationSummary(**it) for it in items]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
) -> ConversationDetail:
    detail = await get_conversation_detail(get_database(), user["id"], conversation_id)
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return ConversationDetail(**detail)


@router.patch("/conversations/{conversation_id}")
async def rename_chat(conversation_id: str, payload: dict[str, str], user=Depends(get_current_user)):
    title = payload.get("title", "").strip()
    if not 1 <= len(title) <= 80:
        raise HTTPException(422, "Enter a title of 1 to 80 characters.")
    result = await get_database().conversations.update_one(
        {"id": conversation_id, "user_id": user["id"]}, {"$set": {"title": title}})
    if not result.matched_count:
        raise HTTPException(404, "Conversation not found.")
    return {"title": title}


@router.delete("/conversations/{conversation_id}")
async def delete_chat(conversation_id: str, user=Depends(get_current_user)):
    result = await get_database().conversations.delete_one({"id": conversation_id, "user_id": user["id"]})
    if not result.deleted_count:
        raise HTTPException(404, "Conversation not found.")
    return {"deleted": True}


@router.post("/voice/transcribe")
async def transcribe_voice(
    audio: UploadFile = File(...),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Transcribe user speech using Groq Whisper STT for voice food ordering."""
    del user  # Auth enforced by dependency
    settings = get_settings()
    if not settings.groq_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice input is unavailable. Please type your request.",
        )

    raw_bytes = await audio.read(10 * 1024 * 1024 + 1)
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty audio upload.")
    if len(raw_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Audio file exceeds 10 MB limit.")

    filename = audio.filename or "recording.webm"
    client = AsyncGroq(api_key=settings.groq_api_key, timeout=settings.groq_timeout_seconds, max_retries=0)
    try:
        transcription = await client.audio.transcriptions.create(
            file=(filename, raw_bytes),
            model=settings.groq_whisper_model,
            prompt="Indian food ordering in English or Hinglish: biryani, dosa, paneer, jain, veg, peanut, cart, cancel order.",
        )
        return {
            "text": getattr(transcription, "text", "").strip(),
            "model": settings.groq_whisper_model,
        }
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Voice transcription unavailable. Please type your request.",
        ) from exc
    finally:
        await client.close()
