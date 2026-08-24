"""AI chat models — contract: ChatMessage(role=MessageRole.SYSTEM/USER, content=str)
(content_engine_service.py:133-136,185-188)."""
from enum import Enum

from pydantic import BaseModel


class MessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class ChatMessage(BaseModel):
    role: MessageRole
    content: str
