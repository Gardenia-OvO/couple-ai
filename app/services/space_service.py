import secrets

from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.models import CoupleSpace, SpaceMember, Message, Conversation, User
from app.services.errors import (
    ConversationNotFound,
    InvalidInviteCode,
    NotSpaceMember,
    SpaceNotFound,
)

def require_membership(session,*, user_id: int, space_id: int):
    """校验用户是不是这个空间的成员。不是就抛异常，是就返回那条成员记录。"""
    # 1. 检查空间存不存在
    if session.get(CoupleSpace, space_id) is None:
        raise SpaceNotFound(f"情侣空间 {space_id} 不存在")
    # 2. 检查用户是不是空间内的成员
    member = session.exec(
        select(SpaceMember).where(
            SpaceMember.space_id == space_id,
            SpaceMember.user_id == user_id,
        )
    ).first()
    if member is None:
        raise NotSpaceMember(f"用户 {user_id} 不属于情侣空间 {space_id}")
    # 3. 都过了 → return 那条 SpaceMember
    return member

def list_messages(session, conversation_id: int) -> list[Message]:
    """按 id 升序取这个会话的全部消息"""
    return session.exec(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
    ).all()

# 会话还没说过话时的占位标题。第一句话落库时会被替换掉（见 chat_service.save_reply）。
# 「新的会话」是建表时的默认值，历史上已经写进过一些行，所以两个都算占位。
PLACEHOLDER_TITLES = {"", "新的对话", "新的会话"}

def _new_conversation(session, *, space_id: int, user_id: int, title: str) -> Conversation:
    conversation = Conversation(
        space_id=space_id,
        created_by=user_id,
        title=title,
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)    # ← 拿回数据库分配的 id
    return conversation

def create_conversation(session, *, user_id: int, space_id: int, title: str = "") -> Conversation:
    """新开一个会话（「新对话」按钮背后的那个动作）。

    先过成员校验再建：非成员能建出会话的话，会话表就成了别人空间的垃圾场。
    标题留空就先放占位符，等第一句话落库时补——前端不需要为了起标题多跑一趟。
    """
    require_membership(session, user_id=user_id, space_id=space_id)
    return _new_conversation(
        session,
        space_id=space_id,
        user_id=user_id,
        title=title.strip()[:20] or "新的对话",
    )

