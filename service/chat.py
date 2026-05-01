import uuid
from datetime import datetime
from typing import Dict, Any, List, Optional

from dao.chat_dao import (
    create_chat,
    update_chat,
    delete_chat,
    get_chat,
    list_chats,
    append_message,
    list_messages,
)
from models.chat import Chat, ChatCreate, ChatMessage, ChatMessageCreate, ChatReply
from service.kb import save_qa_to_kb, get_owned_kb, _retrieve_context_chunks
from service.openai_service import chat_completion, stream_chat_completion


DEFAULT_CHAT_TITLE = "Untitled chat"
LEGACY_AUTO_TITLE_CANDIDATES = {
    "untitled chat",
    "new chat",
    "my conversation",
}


def _now_ms() -> int:
    return int(datetime.utcnow().timestamp() * 1000)


def _should_autoname_chat(current_title: str) -> bool:
    normalized = (current_title or "").strip().lower()
    if not normalized:
        return True
    return normalized in LEGACY_AUTO_TITLE_CANDIDATES


def _apply_auto_title(chat_obj: Chat, question: str) -> None:
    trimmed = (question or "").strip()
    if not trimmed:
        return
    if not _should_autoname_chat(chat_obj.title):
        return
    new_title = trimmed[:80]
    update_chat(
        chat_obj.uuid,
        {
            "title": new_title,
            "update_at": _now_ms(),
        },
    )
    chat_obj.title = new_title


def create_chat_service(user_uuid: str, req: ChatCreate) -> Chat:
    title = (req.title or "").strip() or DEFAULT_CHAT_TITLE
    kb_uuid = req.kb_uuid
    if kb_uuid and not get_owned_kb(kb_uuid, user_uuid):
        raise ValueError("knowledge base not found")
    chat = Chat(
        uuid=str(uuid.uuid4()),
        kb_uuid=kb_uuid,
        title=title,
        user_uuid=user_uuid,
        create_at=_now_ms(),
        update_at=_now_ms(),
    )
    create_chat(chat.dict())

    return chat


def list_chats_service(user_uuid: str, page: int, size: int) -> Dict[str, Any]:
    return list_chats(user_uuid, page, size)


def delete_chat_service(user_uuid: str, chat_uuid: str) -> bool:
    chat_data = get_chat(chat_uuid)
    if not chat_data or chat_data.get("user_uuid") != user_uuid:
        return False
    delete_chat(chat_uuid)
    return True


def update_chat_title_service(user_uuid: str, chat_uuid: str, title: str) -> bool:
    chat_data = get_chat(chat_uuid)
    if not chat_data or chat_data.get("user_uuid") != user_uuid:
        return False
    new_title = title.strip() or "Untitled chat"
    update_chat(
        chat_uuid,
        {
            "title": new_title,
            "update_at": _now_ms(),
        },
    )
    return True


def list_messages_service(
    user_uuid: str, chat_uuid: str, limit: int = 50
) -> List[ChatMessage]:
    chat_data = get_chat(chat_uuid)
    if not chat_data or chat_data.get("user_uuid") != user_uuid:
        raise ValueError("chat not found")
    docs = list_messages(chat_uuid, limit)
    return [ChatMessage(**d) for d in docs]


def send_message_service(
    user_uuid: str, chat_uuid: str, req: ChatMessageCreate
) -> Optional[ChatReply]:
    chat_data = get_chat(chat_uuid)
    if not chat_data or chat_data.get("user_uuid") != user_uuid:
        return None

    chat_obj = Chat(**chat_data)

    _apply_auto_title(chat_obj, req.content)

    # 1. insert user message
    user_msg = ChatMessage(
        uuid=str(uuid.uuid4()),
        chat_uuid=chat_uuid,
        role="user",
        content=req.content,
        create_at=_now_ms(),
    )
    append_message(user_msg.dict())

    # 2. generate reply (with kb RAG)
    reply = _generate_and_store_reply(chat_obj, req.content)

    # 3. 更新对话更新时间
    update_chat(chat_uuid, {"update_at": _now_ms(), "title": chat_obj.title})

    return reply


def stream_message_service(
    user_uuid: str, chat_uuid: str, req: ChatMessageCreate
):
    chat_data = get_chat(chat_uuid)
    if not chat_data or chat_data.get("user_uuid") != user_uuid:
        return None

    chat_obj = Chat(**chat_data)

    _apply_auto_title(chat_obj, req.content)
    user_msg = ChatMessage(
        uuid=str(uuid.uuid4()),
        chat_uuid=chat_uuid,
        role="user",
        content=req.content,
        create_at=_now_ms(),
    )
    append_message(user_msg.dict())

    def generator():
        for chunk in stream_reply_generator(chat_obj, req.content):
            if chunk:
                yield chunk
        update_chat(chat_uuid, {"update_at": _now_ms(), "title": chat_obj.title})

    return generator()


