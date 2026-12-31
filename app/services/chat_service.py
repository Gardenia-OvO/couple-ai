from dataclasses import replace
from datetime import datetime
from langchain_core.messages import (AIMessage, BaseMessage, HumanMessage, SystemMessage)
from queue import Queue
from threading import Thread

from sqlmodel import Session, select

from app.db import chat_engine, get_engine
from app.models import Conversation, Message, MessagePlaces, SpaceMember, User, utcnow
from app.ai.agent import run_tools, stream_tools
from app.ai.dining import preferences
from app.ai.chat import system_prompt
from app.ai.couple_prompt import disambiguate, render_couple_section
from app.ai.places import Place, place_section, resolve_place
from app.ai.tools import local_today
from app.services.date_plan import dining_scope, plan_guidance, plan_memories, wants_plan
from app.services.heartbeat import HEARTBEAT_SECONDS, with_heartbeat
from app.services.memory_service import (
    MEMORY_CONTEXT_LIMIT,
    render_memories_for_prompt,
    retrieve_memories,
    submit_proposal,
)
from app.services.space_service import (
    PLACEHOLDER_TITLES,
    space_anniversary,
    get_or_create_conversation,
    list_messages,
    require_conversation_member,
    require_membership,
)

# 记忆那一节的标题。抽成常量不是为了复用，是为了让测试能断言「这一节到底在不在」
# 不必去糊一段字符串。
MEMORY_SECTION_TITLE = "## 当前用户可用的记忆"

# 记忆那一节的**使用规则**。
#
# 为什么规则必须跟着这一节走，而不是写进 system_prompt 里：没有记忆时整节
# 都不出现，而 system_prompt 里若常驻一条「下列记录……」就变成了空指代。
# 规则管的是这一节怎么用，所以它属于这一节。
#
# 两条都来自企划书 9.2：「检索结果是否与问题相关」「无相关记忆时能否明确
# 说明信息不足」。第一条防的是硬扯，第二条防的是拿猜测补成记忆。
MEMORY_USAGE_RULES = """\
内部规则（回答时不要复述，也不要把记忆一条条念出来。只把和这个问题有关的那一件说成一句人话）：
1. 只在与当前问题确实相关时使用上面的记录；无关的就当没看见，
   不要为了让回答显得"记得"而把它们硬扯进来。
2. 如果这些记录不足以回答问题，就直接说这件事没有记下，不要编造细节来填满。
3. 每条前面的「关于你 / 关于对方 / 关于你们俩 / 未指定是关于谁」已经按当前说话人换算。
   未指定的不要擅自归到某一个人。# 后面的数字是这条记忆的 id。
4. 用户随口说出稳定的喜好、忌口、习惯、约定或重要日子（关于自己或另一半）时，
   主动调用 propose_memory，再用一句口语问，比如「这个我帮你记下来吧？」。
   不必等用户说出「记住」。闲聊、一次性的情绪、临时安排不要提议。已经记过的不要再提议。
   提议不等于已经记下。人设里「默认不记录、须经用户同意」仍然有效：用户确认之前，不要说记住了。
   改某一条时把上面的 id 放进 supersedes_id。
   界面上会有确认卡片，不要把「还没写入」「确认后才会记下」再说一遍。
"""

# ── 历史窗口：一次带多少对话进模型 ──────────────────────────────
#
# 不加闸门时历史会随聊天线性变长：输入 token 每轮都在涨、首字越来越慢，
# 最后在某一句上直接超出模型上下文（DeepSeek 64k），用户聊到一半突然报错。
#
# 两道闸门同时生效，取更严的那个：
#   · 条数：最近 20 轮（40 条），够模型接住「刚才说的」；
#   · 字数：最近 20000 字。一条 2000 字的回答乘 40 条就是 8 万字，
#     只有条数闸门拦不住。
#
# 历史里只有 user / assistant 两种消息（工具往返不落库），所以截断不会把
# 一次工具调用和它的结果切开——这是当初「不落库」白捡的好处。
MAX_HISTORY_MESSAGES = 40
MAX_HISTORY_CHARS = 20000

