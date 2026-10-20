from langchain_core.messages import (AIMessage, BaseMessage, HumanMessage, SystemMessage)

from app.ai.chat import system_prompt
from app.services.space_service import list_messages


def build_history(session, conversation_id: int) -> list[BaseMessage]:
    """把库里的消息还原成模型要的格式。"""
    messages = [SystemMessage(content=system_prompt)]

    for row in list_messages(session, conversation_id):
        if row.role == "user":
            messages.append(HumanMessage(content=row.content))
        elif row.role == "assistant":
            messages.append(AIMessage(content=row.content))

    return messages