"""一次对话请求的完整流程。

    授权校验 → 定位/新建会话 → 从库里读历史 → 拼成模型要的消息列表
    → 流式取回回答 → **成功才落库**

第一天的回滚是「先把用户消息写进列表，失败再删掉」（写后删）。到了服务层，
落库这一步做成了「**流正常读完才一次性写入**」，从源头上就不会出现半条记录，
比事后删除更彻底。内存里的 ``del history[length_before:]`` 仍然保留，
因为它维护的是另一个不变式：**历史列表里只允许存在已经确认的消息**。

数据库这一层还多补了一步：如果第一句话就发失败，本次请求刚建出来的那个空会话
也会被一并删掉，不留一个空壳在会话列表里。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from sqlmodel import Session

from app.ai.chat import ChatRequestError, StreamFactory, StreamStats, iter_reply
from app.ai.prompts import SYSTEM_PROMPT
from app.models import Conversation, Message
from app.services import space_service


@dataclass
class ChatResult:
    """一次成功对话的结果。

    ``history`` 是**实际发给模型的消息列表**——把它带出来，交叉隔离测试才不用去
    猜模型看到了什么，可以直接断言「空间 A 的请求里没有空间 B 的任何一句话」。
    """

    conversation_id: int
    answer: str
    first_token_ms: int | None
    total_ms: int
    history: list[BaseMessage]


@dataclass
class PreparedChat:
    """一轮对话开始前的全部准备结果。

    打包成一个对象而不是返回四元组：这四个值要一起传给 ``stream_reply``，
    拆开传的话，调用方很容易把 ``length_before`` 和别的 int 弄混。
    """

    conversation: Conversation
    history: list[BaseMessage]
    # 本次调用前的历史长度，也就是回滚边界
    length_before: int
    # 这个会话是不是本次请求刚建出来的（决定失败时要不要顺手删掉）
    created_conversation: bool = False
    # 本次的用户输入，原样留着给落库用
    user_content: str = ""
    stats: StreamStats = field(default_factory=StreamStats)


def build_history(session: Session, conversation_id: int) -> list[BaseMessage]:
    """把库里的消息还原成模型要的格式。

    system 提示词来自代码常量而不是数据库：用户改了提示词之后，历史记录不应该
    跟着变——那样就没法解释「当时为什么这么答」了。
    """
    messages: list[BaseMessage] = [SystemMessage(content=SYSTEM_PROMPT)]
    for row in space_service.list_messages(session, conversation_id):
        if row.role == "user":
            messages.append(HumanMessage(content=row.content))
        elif row.role == "assistant":
            messages.append(AIMessage(content=row.content))
    return messages


def prepare(
    session: Session,
    *,
    user_id: int,
    space_id: int,
    content: str,
    conversation_id: int | None = None,
) -> PreparedChat:
    """授权 → 定位/新建会话 → 组装消息列表（已含本次用户消息）。"""
    space_service.require_membership(session, user_id=user_id, space_id=space_id)

    created = False
    if conversation_id is not None:
        conversation = space_service.get_conversation(
            session, conversation_id=conversation_id, space_id=space_id
        )
    else:
        # 不指定会话就「接着上次聊」，没有会话才新建。
        # 如果每次都新建，用户问的第二句话就会看不到第一句话。
        conversation = space_service.latest_conversation(session, space_id=space_id)
        if conversation is None:
            # 用第一句话当标题，省得用户还要自己想一个
            conversation = space_service.create_conversation(
                session, space_id=space_id, user_id=user_id, title=content[:20]
            )
            created = True

    history = build_history(session, conversation.id)
    length_before = len(history)
    history.append(HumanMessage(content=content))

    return PreparedChat(
        conversation=conversation,
        history=history,
        length_before=length_before,
        created_conversation=created,
        user_content=content,
    )


def save_reply(session: Session, chat: PreparedChat) -> None:
    """把这一轮的用户消息和 AI 回复一起写进去。

    两条消息在同一次 commit 里提交：要么都在，要么都不在，
    不会出现「有提问没有回答」的中间状态。
    """
    stats = chat.stats
    session.add(
        Message(conversation_id=chat.conversation.id, role="user", content=chat.user_content)
    )
    session.add(
        Message(
            conversation_id=chat.conversation.id,
            role="assistant",
            content=stats.text,
            first_token_ms=(
                int(stats.first_token_seconds * 1000)
                if stats.first_token_seconds is not None
                else None
            ),
            total_ms=int(stats.total_seconds * 1000),
        )
    )
    space_service.touch_conversation(session, chat.conversation)
    session.commit()


def _discard_empty_conversation(session: Session, chat: PreparedChat) -> None:
    """失败时清掉本轮刚建出来的空会话。"""
    if not chat.created_conversation:
        return
    if space_service.list_messages(session, chat.conversation.id):
        return
    session.delete(chat.conversation)
    session.commit()


def stream_reply(
    session: Session,
    chat: PreparedChat,
    *,
    stream_factory: StreamFactory | None = None,
    label: str = "AI",
) -> Iterator[str]:
    """逐段产出回答，流正常读完后落库；中途失败则回滚且不落库。

    写成生成器，是因为 SSE 接口要「一边收一边推」。阻塞接口直接把它读干净就行，
    两条路走的是同一份逻辑，不会出现「流式接口有 bug、非流式接口没问题」这种分叉。
    """
    try:
        yield from iter_reply(
            chat.history,
            chat.stats,
            label=label,
            verbose=False,
            stream_factory=stream_factory,
        )
    except ChatRequestError:
        # 内存边界：把这轮新增的消息（用户消息 + 可能的半截回复）摘掉，
        # 让 history 维持「只含已确认消息」的状态。
        del chat.history[chat.length_before:]
        # 数据库这边不需要 rollback——save_reply 还没执行过，一个字都没写进去。
        # 唯一可能留下的痕迹是本次刚建的空会话，顺手清掉。
        _discard_empty_conversation(session, chat)
        raise

    # 只有流正常读完了才写入正式历史
    chat.history.append(AIMessage(content=chat.stats.text))
    save_reply(session, chat)


def send_message(
    session: Session,
    *,
    user_id: int,
    space_id: int,
    content: str,
    conversation_id: int | None = None,
    stream_factory: StreamFactory | None = None,
    label: str = "AI",
) -> ChatResult:
    """阻塞版：等回答全部生成完再返回。"""
    chat = prepare(
        session,
        user_id=user_id,
        space_id=space_id,
        content=content,
        conversation_id=conversation_id,
    )

    for _ in stream_reply(session, chat, stream_factory=stream_factory, label=label):
        pass

    stats = chat.stats
    return ChatResult(
        conversation_id=chat.conversation.id,
        answer=stats.text,
        first_token_ms=(
            int(stats.first_token_seconds * 1000)
            if stats.first_token_seconds is not None
            else None
        ),
        total_ms=int(stats.total_seconds * 1000),
        history=chat.history,
    )
