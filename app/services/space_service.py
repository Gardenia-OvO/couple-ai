import secrets
from datetime import date

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.ai import vector_store
from app.models import (
    Conversation, CoupleSpace, LegacySpaceProfile, Message, MessagePlaces, SpaceLifecycle, SpaceMember, User, utcnow,
)
from app.services.conversation_access import owned_conversation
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


def _not_archived(space_id):
    # 异常恢复时即使旧成员行重新出现，封存标记仍阻止授权。
    return ~select(SpaceLifecycle.space_id).where(
        SpaceLifecycle.space_id == space_id, SpaceLifecycle.archived_at.is_not(None)
    ).exists()


def _lock_space(session, space_id: int) -> None:
    # 与退出和重新配对串行。SQLite 忽略 FOR UPDATE，用不改值的写操作取得写锁。
    session.exec(update(CoupleSpace).where(
        CoupleSpace.id == space_id
    ).values(id=CoupleSpace.id))


def require_membership(session, *, user_id: int, space_id: int, for_write: bool = False) -> SpaceMember:
    """写入时在当前事务锁住关系，防止校验后退出或复用旧成员 ID。"""
    if for_write:
        _lock_space(session, space_id)
    if session.get(CoupleSpace, space_id) is None:
        raise SpaceNotFound(f"情侣空间 {space_id} 不存在")
    query = select(SpaceMember).where(
        SpaceMember.space_id == space_id, SpaceMember.user_id == user_id, _not_archived(space_id)
    )
    if for_write:
        query = query.with_for_update()
    member = session.exec(query).first()
    if member is None:
        raise NotSpaceMember(f"用户 {user_id} 不属于情侣空间 {space_id}")
    return member


def list_messages(
    session, conversation_id: int, limit: int | None = None, *,
    user_id: int | None = None, space_id: int | None = None,
) -> list[Message]:
    """只读仍在空间中的本人历史，缺少身份时不向模型提供消息。

    给了 `limit` 就只要**最近** limit 条（先从数据库倒序取，再翻回升序）：
    历史窗口只需要最后一段，没必要把一个几千条的会话整份读进内存。
    调用方多取一条（limit+1）就能判断「后面还有没有被截掉的」。
    """
    if user_id is None:
        return []
    allowed = (
        select(Conversation.id)
        .join(SpaceMember, SpaceMember.space_id == Conversation.space_id)
        .where(
            Conversation.id == conversation_id,
            SpaceMember.user_id == user_id,
            _not_archived(Conversation.space_id),
            owned_conversation(user_id, allow_empty=False),
        )
    )
    if space_id is not None:
        allowed = allowed.where(Conversation.space_id == space_id)
    query = select(Message).where(Message.conversation_id == allowed.scalar_subquery())
    if limit is None:
        return session.exec(query.order_by(Message.id)).all()

    rows = session.exec(query.order_by(Message.id.desc()).limit(limit)).all()
    return list(reversed(rows))

# 会话还没说过话时的占位标题。第一句话落库时会被替换掉（见 chat_service.save_reply）。
# 「新的会话」是建表时的默认值，历史上已经写进过一些行，所以两个都算占位。
PLACEHOLDER_TITLES = {"", "新的对话", "新的会话"}

