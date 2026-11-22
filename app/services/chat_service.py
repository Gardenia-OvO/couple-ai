from langchain_core.messages import (AIMessage, BaseMessage, HumanMessage, SystemMessage)

from app.models import Conversation, Message, utcnow
from app.ai.agent import run_tools, stream_tools
from app.ai.chat import system_prompt
from app.services.heartbeat import HEARTBEAT_SECONDS, with_heartbeat
from app.services.memory_service import retrieve_memories
from app.services.space_service import (
    PLACEHOLDER_TITLES,
    get_or_create_conversation,
    list_messages,
    require_membership,
)

# 记忆那一节的标题。抽成常量不是为了复用，是为了让测试能断言「这一节到底在不在」
# 不必去糊一段字符串。
MEMORY_SECTION_TITLE = "## 这段关系里已经记下的事"

# 记忆那一节的**使用规则**。
#
# 为什么规则必须跟着这一节走，而不是写进 system_prompt 里：没有记忆时整节
# 都不出现，而 system_prompt 里若常驻一条「下列记录……」就变成了空指代。
# 规则管的是这一节怎么用，所以它属于这一节。
#
# 两条都来自企划书 9.2：「检索结果是否与问题相关」「无相关记忆时能否明确
# 说明信息不足」。第一条防的是硬扯，第二条防的是拿猜测补成记忆。
MEMORY_USAGE_RULES = """\
使用规则：
1. 只在与当前问题确实相关时使用上面的记录；无关的就当没看见，
   不要为了让回答显得"记得"而把它们硬扯进来。
2. 如果这些记录不足以回答问题，就直接说这件事没有记下，不要编造细节来填满。
"""


def build_system_prompt(session, *, space_id: int, query: str) -> str:
    """人设 + 这段关系里已经记下的事。

    记忆是**关系级**的（存在 space_id 上，不是 user_id 上）：
    小红记下的忌口，小明问晚饭时也该用上。没有记忆时返回原样的人设，
    prompt 一个字都不变 —— 空列表不该留下一个空标题。

    `query` 是用户这次问的话：检索要拿它算相似度，而**这句话只能从这里流下去**——
    一旦在这儿丢掉，retrieve_memories 内部再也拿不到。

    有记忆时，除了记录本身，还要附上一段使用规则（见 MEMORY_USAGE_RULES）：
    检索出来的几条**不保证相关**，模型得知道「宁可不答，不要硬凑」。
    """
    rows = retrieve_memories(session, space_id=space_id, query=query)
    if not rows:
        return system_prompt

    lines = "\n".join(f"- [{row.category}] {row.content}" for row in rows)
    return f"{system_prompt}\n\n{MEMORY_SECTION_TITLE}\n{lines}\n\n{MEMORY_USAGE_RULES}"


def build_history(
    session, conversation_id: int, space_id: int, query: str
) -> list[BaseMessage]:
    """把库里的消息还原成模型要的格式。

    `query` 只是路过：它不属于「历史」，但 system prompt 那一条要用它
    去挑记忆，所以必须跟着往下走。
    """
    messages = [
        SystemMessage(content=build_system_prompt(session, space_id=space_id, query=query))
    ]

    for row in list_messages(session, conversation_id):
        if row.role == "user":
            messages.append(HumanMessage(content=row.content))
        elif row.role == "assistant":
            messages.append(AIMessage(content=row.content))

    return messages

def save_reply(session, *, conversation, user_content: str, answer: str, user_id: int) -> None:
    """把这一轮的提问和回答一起写进去。

    用户那句记下 `user_id`：两个人共用一个空间，不记就分不清谁说的。
    AI 那句**不记** —— 它不是某个人说的，是这个空间共同的产物。

    顺带把占位标题换成第一句话：新建会话时还不知道要聊什么，
    等到真有话说了再起名字，列表里就不会出现一串「新的对话」。
    """
    session.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content=user_content,
            user_id=user_id,
        )
    )
    session.add(Message(conversation_id=conversation.id, role="assistant", content=answer))
    if conversation.title in PLACEHOLDER_TITLES:
        conversation.title = user_content.strip()[:20] or conversation.title
    conversation.updated_at = utcnow()
    session.add(conversation)
    session.commit()