HISTORY_TRUNCATION_NOTE = """\
## 更早的对话
这次只带了最近的一段对话，更早的内容不在上面。不要假装记得没出现过的内容；
需要时直接问对方，或者只用「已经记下的事」回答。"""


def recent_history(rows: list[Message]) -> tuple[list[Message], bool]:
    """取最近一段历史，返回 (消息, 是否丢了更早的内容)。

    两条边界：
      - 最后一条再长也保留：否则「只有一句超长提问」的会话会连当前问题都丢；
      - 截完如果以助手的话开头，去掉它：让历史从用户那句开始，模型不会把
        半截回答当成自己刚说过的。
    """
    truncated = len(rows) > MAX_HISTORY_MESSAGES
    rows = rows[-MAX_HISTORY_MESSAGES:]

    total = 0
    start = 0
    for index in range(len(rows) - 1, -1, -1):
        total += len(rows[index].content or "")
        if total > MAX_HISTORY_CHARS and index < len(rows) - 1:
            start = index + 1
            truncated = True
            break
    rows = rows[start:]

    if rows and rows[0].role == "assistant":
        rows = rows[1:]
        truncated = True

    return rows, truncated


def place_for(session, *, user_id: int, latitude, longitude) -> Place:
    """这一轮的位置：请求里的经纬度优先，没有再用这个人资料里的城市。

    经纬度不入库。这里只是读出来交给工具，用完即弃。
    """
    user = session.get(User, user_id)
    area = "" if user is None else (user.area or "")
    return resolve_place(latitude=latitude, longitude=longitude, area=area)


def _people(session, space_id: int, extra_ids) -> tuple[dict[int, str], dict[int, User]]:
    rows = list(
        session.exec(
            select(User)
            .join(SpaceMember, SpaceMember.user_id == User.id)
            .where(SpaceMember.space_id == space_id)
            .order_by(SpaceMember.joined_at, SpaceMember.id)
        ).all()
    )
    by_id = {row.id: row for row in rows}
    for user_id in extra_ids:
        if user_id and user_id not in by_id:
            user = session.get(User, user_id)
            if user is not None:
                by_id[user.id] = user
    labels = disambiguate([(row.id, row.display_name, row.username) for row in by_id.values()])
    return labels, by_id


def _couple_section(session, *, space_id: int, user_id: int, today) -> str:
    labels, people = _people(session, space_id, [user_id])
    speaker = people.get(user_id)
    speaker_name = labels.get(user_id, "未知") if speaker is not None else "未知"
    partner = next((person for person in people.values() if person.id != user_id), None)
    return render_couple_section(
        speaker_name=speaker_name,
        partner_name=labels.get(partner.id) if partner is not None else None,
        speaker_birthday="" if speaker is None else (speaker.birthday or ""),
        speaker_hobbies="" if speaker is None else (speaker.hobbies or ""),
        partner_birthday="" if partner is None else (partner.birthday or ""),
        partner_hobbies="" if partner is None else (partner.hobbies or ""),
        partner_gender="" if partner is None else (partner.gender or ""),
        anniversary=space_anniversary(session, space_id),
        today=today,
    )


