from typing import Optional, List

from pydantic import BaseModel


class Chat(BaseModel):
    """chat session"""

    uuid: str
    kb_uuid: Optional[str] = None  # bound kb, can be empty (pure LLM chat)
    title: str
    user_uuid: str  # initiator
    create_at: int
    update_at: int
    # when True, RAG retrieval excludes auto-saved Q&A docs (source=="qa").
    # avoids the feedback-loop of past answers contaminating future answers.
    exclude_kb_qa: bool = False


class ChatCreate(BaseModel):
    """create chat"""

    kb_uuid: Optional[str] = None
    title: Optional[str] = None
    first_question: Optional[str] = None
    exclude_kb_qa: Optional[bool] = None


class ChatMessage(BaseModel):
    """single message"""

    uuid: str
    chat_uuid: str
    role: str  # user / assistant / system
    content: str
    create_at: int


class ChatMessageCreate(BaseModel):
    """user send message"""

    content: str


class ContextItem(BaseModel):
    """single retrieval hit attached to a chat reply"""

    chunk: str
    source: Optional[str] = None  # "upload" | "qa" | None (legacy/unknown)
    score: Optional[float] = None
    # chunk-level provenance (populated when the source doc was ingested with
    # smart chunking; legacy embeddings leave these as None)
    doc_title: Optional[str] = None
    chunk_idx: Optional[int] = None
    total_chunks: Optional[int] = None


class ChatReply(BaseModel):
    """model reply + context"""

    answer: str
    # legacy field kept for backward compat with older API consumers.
    context: List[str]
    # richer per-hit metadata (source label, score) for new clients.
    context_items: List[ContextItem] = []


CHAT_INDEX = "chat_index"
CHAT_MESSAGE_INDEX = "chat_message_index"