def send_message(session, *, user_id: int, space_id: int, content: str, conversation_id: int | None = None, model=None) -> str:
    """完整的一轮对话：授权 → 定位会话 → 拼历史 → 跑工具循环 → 成功才落库

    第 4 步从「调一次模型」变成了「跑一轮 `run_tools`」。多出来的可能性只有
    一个：模型可以说「我要查今天的日期」，我们执行、把结果塞回去、再问一遍。

    落库仍然只写两条：用户那句和模型**最终**那句。中间的 tool 往返是过程，
    不是对话内容——把它存进去，用户翻历史会看到一串 `{"start": "2026-10-15"}`
    这样的机器话，而那不是他们说过的话。
    """
    # 1. 授权 —— 必须在最前面，确保安全性，没资格就一个字都不读
    require_membership(session, user_id=user_id, space_id=space_id)
    # 2. 定位会话（点名了就用点名的，没指定就接着上次聊）
    conversation = get_or_create_conversation(
        session,
        space_id=space_id,
        user_id=user_id,
        title_seed=content,
        conversation_id=conversation_id,
    )
    # 3. 从数据库拼出历史，再把这一句接上去
    messages = build_history(session, conversation.id, space_id, content)
    messages.append(HumanMessage(content=content))
    # 4. 跑一轮（可能是 1 次模型调用，也可能是「要工具 → 再问」）
    answer, _ = run_tools(messages, model=model)
    # 5. 落库
    save_reply(
        session, conversation=conversation, user_content=content, answer=answer, user_id=user_id
    )

    return answer


# ── 流式版：拆成「能拒绝的准备」和「不能拒绝的过程」两半 ──────────────
#
# send_message 是一次调用里做完五件事。流式不能这么写，因为一旦开始
# 往外吐字节，HTTP 状态码就定死在 200 上了。所以要把它们按
# 「这时候还来不来得及拒绝」切开：
#
#   prepare_turn  —— 授权 / 定位会话 / 拼历史。全是拒绝点，必须同步做完。
#   stream_reply  —— 调模型 / 边吐边攒 / 全成功了才落库。这里再出事，只能断流。

def prepare_turn(
    session, *, user_id: int, space_id: int, content: str, conversation_id: int | None = None
) -> tuple[Conversation, list[BaseMessage]]:
    """流式之前必须同步做完的三件事：授权、定位会话、拼历史。

    **为什么不能塞进生成器里**：生成器函数被调用时函数体一行都不执行，
    403 / 404 会拖到第一次 next() 才抛——那时 200 已经发出去了，
    状态码再也改不回来。能拒绝的检查，必须在返回 StreamingResponse 之前做完。
    """
    require_membership(session, user_id=user_id, space_id=space_id)
    conversation = get_or_create_conversation(
        session,
        space_id=space_id,
        user_id=user_id,
        title_seed=content,
        conversation_id=conversation_id,
    )
    return conversation, build_history(session, conversation.id, space_id, content)


def stream_reply(
    session,
    *,
    conversation,
    content: str,
    history: list[BaseMessage],
    user_id: int,
    model=None,
    heartbeat_seconds: float | None = None,
):
    """边吐边攒：一片一片给出去，全部成功之后才写库。

    产出的事件（路由层据此拼帧）：

        ("delta", "文字")   模型正在说的话
        ("tool",  "today")  正要执行某个工具
        ("ping",  None)     心跳：这段时间没有别的东西可发

    失败时生成器就地中断，save_reply 一行都没执行，所以数据库里不会留下
    半句 AI 回复。已经吐到客户端的那半句，只能由客户端自己丢弃
    —— 这正是要发 error 事件的原因。

    **心跳必须包在模型流上**，而不是包在整条流上：真正会长时间没字节的，
    是第一片到来之前那段推理时间。路由层拿到的已经是「攒好节奏」的事件，
    在那里发心跳就发晚了。
    """
    parts: list[str] = []
    events = stream_tools([*history, HumanMessage(content=content)], model=model)
    interval = HEARTBEAT_SECONDS if heartbeat_seconds is None else heartbeat_seconds

    for kind, payload in with_heartbeat(events, interval_seconds=interval):
        if kind == "delta":
            parts.append(payload)
        yield kind, payload

    save_reply(
        session,
        conversation=conversation,
        user_content=content,
        answer="".join(parts),
        user_id=user_id,
    )