def _new_conversation(session, *, space_id: int, user_id: int, title: str) -> Conversation:
    require_membership(session, user_id=user_id, space_id=space_id, for_write=True)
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
    query = select(Conversation).where(
        Conversation.space_id == space_id, _not_archived(space_id), owned_conversation(user_id)
    )
    if conversation_id is not None:
        conversation = session.exec(query.where(Conversation.id == conversation_id)).first()
        if conversation is None:
            raise ConversationNotFound(f"会话 {conversation_id} 不存在")
        return conversation

    # 1. 只接着「我自己」最近活跃的会话。另一半的会话不在这里。
    #    created_by 为空的老会话也不接着：归属判断不了，就不能让人接着聊。
    conversation = session.exec(
        query.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(1)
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

def require_conversation_member(
    session, *, user_id: int, conversation_id: int, for_write: bool = False
) -> Conversation:
    """校验用户能不能读这个会话，通过则返回那条 Conversation。

    契约：
      - 会话不存在        → raise ConversationNotFound
      - 不是所属空间的成员 → raise NotSpaceMember（里面复用 require_membership）
      - 通过              → return 那条 Conversation

    形状上和 require_membership 对称：都是「校验 + 返回那条记录」，
    这样路由层拿到返回值后不需要再做任何查询。
    """
    # 成员校验前只查询所属空间，不读取标题。
    space_id = session.exec(
        select(Conversation.space_id).where(Conversation.id == conversation_id)
    ).first()
    if space_id is None:
        raise ConversationNotFound(f"会话 {conversation_id} 不存在")

    # ② 不是这个空间的成员：403。和「会话不存在」分开，沿用原来的空间边界。
    require_membership(session, user_id=user_id, space_id=space_id, for_write=for_write)

    # ③ 是成员，但会话不是这个人的（或还没能判断归属）：按不存在处理。
    #    不返回 403，否则另一半就知道「有这么一个会话，只是不让你看」。
    conversation = session.exec(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.space_id == space_id,
            owned_conversation(user_id),
        )
    ).first()
    if conversation is None:
        raise ConversationNotFound(f"会话 {conversation_id} 不存在")

    return conversation


def list_my_spaces(session, *, user_id: int) -> list[CoupleSpace]:
    """我加入的所有空间。

    约束：
      - 只能返回「我是成员」的空间，别人的一条都不能出现
      - 先关联成员表筛选空间，再按关系登记状态返回可见资料
    """
    # 形状分四段，读法：
    #   ① select(CoupleSpace)                 —— 我最后要拿到的是「空间」
    #   ② .join(SpaceMember, 连接条件)          —— 把会员表接进来，按「会员的 space_id = 空间的 id」对
    #   ③ .where(SpaceMember.user_id == 我)    —— 只保留我自己的那些会员行
    #   ④ session.exec(...).all()             —— 执行并取列表（SQLModel 查列表的固定尾巴）
    spaces = session.exec(
        select(CoupleSpace)
        .join(SpaceMember, SpaceMember.space_id == CoupleSpace.id)
        .where(SpaceMember.user_id == user_id, _not_archived(CoupleSpace.id))
    ).all()
    return [_space_view(session, space) for space in spaces]


def list_conversations(session, *, user_id: int, space_id: int) -> list[Conversation]:
    """这个人在这个空间里的会话，最近活跃在前。另一半的会话不在里面。

    约束：
      - 先校验成员（复用 require_membership）：非成员要**抛异常**，不是返回空列表
      - 会话归属与所有发言者都得吻合。空会话、混合或未知归属的会话都不列
      - 排序必须和 get_or_create_conversation 里那句一致
    """
    # ① 先过准入。注意这里不需要返回值——校验通过就够了
    require_membership(session, user_id=user_id, space_id=space_id)

    # ② 再查。排序和 get_or_create_conversation 一字不差。
    #
    #    只列「有话的会话」：新会话在说第一句话之前只是一条占位记录，
    #    出现在侧边栏历史里就是一条空条目。过滤放在服务层，所有客户端都受益，
    #    也不依赖调用方记得「发完第一句再刷新」。
    return session.exec(
        select(Conversation)
        .where(
            Conversation.space_id == space_id,
            owned_conversation(user_id, allow_empty=False),
        )
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    ).all()


def list_messages_page(
    session, *, user_id: int, conversation_id: int, limit: int, offset: int, latest: bool = False
) -> tuple[list[tuple[Message, list[dict]]], bool]:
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
        select(Message, MessagePlaces.payload)
        .outerjoin(MessagePlaces, MessagePlaces.message_id == Message.id)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc() if latest else Message.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()

    # ③ 查到 limit+1 条 = 后面还有；否则这就是最后一页
    has_more = len(rows) > limit
    page = [(message, cards or []) for message, cards in rows[:limit]]
    if latest:
        page.reverse()  # 手机从末尾向前翻页，每页内部仍然按时间正序显示。
    return page, has_more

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