def _generate_and_store_reply(chat_obj: Chat, question: str) -> ChatReply:
    """
    Use conversation history plus optional KB RAG snippets when chat has kb_uuid bound.
    After reply, still writes Q&A into KB for later retrieval.
    """
    kb_chunks: List[Dict[str, Any]] = []
    if chat_obj.kb_uuid and get_owned_kb(chat_obj.kb_uuid, chat_obj.user_uuid):
        kb_chunks = _retrieve_context_chunks(chat_obj.kb_uuid, question, top_k=3)

    history_docs = list_messages(chat_obj.uuid, limit=20)
    messages = _build_completion_messages(
        history_docs,
        question,
        kb_context_chunks=kb_chunks or None,
    )
    answer = chat_completion(messages)

    # 2. insert assistant message
    assistant_msg = ChatMessage(
        uuid=str(uuid.uuid4()),
        chat_uuid=chat_obj.uuid,
        role="assistant",
        content=answer,
        create_at=_now_ms(),
    )
    append_message(assistant_msg.dict())

    # 3. if kb_uuid is bound, write Q&A as doc into the kb, and generate vector for the answer
    if chat_obj.kb_uuid:
        if get_owned_kb(chat_obj.kb_uuid, chat_obj.user_uuid):
            save_qa_to_kb(chat_obj.kb_uuid, question, answer)

    context_texts = [item["chunk"] for item in kb_chunks]
    return ChatReply(answer=answer, context=context_texts)


def stream_reply_generator(chat_obj: Chat, question: str):
    kb_chunks: List[Dict[str, Any]] = []
    if chat_obj.kb_uuid and get_owned_kb(chat_obj.kb_uuid, chat_obj.user_uuid):
        kb_chunks = _retrieve_context_chunks(chat_obj.kb_uuid, question, top_k=3)

    history_docs = list_messages(chat_obj.uuid, limit=20)
    messages = _build_completion_messages(
        history_docs,
        question,
        kb_context_chunks=kb_chunks or None,
    )
    buffer = ""
    for chunk in stream_chat_completion(messages):
        if chunk:
            buffer += chunk
            yield chunk
    if buffer:
        assistant_msg = ChatMessage(
            uuid=str(uuid.uuid4()),
            chat_uuid=chat_obj.uuid,
            role="assistant",
            content=buffer,
            create_at=_now_ms(),
        )
        append_message(assistant_msg.dict())
        if chat_obj.kb_uuid and get_owned_kb(chat_obj.kb_uuid, chat_obj.user_uuid):
            save_qa_to_kb(chat_obj.kb_uuid, question, buffer)


def _build_completion_messages(
    history_docs: List[Dict[str, Any]],
    current_question: str,
    max_turns: int = 10,
    kb_context_chunks: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, str]]:
    """
    Convert stored chat history into OpenAI chat completion format.
    When kb_context_chunks is set, inject retrieved KB snippets as an extra system message.
    """
    if kb_context_chunks:
        base_prompt = (
            "You are a helpful assistant. Use the previous conversation and any provided "
            "knowledge base snippets when they are relevant. If the snippets do not contain "
            "sufficient information, say so clearly instead of fabricating details. When earlier "
            "turns contain relevant facts, reference them directly instead of repeating questions."
        )
    else:
        base_prompt = (
            "You are a helpful assistant. Use the previous conversation context to answer. "
            "If earlier turns contain relevant facts, reference them directly instead of repeating questions."
        )
    messages: List[Dict[str, str]] = [{"role": "system", "content": base_prompt}]
    if kb_context_chunks:
        context_text = "\n\n".join(
            f"[Score {item['score']:.2f}] {item['chunk']}" for item in kb_context_chunks
        )
        messages.append(
            {"role": "system", "content": f"Knowledge base context:\n{context_text}"}
        )

    last_content = None
    if history_docs:
        trimmed = history_docs[-max_turns:]
        for doc in trimmed:
            role = doc.get("role", "user")
            if role not in {"user", "assistant"}:
                role = "user"
            content = doc.get("content", "")
            if not content:
                continue
            messages.append({"role": role, "content": content})
            last_content = content

    current_question = (current_question or "").strip()
    if current_question and current_question != last_content:
        messages.append({"role": "user", "content": current_question})

    return messages


