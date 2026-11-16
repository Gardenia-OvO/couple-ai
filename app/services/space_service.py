from sqlmodel import select

from app.models import CoupleSpace, SpaceMember, Message, Conversation
from app.services.errors import ConversationNotFound, NotSpaceMember, SpaceNotFound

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

def get_or_create_conversation(session, *, space_id: int, user_id: int, title_seed: str) -> Conversation:
    """拿到这个空间「最近在聊」的会话；没有就新建一个"""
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
    conversation = Conversation(
        space_id=space_id,
        created_by=user_id,
        title=title_seed[:20] or "新的对话",
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)    # ← 拿回数据库分配的 id
    return conversation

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