def _lock_account(session, user_id: int) -> None:
    # 同账号跨空间的创建和加入也必须串行。SQLite 忽略 FOR UPDATE，
    # 用不改变字段值的写语句先取得写锁，MySQL 则锁定对应的用户行。
    session.exec(update(User).where(User.id == user_id).values(id=User.id))


def _space_ids(session, user_id: int) -> list[int]:
    # MySQL 事务可能已有读快照，锁定读取得最新成员关系。
    return session.exec(
        select(SpaceMember.space_id).where(SpaceMember.user_id == user_id).with_for_update()
    ).all()


_ALREADY_JOINED = "一个账号只能加入一个情侣空间，请先在「空间资料」退出当前空间"


def create_space(session, *, user_id: int, spacename: str) -> CoupleSpace:
    """建一个空间，创建者自动成为 owner。

    约束：
      - 邀请码唯一，撞了就换一个重试，最多 INVITE_MAX_RETRY 次
      - **撞了之后必须 session.rollback()**，否则这个 session 后面全废
        （抛过 IntegrityError 的事务处于不可用状态，不 rollback 之后所有语句都会报错）
      - 失败要抛出明确的异常（撞满次数就别再硬试）
    """
    for _ in range(INVITE_MAX_RETRY):
        _lock_account(session, user_id)
        if _space_ids(session, user_id):
            raise AlreadyInFullSpace(_ALREADY_JOINED)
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
            session.add(SpaceLifecycle(space_id=space.id))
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
    """同一个邀请码重复加入仍然成功。新配对要求双方都没有其他空间。"""
    code = invite_code.strip().upper()
    _lock_account(session, user_id)
    space = session.exec(
        select(CoupleSpace).where(CoupleSpace.invite_code == code).with_for_update()
    ).first()
    if space is None:
        raise InvalidInviteCode("邀请码无效")

    lifecycle = session.exec(
        select(SpaceLifecycle).where(SpaceLifecycle.space_id == space.id).with_for_update()
    ).first()
    if lifecycle is not None and lifecycle.archived_at is not None:
        raise InvalidInviteCode("邀请码无效")

    mine = _space_ids(session, user_id)
    if space.id in mine:
        return _space_view(session, space), False
    if mine:
        raise AlreadyInFullSpace(_ALREADY_JOINED)

    members = session.exec(
        select(SpaceMember.user_id).where(SpaceMember.space_id == space.id).with_for_update()
    ).all()
    if len(members) >= MAX_SPACE_MEMBERS:
        raise SpaceFull("这个空间已经有两个人了")
    # 保留旧版多空间记录，禁止通过旧邀请码继续配对。
    if any(len(_space_ids(session, member)) > 1 for member in members):
        raise SpaceFull("这个空间暂时无法配对，请对方先处理已有空间")

    if not members:
        raise InvalidInviteCode("邀请码无效")
    if lifecycle is None:
        # 老版退出时不会换码。旧单人空间无法区分首次配对与上段关系遗留。
        raise InvalidInviteCode("旧版单人空间的邀请码已停用，请对方退出后新建空间再邀请")

    session.add(SpaceMember(space_id=space.id, user_id=user_id, role="partner"))
    session.commit()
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
    """一次事务结束整段关系。返回退出者是否为原空间最后一人。

    完整保留原空间及其历史，不再有活跃成员，也不能凭旧码重新加入。
    留下的人获得空白单人空间。旧版多空间账号已有其他空间时不再补建。
    """
    for attempt in range(INVITE_MAX_RETRY):
        try:
            # 与加入同序锁定空间，再读全体成员。
            _lock_space(session, space_id)
            if session.get(CoupleSpace, space_id) is None:
                raise SpaceNotFound(f"情侣空间 {space_id} 不存在")
            members = session.exec(
                select(SpaceMember).where(SpaceMember.space_id == space_id)
                .order_by(SpaceMember.id).with_for_update()
            ).all()
            if not any(member.user_id == user_id for member in members):
                raise NotSpaceMember(f"用户 {user_id} 不属于情侣空间 {space_id}")

            record = session.get(SpaceLifecycle, space_id) or SpaceLifecycle(space_id=space_id)
            if record.archived_at is not None:
                raise NotSpaceMember("该空间已封存")
            record.archived_at = utcnow()
            record.archived_members = [
                {"user_id": m.user_id, "role": m.role, "joined_at": m.joined_at.isoformat()}
                for m in members
            ]
            session.add(record)
            others = [m.user_id for m in members if m.user_id != user_id]
            for member in members:
                session.delete(member)  # 原关系双方的提醒随成员外键一起失效。
            session.flush()
            for uid in others:
                if _space_ids(session, uid):
                    continue
                fresh = CoupleSpace(spacename="我的空间", invite_code=_new_invite_code(), created_by=uid)
                session.add(fresh)
                session.flush()
                session.add(SpaceLifecycle(space_id=fresh.id))
                session.add(SpaceMember(space_id=fresh.id, user_id=uid, role="owner"))
            session.commit()
            break
        except IntegrityError:
            session.rollback()
            if attempt == INVITE_MAX_RETRY - 1:
                raise
        except Exception:
            session.rollback()
            raise

    # 即使派生索引暂不可用，读取仍受数据库里当前成员关系的限制。
    try:
        vector_store.replace_space(space_id, [])
    except Exception:
        pass
    return not others