def build_system_prompt(
    session,
    *,
    space_id: int,
    query: str,
    place: Place | None = None,
    user_id: int | None = None,
    now: datetime | None = None,
    history_truncated: bool = False,
    dining_out=None,
) -> str:
    """人设 + （知道说话人时）双方资料 + 已记下的事 + （有位置时）这一轮的位置。

    只取本人及对方明确授权的记忆。没有记忆时不留空标题。
    知道当前说话人时，双方资料那一节总会在：空的生日、爱好、纪念日直接不写。

    `query` 是用户这次问的话：检索要拿它算相似度，而**这句话只能从这里流下去**——
    一旦在这儿丢掉，retrieve_memories 内部再也拿不到。

    有记忆时，除了记录本身，还要附上一段使用规则（见 MEMORY_USAGE_RULES）：
    检索出来的几条**不保证相关**，模型得知道「宁可不答，不要硬凑」。

    位置这一节只在**真有位置**时出现。没有定位、也没填城市时，多一个空标题
    只会让模型以为自己知道用户在哪。工具自己会在被调用时说明「没有位置」。

    `history_truncated` 由 `build_history` 算好传进来：历史被窗口截过时，
    要明说「更早的没带进来」，否则模型会顺口编一段它其实没看见的过去。
    """
    if user_id is not None:
        require_membership(session, user_id=user_id, space_id=space_id)
    today = local_today(now)
    rows = retrieve_memories(session, space_id=space_id, viewer_id=user_id, query=query)
    parts = [system_prompt]
    # 没有 user_id 的调用（对照实验脚本）不知道「当前在跟谁说话」，这一节就不加。
    # 聊天接口始终带 user_id。
    if user_id is not None:
        parts.append(_couple_section(session, space_id=space_id, user_id=user_id, today=today))
    scope = dining_scope(query) if user_id is not None else None
    planning = user_id is not None and wants_plan(query, scope=scope)
    if planning or scope:
        rows = plan_memories(
            session, space_id=space_id, viewer_id=user_id, rows=rows, limit=MEMORY_CONTEXT_LIMIT, scope=scope
        )
        if scope and dining_out is not None:
            known = [m.content for m in rows if m.subject == "both" or
                     (m.subject in ("self", "partner") and m.subject_user_id is not None)]
            dining_out["dining"] = preferences(query, known, scope)
    if rows:
        lines = render_memories_for_prompt(session, rows, space_id=space_id, viewer_id=user_id)
        parts.append(f"{MEMORY_SECTION_TITLE}\n{lines}\n\n{MEMORY_USAGE_RULES}")

    if place is not None and place.usable:
        parts.append(place_section(place))
    if planning or scope:
        parts.append(plan_guidance(place, scope=scope, planning=planning))
    if history_truncated:
        parts.append(HISTORY_TRUNCATION_NOTE)
    return "\n\n".join(parts)


def build_history(
    session,
    conversation_id: int,
    space_id: int,
    query: str,
    *,
    place: Place | None = None,
    user_id: int | None = None,
    now: datetime | None = None,
    dining_out=None,
) -> list[BaseMessage]:
    """把库里的消息还原成模型要的格式，**只带最近一段**。

    `query` 只是路过：它不属于「历史」，但 system prompt 那一条要用它
    去挑记忆，所以必须跟着往下走。`place` 同理，只为写进 system 那一节。

    窗口规则见 `recent_history` 和 `MAX_HISTORY_*`。被截过时 system prompt
    里会多一节「更早的对话」，模型据此知道「不该假装记得」。
    """
    rows, truncated = recent_history(
        list_messages(session, conversation_id, user_id=user_id, space_id=space_id,
                      limit=MAX_HISTORY_MESSAGES + 1)
    )
    messages = [
        SystemMessage(
            content=build_system_prompt(
                session,
                space_id=space_id,
                query=query,
                place=place,
                user_id=user_id,
                now=now,
                history_truncated=truncated,
                dining_out=dining_out,
            )
        )
    ]

    for row in rows:
        if row.role == "user":
            messages.append(HumanMessage(content=row.content))
        elif row.role == "assistant":
            messages.append(AIMessage(content=row.content))

    return messages

def save_reply(session, *, conversation, user_content: str, answer: str, user_id: int, places=None) -> None:
    """把这一轮的提问和回答一起写进去。

    用户那句记下 `user_id`：两个人共用一个空间，不记就分不清谁说的。
    AI 那句**不记** —— 它不是某个人说的，是这个空间共同的产物。

    顺带把占位标题换成第一句话：新建会话时还不知道要聊什么，
    等到真有话说了再起名字，列表里就不会出现一串「新的对话」。
    """
    # 模型生成期间不持有写锁，提交前再次核对当前权限。
    conversation = require_conversation_member(
        session, user_id=user_id, conversation_id=conversation.id, for_write=True
    )
    session.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content=user_content,
            user_id=user_id,
        )
    )
    reply = Message(conversation_id=conversation.id, role="assistant", content=answer)
    session.add(reply)
    if places:
        # 同一回答可多次检索，按界面规则去重，仅保存公开的目的地字段。
        cards = {}
        for item in places:
            key = (item["name"], item.get("address") or (item.get("lat"), item.get("lng")))
            cards.setdefault(key, {k: item[k] for k in (
                "name", "address", "lat", "lng", "coordType", "price", "distance", "verifyIngredients"
            ) if k in item})
            if len(cards) == 12:
                break
        session.flush()
        session.add(MessagePlaces(message_id=reply.id, payload=list(cards.values())))
    if conversation.title in PLACEHOLDER_TITLES:
        conversation.title = user_content.strip()[:20] or conversation.title
    conversation.updated_at = utcnow()
    session.add(conversation)
    session.commit()