def get_or_create_conversation(
    session, *, space_id: int, user_id: int, title_seed: str, conversation_id: int | None = None
) -> Conversation:
    """定位这次要写进哪个会话。

    三种情况，优先级从高到低：
      ① 调用方点名了 conversation_id —— 用它，但必须属于这个空间；
      ② 没点名 —— 接着这个空间「最近在聊」的那个；
      ③ 一个都没有 —— 新建。

    ①的校验不能省：会话 id 是自增的，猜起来毫不费力。少了 space_id 这一比对，
    「属于另一个空间的会话」就会被接管，而那条路径不发 403、也不报错。
    """
    if conversation_id is not None:
        conversation = session.get(Conversation, conversation_id)
        # 不存在和「属于别的空间」都回 404：不能让人用 id 探测别人的会话存不存在
        if conversation is None or conversation.space_id != space_id:
            raise ConversationNotFound(f"会话 {conversation_id} 不存在")
        return conversation

    # 1. 查这个空间最近活跃的会话
    conversation = session.exec(
        select(Conversation)
        .where(Conversation.space_id == space_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    ).first()

    # 2. 有就返回
    if conversation is not None:
        return conversation

    # 3. 没有就新建（标题用第一句话的前 20 字）
    return _new_conversation(
        session,
        space_id=space_id,
        user_id=user_id,
        title=title_seed[:20] or "新的对话",
    )

def require_conversation_member(session, *, user_id: int, conversation_id: int) -> Conversation:
    """校验用户能不能读这个会话，通过则返回那条 Conversation。

    契约：
      - 会话不存在        → raise ConversationNotFound
      - 不是所属空间的成员 → raise NotSpaceMember（里面复用 require_membership）
      - 通过              → return 那条 Conversation

    形状上和 require_membership 对称：都是「校验 + 返回那条记录」，
    这样路由层拿到返回值后不需要再做任何查询。
    """
    # ① 取会话。变量名叫 conversation 装记录
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise ConversationNotFound(f"会话 {conversation_id} 不存在")

    # ② 反查所属空间，再复用空间那边的成员校验。
    #    不自己再写一遍的原因：require_membership 里还多查了「空间存不存在」，
    #    那是脏数据（space_id 指向已删空间）唯一的兜底。
    require_membership(session, user_id=user_id, space_id=conversation.space_id)

    # ③ 通过就把记录交出去，让调用方不用再查一次
    return conversation


def list_my_spaces(session, *, user_id: int) -> list[CoupleSpace]:
    """我加入的所有空间。

    约束：
      - 只能返回「我是成员」的空间，别人的一条都不能出现
      - 一次查询完成（不要先查成员表、再拿 id 逐条查空间）
    """
    # 形状分四段，读法：
    #   ① select(CoupleSpace)                 —— 我最后要拿到的是「空间」
    #   ② .join(SpaceMember, 连接条件)          —— 把会员表接进来，按「会员的 space_id = 空间的 id」对
    #   ③ .where(SpaceMember.user_id == 我)    —— 只保留我自己的那些会员行
    #   ④ session.exec(...).all()             —— 执行并取列表（SQLModel 查列表的固定尾巴）
    return session.exec(
        select(CoupleSpace)
        .join(SpaceMember, SpaceMember.space_id == CoupleSpace.id)
        .where(SpaceMember.user_id == user_id)
    ).all()


def list_conversations(session, *, user_id: int, space_id: int) -> list[Conversation]:
    """某个空间的会话列表，最近活跃在前。

    约束：
      - 先校验成员（复用 require_membership）：非成员要**抛异常**，不是返回空列表
      - 排序必须和 get_or_create_conversation 里那句一致。不一致的后果：
        界面上第一个会话，和真正被续写的那个会话，会是两个不同的东西
    """
    # ① 先过准入。注意这里不需要返回值——校验通过就够了
    require_membership(session, user_id=user_id, space_id=space_id)

    # ② 再查。排序和 get_or_create_conversation 一字不差
    return session.exec(
        select(Conversation)
        .where(Conversation.space_id == space_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    ).all()


def list_messages_page(
    session, *, user_id: int, conversation_id: int, limit: int, offset: int
) -> tuple[list[Message], bool]:
    """一页消息 + 是否还有下一页。

    约束：
      - 先准入（会话不存在 / 不是成员，两条都要走到）
      - **只查一次数据库**就要得出 has_more，不允许「先 count(*) 再查一页」
      - 返回 (本页消息, 是否还有下一页)，本页最多 limit 条
    """
    # ① 准入：会话不存在 → ConversationNotFound；不是成员 → NotSpaceMember
    require_conversation_member(session, user_id=user_id, conversation_id=conversation_id)

    # ② 只查一次：要 limit 条，却查 limit+1 条。
    #    多出来的那条不用来返回，只用来回答「后面还有没有」。
    rows = session.exec(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()

    # ③ 查到 limit+1 条 = 后面还有；否则这就是最后一页
    has_more = len(rows) > limit
    return rows[:limit], has_more

# ── 空间的生命周期（第五天）────────────────────────────────────
#
# 之前所有「空间」都是脚本/测试直接写库造出来的。这一段补上真实用户
# 走得到的那条路：建空间 → 拿到邀请码 → 另一个人凭码加入。
#
# 邀请码用「可读码」而不是 token_urlsafe：它是给人转述的（"你把码发我"），
# 所以去掉了 0/O/1/I 这些手写易混的字符。

INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # 32 个字符，去掉了 0 O 1 I
INVITE_LEN = 8
INVITE_MAX_RETRY = 3


def _new_invite_code() -> str:
    """随机生成一串邀请码（不查重）。

    用 secrets 而不是 random：random 的序列可预测，不能拿来生成凭证。
    """
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_LEN))


def create_space(session, *, user_id: int, spacename: str) -> CoupleSpace:
    """建一个空间，创建者自动成为 owner。

    约束：
      - 邀请码唯一，撞了就换一个重试，最多 INVITE_MAX_RETRY 次
      - **撞了之后必须 session.rollback()**，否则这个 session 后面全废
        （抛过 IntegrityError 的事务处于不可用状态，不 rollback 之后所有语句都会报错）
      - 失败要抛出明确的异常（撞满次数就别再硬试）
    """
    for _ in range(INVITE_MAX_RETRY):
        space = CoupleSpace(
            spacename=spacename,
            invite_code=_new_invite_code(),
            created_by=user_id,
        )
        session.add(space)
        try:
            # flush 而不 commit：INSERT 发出去、自增 id 填上，但事务还开着。
            # 成员那条也放进同一个事务，于是「有空间、没 owner」这个中间态不可能出现。
            session.flush()
            session.add(SpaceMember(space_id=space.id, user_id=user_id, role="owner"))
            session.commit()
        except IntegrityError:
            # 注意 except 包住了 flush 和 commit 两句：撞码发生在 flush，不在 commit。
            session.rollback()
            continue
        session.refresh(space)
        return space

    # 撞满次数还失败，说明不是运气问题（字母表被改坏、长度被改成 1 之类），
    # 必须让错误冒出来，而不是静默地建一个邀请码为空的烂空间。
    raise RuntimeError(
        f"邀请码连续 {INVITE_MAX_RETRY} 次重复，请检查 INVITE_ALPHABET / INVITE_LEN 是否被改动"
    )


def join_space(session, *, user_id: int, invite_code: str) -> tuple[CoupleSpace, bool]:
    """凭邀请码加入空间。返回 (空间, 是不是这次新加入的)。

    约束：
      - 码查不到 → raise InvalidInviteCode
      - **幂等**：已经是成员 → 直接返回 (空间, False)，不报错、不重复插
      - 新加入 → 建 SpaceMember(role="partner")，返回 (空间, True)
    """
    code = invite_code.strip().upper()

    space = session.exec(select(CoupleSpace).where(CoupleSpace.invite_code == code)).first()
    if space is None:
        raise InvalidInviteCode(f"邀请码 {invite_code!r} 无效")

    already = session.exec(
        select(SpaceMember).where(
            SpaceMember.space_id == space.id,
            SpaceMember.user_id == user_id,
        )
    ).first()
    if already is not None:
        return space, False          # 幂等：第二次点「加入」不该报错

    session.add(SpaceMember(space_id=space.id, user_id=user_id, role="partner"))
    try:
        session.commit()
    except IntegrityError:
        # 两个人同时点「加入」时，上面那次查询都看到「不在」，
        # 于是都来插 —— 唯一约束会挡住第二条。这里把它也当作「已经在里面」处理，
        # 结果仍然是幂等的。
        session.rollback()
        return space, False

    return space, True


def list_members(session, *, user_id: int, space_id: int) -> list[tuple[SpaceMember, User]]:
    """空间的成员列表，每条是 (成员关系, 用户)。

    约束：
      - 先校验请求者是成员（复用 require_membership），非成员不许看花名册
      - 花名册要显示「谁」，而 username 在 users 表上 —— 又是一次 join
    """
    require_membership(session, user_id=user_id, space_id=space_id)

    rows = session.exec(
        select(SpaceMember, User)
        .join(User, User.id == SpaceMember.user_id)
        .where(SpaceMember.space_id == space_id)
        .order_by(SpaceMember.joined_at, SpaceMember.id)
    ).all()
    return [(member, user) for member, user in rows]
