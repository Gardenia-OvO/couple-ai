from langchain_core.messages import (AIMessage, BaseMessage, HumanMessage, SystemMessage)

from app.models import Message, utcnow
from app.ai.chat import system_prompt, ask
from app.services.memory_service import retrieve_memories
from app.services.space_service import list_messages, require_membership, get_or_create_conversation


def build_system_prompt(session, *, space_id: int) -> str:
    """人设 + 这段关系里已经记下的事。

    记忆是**关系级**的（存在 space_id 上，不是 user_id 上）：
    小红记下的忌口，小明问晚饭时也该用上。没有记忆时返回原样的人设，
    prompt 一个字都不变 —— 空列表不该留下一个空标题。
    """
    rows = retrieve_memories(session, space_id=space_id)
    if not rows:
        return system_prompt

    lines = "\n".join(f"- [{row.category}] {row.content}" for row in rows)
    return f"{system_prompt}\n\n## 这段关系里已经记下的事\n{lines}"


def build_history(session, conversation_id: int, space_id: int) -> list[BaseMessage]:
    """把库里的消息还原成模型要的格式"""
    messages = [SystemMessage(content=build_system_prompt(session, space_id=space_id))]

    for row in list_messages(session, conversation_id):
        if row.role == "user":
            messages.append(HumanMessage(content=row.content))
        elif row.role == "assistant":
            messages.append(AIMessage(content=row.content))

    return messages

def save_reply(session, *, conversation, user_content: str, answer: str) -> None:
    """把这一轮的提问和回答一起写进去"""
    session.add(Message(conversation_id=conversation.id, role="user", content=user_content))
    session.add(Message(conversation_id=conversation.id, role="assistant", content=answer))
    conversation.updated_at = utcnow()
    session.add(conversation)
    session.commit()

def send_message(session, *, user_id: int, space_id: int, content: str, conversation_id: int | None = None, label: str = "AI", stream_factory=None) -> str:
    """完整的一轮对话：授权 → 定位会话 → 拼历史 → 调模型 → 成功才落库"""
    # 1. 授权 —— 必须在最前面，确保安全性，没资格就一个字都不读
    require_membership(session, user_id=user_id, space_id=space_id)
    # 2. 定位会话（指定了就用指定的，没指定就接着上次聊）
    conversation = get_or_create_conversation(
        session, space_id=space_id, user_id=user_id, title_seed=content
    )
    # 3. 从数据库拼出历史
    history = build_history(session, conversation.id, space_id)
    # 4. 调模型（只调一次！）
    answer = ask(content, history, label=label, verbose=False, stream_factory=stream_factory)
    # 5. 落库
    save_reply(session, conversation=conversation, user_content=content, answer=answer)

    return answer