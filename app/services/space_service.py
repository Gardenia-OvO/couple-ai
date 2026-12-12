import secrets
from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.ai import vector_store
from app.models import CoupleSpace, SpaceMember, Message, Conversation, Memory, MemoryProposal, User
from app.services.errors import (
    AlreadyInFullSpace,
    ConversationNotFound,
    InvalidInviteCode,
    InvalidProfile,
    NotSpaceMember,
    SpaceFull,
    SpaceNotFound,
)

# 情侣空间是二人空间：满了就不再收人。前端的「邀请码」也按这个数隐藏。
MAX_SPACE_MEMBERS = 2

SPACE_NAME_RULE = "空间名称 1–30 个字符"
DESCRIPTION_MAX = 200
ANNIVERSARY_RULE = "纪念日格式应为 YYYY-MM-DD"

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

def list_messages(
    session, conversation_id: int, limit: int | None = None
) -> list[Message]:
    """按 id 升序取消息。

    给了 `limit` 就只要**最近** limit 条（先从数据库倒序取，再翻回升序）：
    历史窗口只需要最后一段，没必要把一个几千条的会话整份读进内存。
    调用方多取一条（limit+1）就能判断「后面还有没有被截掉的」。
    """
    query = select(Message).where(Message.conversation_id == conversation_id)
    if limit is None:
        return session.exec(query.order_by(Message.id)).all()

    rows = session.exec(query.order_by(Message.id.desc()).limit(limit)).all()
    return list(reversed(rows))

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
    """定位这次要写进哪个会话。会话属于创建它的那个人，不是整个空间。

    三种情况，优先级从高到低：
      ① 调用方点名了 conversation_id —— 必须属于这个空间，并且是这个人自己的；
      ② 没点名 —— 接着这个人自己最近在聊的那个；
      ③ 一个都没有 —— 新建，created_by 记成这个人。

    ①对不上就 404，不说「这是别人的」。会话 id 是自增的，另一半猜得到。
    """
    if conversation_id is not None:
        conversation = session.get(Conversation, conversation_id)
        # 不存在、属于别的空间、或不是这个人自己的会话，都回 404。
        # 另一半猜到 id 也不该知道「有这么一个会话」。
        if (
            conversation is None
            or conversation.space_id != space_id
            or conversation.created_by != user_id
        ):
            raise ConversationNotFound(f"会话 {conversation_id} 不存在")
        return conversation

    # 1. 只接着「我自己」最近活跃的会话。另一半的会话不在这里。
    #    created_by 为空的老会话也不接着：归属判断不了，就不能让人接着聊。
    conversation = session.exec(
        select(Conversation)
        .where(Conversation.space_id == space_id, Conversation.created_by == user_id)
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

    # ② 不是这个空间的成员：403。和「会话不存在」分开，沿用原来的空间边界。
    require_membership(session, user_id=user_id, space_id=conversation.space_id)

    # ③ 是成员，但会话不是这个人的（或还没能判断归属）：按不存在处理。
    #    不返回 403，否则另一半就知道「有这么一个会话，只是不让你看」。
    if conversation.created_by != user_id:
        raise ConversationNotFound(f"会话 {conversation_id} 不存在")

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
    """这个人在这个空间里的会话，最近活跃在前。另一半的会话不在里面。

    约束：
      - 先校验成员（复用 require_membership）：非成员要**抛异常**，不是返回空列表
      - 只列 created_by 是这个人的会话。归属为空的老会话谁也不列
      - 排序必须和 get_or_create_conversation 里那句一致
    """
    # ① 先过准入。注意这里不需要返回值——校验通过就够了
    require_membership(session, user_id=user_id, space_id=space_id)

    # ② 再查。排序和 get_or_create_conversation 一字不差。
    #
    #    只列「有话的会话」：新会话在说第一句话之前只是一条占位记录，
    #    出现在侧边栏历史里就是一条空条目。过滤放在服务层，所有客户端都受益，
    #    也不依赖调用方记得「发完第一句再刷新」。
    has_message = (
        select(Message.id)
        .where(Message.conversation_id == Conversation.id)
        .exists()
    )
    return session.exec(
        select(Conversation)
        .where(
            Conversation.space_id == space_id,
            Conversation.created_by == user_id,
            has_message,
        )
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


def count_members(session, *, space_id: int) -> int:
    """这个空间现在有几个人。二人空间的上限判断和界面上的「1/2」都用它。"""
    return len(
        session.exec(select(SpaceMember.id).where(SpaceMember.space_id == space_id)).all()
    )


def join_space(session, *, user_id: int, invite_code: str) -> tuple[CoupleSpace, bool]:
    """凭邀请码加入空间。返回 (空间, 是不是这次新加入的)。

    约束（顺序就是用户会遇到的顺序）：
      - 码查不到 → raise InvalidInviteCode
      - **幂等**：已经是成员 → 直接返回 (空间, False)，不报错、不重复插
      - 自己已经在一个满员空间里 → raise AlreadyInFullSpace
        （必须先退出当前空间，再加别人的）
      - 目标空间已经有两个人 → raise SpaceFull（情侣空间只坐两个人）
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

    # 「自身所在空间内已经有两个人时，不能加入他人空间」：
    # 一个人可以因为历史原因留着多个空间，但只要其中一个已经满员，
    # 就不允许再往别的空间里加——否则界面上的「当前空间」会越滚越多。
    my_memberships = session.exec(
        select(SpaceMember).where(SpaceMember.user_id == user_id)
    ).all()
    for membership in my_memberships:
        if count_members(session, space_id=membership.space_id) >= MAX_SPACE_MEMBERS:
            raise AlreadyInFullSpace(
                "你已经在一个满员的情侣空间里，先在「空间资料」退出当前空间再加入"
            )

    if count_members(session, space_id=space.id) >= MAX_SPACE_MEMBERS:
        raise SpaceFull("这个空间已经有两个人了")

    session.add(SpaceMember(space_id=space.id, user_id=user_id, role="partner"))
    try:
        # flush 之后再数一次：两个人同时点「加入」时，上面那次查询都看到「还有位置」，
        # 只靠插入前的检查会双双成功。插入后如果实际人数超了，就回滚这一条。
        session.flush()
        if count_members(session, space_id=space.id) > MAX_SPACE_MEMBERS:
            session.rollback()
            raise SpaceFull("这个空间已经有两个人了")
        session.commit()
    except IntegrityError:
        # 同一个人同时点两次「加入」：唯一约束会挡住第二条。按幂等处理。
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


def leave_space(session, *, user_id: int, space_id: int) -> bool:
    """退出当前空间。返回「这个空间是不是被删掉了」。

    规则：
      - 不是成员 → 403（NotSpaceMember），复用 require_membership
      - 还有别人 → 只删自己那条成员关系，对话/记忆留给留下的人
      - 最后一个人退出 → 空间和它的对话、消息、记忆一起删掉，
        不留一个谁也进不去的空壳
    """
    member = require_membership(session, user_id=user_id, space_id=space_id)
    space = session.get(CoupleSpace, space_id)

    session.delete(member)
    session.flush()          # 先把成员删掉，再数剩下几个人

    if count_members(session, space_id=space_id) > 0:
        session.commit()
        return False

    # 最后一个人：清掉这个空间的所有从属数据。
    #
    # 这里必须**分三段 flush**，不能一把全 `session.delete()` 再 commit：
    # SQLAlchemy 的删除顺序是按 `relationship()` 排的，而本项目的模型里
    # 一个关系都没声明（只有外键列）。没有关系可依时，它会把父表先删掉——
    # 表现就是 `DELETE FROM couple_spaces` 先发出去，子表还在，外键报错。
    #
    # 顺序：消息（挂在会话上）→ 会话和记忆（挂在空间上）→ 空间。
    # 提议表外键指着会话和记忆，必须先于这两者删掉。
    for proposal in session.exec(
        select(MemoryProposal).where(MemoryProposal.space_id == space_id)
    ).all():
        session.delete(proposal)
    session.flush()

    conversations = session.exec(
        select(Conversation).where(Conversation.space_id == space_id)
    ).all()
    for conversation in conversations:
        for message in session.exec(
            select(Message).where(Message.conversation_id == conversation.id)
        ).all():
            session.delete(message)
    session.flush()

    for conversation in conversations:
        session.delete(conversation)
    for memory in session.exec(select(Memory).where(Memory.space_id == space_id)).all():
        session.delete(memory)
    session.flush()

    session.delete(space)
    session.commit()

    # 向量索引是派生数据，删空间时也要清掉，否则被删空间的记忆 id 会一直留在
    # Chroma 里。清失败不影响「空间已删」这个事实，下次重建索引也不会把它加回来。
    try:
        vector_store.replace_space(space_id, [])
    except Exception:
        pass
    return True


# ── 空间资料（情侣双方共享）────────────────────────────────────
#
# 空间资料不是某一个人的：纪念日、简介写在 CoupleSpace 上，两个人
# 打开看到的是同一份。谁都能改——这是两个人的空间，不该只有创建者能编辑。

def get_space(session, *, user_id: int, space_id: int) -> CoupleSpace:
    """取一个空间，顺带过成员校验。不存在 404，不是成员 403。"""
    require_membership(session, user_id=user_id, space_id=space_id)
    return session.get(CoupleSpace, space_id)


def update_space(session, *, user_id: int, space_id: int, changes: dict) -> CoupleSpace:
    """改空间资料。只处理 `changes` 里出现的字段。

    `payload.model_dump(exclude_unset=True)` 的语义：没提交的不动；
    `anniversary` / `description` 传空串表示清空。
    """
    space = get_space(session, user_id=user_id, space_id=space_id)

    if "spacename" in changes:
        name = (changes["spacename"] or "").strip()
        if not name or len(name) > 30:
            raise InvalidProfile(SPACE_NAME_RULE)
        space.spacename = name

    if "anniversary" in changes:
        value = (changes["anniversary"] or "").strip()
        if value:
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise InvalidProfile(ANNIVERSARY_RULE) from exc
        space.anniversary = value

    if "description" in changes:
        text = (changes["description"] or "").strip()
        if len(text) > DESCRIPTION_MAX:
            raise InvalidProfile(f"空间简介最多 {DESCRIPTION_MAX} 个字符")
        space.description = text

    session.add(space)
    session.commit()
    session.refresh(space)
    return space