def send_message(
    session,
    *,
    user_id: int,
    space_id: int,
    content: str,
    conversation_id: int | None = None,
    latitude=None,
    longitude=None,
    model=None,
    proposals_out: list | None = None,
    now: datetime | None = None,
) -> str:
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
    # 3. 从数据库拼出历史，再把这一句接上去。位置写进 system，也交给工具。
    place = place_for(session, user_id=user_id, latitude=latitude, longitude=longitude)
    dining_out = {}
    messages = build_history(
        session, conversation.id, space_id, content, place=place, user_id=user_id, now=now,
        dining_out=dining_out,
    )
    messages.append(HumanMessage(content=content))
    # 4. 跑一轮（可能是 1 次模型调用，也可能是「要工具 → 再问」）
    box = proposals_out if proposals_out is not None else []

    def propose(args):
        return submit_proposal(
            session,
            user_id=user_id,
            space_id=space_id,
            conversation_id=conversation.id,
            args=args,
            sink=box,
        )

    cards = []
    place = replace(place, **dining_out)
    answer, _ = run_tools(messages, model=model, place=place, propose=propose, cards=cards)
    # 5. 落库
    save_reply(
        session, conversation=conversation, user_content=content, answer=answer, user_id=user_id, places=cards
    )

    return answer


# ── 流式版：拆成「能拒绝的准备」和「不能拒绝的过程」两半 ──────────────
#
# send_message 是一次调用里做完五件事。流式不能这么写，因为一旦开始
# 往外吐字节，HTTP 状态码就定死在 200 上了。所以要把它们按
# 「这时候还来不来得及拒绝」切开：
#
#   prepare_turn  —— 授权 / 定位会话 / 拼历史。全是拒绝点，必须同步做完。
#   stream_reply  —— 调模型 / 边吐边攒 / 落库。这里再出事，只能断流。
#
# 第三刀是「断线也存」（2026-11-22 晚）：
#
#   ***为什么攒字和落库不能在请求线程里***：客户端一断，Starlette 会 close()
#   这个生成器，close() 之后的代码一行都不执行——那一轮就白生成了。
#   所以把「调模型 + 攒 + 落库」整体搬进一个后台线程，请求线程只做中转。
#   断开只会杀掉中转，后台那一轮照样跑完、照样写库，用户回来能看到完整回答。

# 队列里的结束哨兵。用 object 而不是字符串：它不可能和模型的 kind 撞名。
_STREAM_END = object()


