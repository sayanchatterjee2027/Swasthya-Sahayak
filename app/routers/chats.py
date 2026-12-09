"""Private, persistent Sahajjo AI conversations."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..constants import SUPPORTED_LANGUAGES
from ..database import get_db
from ..deps import get_current_user
from ..models import ChatConversation, ChatMessage, User
from .ai import HealthAssistantIn, health_assistant

router = APIRouter(prefix="/chat", tags=["Sahajjo AI conversations"])


class ConversationCreate(BaseModel):
    title: str = Field(default="New chat", min_length=1, max_length=120)
    language: Optional[str] = None


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class MessageCreate(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    language: Optional[str] = None


def _owned(db: Session, conversation_id: int, user: User) -> ChatConversation:
    row = db.query(ChatConversation).filter(
        ChatConversation.id == conversation_id,
        ChatConversation.user_id == user.id,
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return row


def _conversation_out(row: ChatConversation, db: Session) -> dict:
    last = db.query(ChatMessage).filter(
        ChatMessage.conversation_id == row.id
    ).order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()).first()
    return {
        "id": row.id, "title": row.title, "language": row.language,
        "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
        "last_message": last.content[:140] if last else "",
    }


@router.get("/conversations")
def list_conversations(q: Optional[str] = Query(None, max_length=120),
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = db.query(ChatConversation).filter(ChatConversation.user_id == user.id)
    if q and q.strip():
        term = "%" + q.strip() + "%"
        matching_messages = db.query(ChatMessage.conversation_id).filter(ChatMessage.content.ilike(term))
        query = query.filter(or_(ChatConversation.title.ilike(term), ChatConversation.id.in_(matching_messages)))
    rows = query.order_by(ChatConversation.updated_at.desc(), ChatConversation.id.desc()).limit(100).all()
    return [_conversation_out(row, db) for row in rows]


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(payload: ConversationCreate, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    language = payload.language or user.preferred_language
    if language not in SUPPORTED_LANGUAGES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unsupported language")
    row = ChatConversation(user_id=user.id, title=payload.title.strip() or "New chat", language=language)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _conversation_out(row, db)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    row = _owned(db, conversation_id, user)
    messages = db.query(ChatMessage).filter(ChatMessage.conversation_id == row.id).order_by(
        ChatMessage.created_at.asc(), ChatMessage.id.asc()).all()
    result = _conversation_out(row, db)
    result["messages"] = [{"id": m.id, "role": m.role, "content": m.content,
                           "created_at": m.created_at.isoformat()} for m in messages]
    return result


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: int, payload: ConversationRename,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _owned(db, conversation_id, user)
    row.title = payload.title.strip()
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return _conversation_out(row, db)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: int, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    row = _owned(db, conversation_id, user)
    db.query(ChatMessage).filter(ChatMessage.conversation_id == row.id).delete(synchronize_session=False)
    db.delete(row)
    db.commit()
    return None


@router.post("/conversations/{conversation_id}/messages")
def send_message(conversation_id: int, payload: MessageCreate,
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _owned(db, conversation_id, user)
    language = payload.language or row.language or user.preferred_language
    if language not in SUPPORTED_LANGUAGES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unsupported language")
    question = payload.message.strip()
    if not question:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Message cannot be empty")
    prior = db.query(ChatMessage).filter(ChatMessage.conversation_id == row.id).order_by(
        ChatMessage.id.desc()).limit(8).all()
    prior.reverse()
    context = "\n".join(("Patient: " if m.role == "user" else "Sahajjo: ") + m.content[:500] for m in prior)
    contextual_question = (("Recent conversation for context:\n" + context + "\n\n") if context else "") + "Current question: " + question
    if len(contextual_question) > 2000:
        contextual_question = contextual_question[-2000:]
    user_message = ChatMessage(conversation_id=row.id, role="user", content=question)
    db.add(user_message)
    try:
        answer_data = health_assistant(HealthAssistantIn(question=contextual_question, language=language), db, user)
        answer = str(answer_data["answer"])
        assistant_message = ChatMessage(conversation_id=row.id, role="assistant", content=answer)
        db.add(assistant_message)
        if row.title == "New chat":
            row.title = question[:72] + ("…" if len(question) > 72 else "")
        row.language = language
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(user_message)
        db.refresh(assistant_message)
        return {"user_message": {"id": user_message.id, "role": "user", "content": user_message.content,
                                 "created_at": user_message.created_at.isoformat()},
                "assistant_message": {"id": assistant_message.id, "role": "assistant", "content": answer,
                                      "created_at": assistant_message.created_at.isoformat()},
                "language": answer_data.get("language", language), "provider": answer_data.get("provider"),
                "references": answer_data.get("references", [])}
    except Exception:
        db.rollback()
        raise