# ── 空间资料（情侣双方共享）────────────────────────────────────
#

def _current_profile(session, space: CoupleSpace) -> CoupleSpace | LegacySpaceProfile:
    lifecycle = session.get(SpaceLifecycle, space.id)
    if lifecycle is not None:
        if lifecycle.archived_at is not None:
            raise NotSpaceMember("该空间已封存")
        return space

    # 旧版空间可反复换人，原资料没有修改时间或成员快照。按成员行及账号
    # 绑定重新填写的资料，避免 SQLite 重用已删除的成员行 ID 时认错人。
    members = session.exec(
        select(SpaceMember.id, SpaceMember.user_id)
        .where(SpaceMember.space_id == space.id).order_by(SpaceMember.id)
    ).all()
    if not 1 <= len(members) <= MAX_SPACE_MEMBERS:
        raise NotSpaceMember("空间成员关系异常")
    roster = ",".join(f"{mid}:{uid}" for mid, uid in members)
    return session.get(LegacySpaceProfile, (space.id, roster)) or LegacySpaceProfile(
        space_id=space.id, roster=roster
    )


def _space_view(session, space: CoupleSpace) -> CoupleSpace:
    profile = _current_profile(session, space)
    if profile is space:
        return space
    # 单独投影，绝不在 ORM 原行上清空字段或向外返回旧邀请码。
    return CoupleSpace(
        id=space.id, spacename=profile.spacename, anniversary=profile.anniversary,
        description=profile.description, invite_code="", created_at=space.created_at,
    )


def space_anniversary(session, space_id: int) -> str:
    space = session.get(CoupleSpace, space_id)
    if space is None:
        return ""
    try:
        return _current_profile(session, space).anniversary or ""
    except NotSpaceMember:
        return ""


def get_space(session, *, user_id: int, space_id: int) -> CoupleSpace:
    """取一个空间，顺带过成员校验。不存在 404，不是成员 403。"""
    require_membership(session, user_id=user_id, space_id=space_id)
    return _space_view(session, session.get(CoupleSpace, space_id))


def update_space(session, *, user_id: int, space_id: int, changes: dict) -> CoupleSpace:
    """改空间资料。只处理 `changes` 里出现的字段。

    `payload.model_dump(exclude_unset=True)` 的语义：没提交的不动；
    `anniversary` / `description` 传空串表示清空。
    """
    require_membership(session, user_id=user_id, space_id=space_id, for_write=True)
    original = session.get(CoupleSpace, space_id)
    space = _current_profile(session, original)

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
    return get_space(session, user_id=user_id, space_id=space_id)