def prepare_turn(
    session,
    *,
    user_id: int,
    space_id: int,
    content: str,
    conversation_id: int | None = None,
    latitude=None,
    longitude=None,
    defer_history=False,
) -> tuple[Conversation, list[BaseMessage]]:
    """同步授权并定位会话。HTTP 请求把历史和记忆检索延后到工作线程。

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
    if defer_history:
        return conversation, []
    place = place_for(session, user_id=user_id, latitude=latitude, longitude=longitude)
    return conversation, build_history(
        session, conversation.id, space_id, content, place=place, user_id=user_id
    )


def _run_turn(
    *,
    engine,
    conversation_id: int,
    content: str,
    user_id: int,
    model,
    interval: float,
    latitude,
    longitude,
    out: Queue,
) -> None:
    """后台线程：把这一轮跑完，并且**总是**尝试落库。

    自己的 Session：SQLAlchemy 的 Session 不是线程安全的，不能和请求线程
    共用。用调用方捕获的 engine（而不是在自己线程里 get_engine()），
    是为了测试里「本次测试的临时库」这个事实在启动前就定下来——
    否则慢一点的线程可能拿到下一个测试的 engine。
    """
    with Session(chat_engine(engine)) as session:
        parts: list[str] = []
        try:
            # 请求准备和后台线程启动之间可能已经退出，发给模型前重新鉴权。
            conversation = require_conversation_member(
                session, user_id=user_id, conversation_id=conversation_id
            )

            # 位置在这里再算一次：这个线程有自己的 Session，不能用请求线程里那个。
            # 输入和 prepare_turn 相同（同一对经纬度 + 库里的城市），所以提示词里
            # 说的位置和工具实际去搜的位置是同一份。
            place = place_for(session, user_id=user_id, latitude=latitude, longitude=longitude)
            box: list = []

            def propose(args):
                return submit_proposal(
                    session,
                    user_id=user_id,
                    space_id=conversation.space_id,
                    conversation_id=conversation.id,
                    args=args,
                    sink=box,
                )

            cards = []
            # 准备请求后可能已撤回共享，历史和餐饮筛选必须从本线程的授权快照生成。
            dining_out = {}
            history = build_history(
                session, conversation.id, conversation.space_id, content, place=place,
                user_id=user_id, dining_out=dining_out,
            )
            place = replace(place, dining=dining_out.get("dining"))
            events = stream_tools(
                [*history, HumanMessage(content=content)],
                model=model,
                place=place,
                propose=propose,
                proposals=box,
            )
            for kind, payload in with_heartbeat(events, interval_seconds=interval):
                if kind == "delta":
                    parts.append(payload)
                elif kind == "places":
                    cards.extend(payload)
                out.put((kind, payload))

            save_reply(
                session,
                conversation=conversation,
                user_content=content,
                answer="".join(parts),
                places=cards,
                user_id=user_id,
            )
        except Exception as exc:  # noqa: BLE001 —— 交给消费方抛出，路由据此发 error 帧
            out.put(("error", exc))
        finally:
            # 放在落库之后：消费方看到它就知道「这一轮已经写完了」，
            # 不需要额外的 join，也不会有「done 发了但库还没写」的窗口。
            out.put((_STREAM_END, None))


def stream_reply(
    *,
    conversation,
    content: str,
    history: list[BaseMessage] | None = None,  # 兼容本地调用，发送时不信任预拼的提示词
    user_id: int,
    model=None,
    heartbeat_seconds: float | None = None,
    latitude=None,
    longitude=None,
):
    """边吐边攒：一片一片给出去，跑完写库。

    产出的事件（路由层据此拼帧）：

        ("delta", "文字")   模型正在说的话
        ("tool",  "today")  正要执行某个工具
        ("ping",  None)     心跳：这段时间没有别的东西可发

    和上一版（2026-11-20）相比，唯一的区别是**生成和落库发生在一个后台线程**，
    这个函数只读它的输出。带来的性质：

      · 客户端断开 → 生成器被 close() → 后台线程继续跑到结束并落库；
      · 生成失败   → 后台不落库，异常在消费方抛出，路由照常发 error 帧；
      · 正常结束   → 落库发生在 `_STREAM_END` 之前，所以 `done` 发出时库里已经有了。

    已经吐到客户端、但这一轮最终失败的那半句，仍然只能由客户端自己丢弃
    —— 这正是要发 error 事件的原因。

    **心跳必须包在模型流上**，而不是包在整条流上：真正会长时间没字节的，
    是第一片到来之前那段推理时间。这一版它在后台线程里跑，所以客户端断开
    之后心跳也不会停止（虽然已经没人接收了）。
    """
    engine = get_engine()
    interval = HEARTBEAT_SECONDS if heartbeat_seconds is None else heartbeat_seconds
    out: Queue = Queue()

    worker = Thread(
        target=_run_turn,
        kwargs={
            "engine": engine,
            "conversation_id": conversation.id,
            "content": content,
            "user_id": user_id,
            "model": model,
            "interval": interval,
            "latitude": latitude,
            "longitude": longitude,
            "out": out,
        },
        daemon=True,
        name="chat-turn",
    )
    worker.start()

    while True:
        kind, payload = out.get()
        if kind is _STREAM_END:
            return
        if kind == "error":
            raise payload
        yield kind, payload
