"""长期记忆：私人记录和当前关系内明确共享的记录。

共享只授予查看权，修改、删除和提议替换均由原记录者操作。

检索部分只在 `retrieve_memories` 一个函数里：从「全取最近 N 条」
换成「相关的 + 最近的」，调用方一行都没动 —— 接缝留对了。

向量索引（Chroma）是**派生数据**，不是第二份真相：正文永远以 `memories` 表为准，
索引只在检索前按需对齐。所以「建了记忆却在索引里查不到」不可能长期存在，
除非数据库本身的写入没提交。
"""

import hashlib
import json

from sqlmodel import select

from app.ai import vector_store
from app.ai.couple_prompt import (
    SUBJECT_BOTH,
    SUBJECT_PARTNER,
    SUBJECT_SELF,
    SUBJECT_UNSPECIFIED,
    about_text,
    canonicalize_subject,
    render_memory_line,
)
from app.models import Memory, MemoryProposal, MemoryReplacement, SpaceMember, User
from app.services.errors import InvalidProfile, MemoryConflict, MemoryNotFound, NotMemoryOwner, ProposalNotFound
from app.services.memory_access import indexable_memories, visible_memories, visible_proposals
from app.services.space_service import require_conversation_member, require_membership

CATEGORIES = ("饮食", "纪念日", "喜好", "习惯", "其他")
MEMORY_CONTENT_MAX = 500

# 一个空间最多带多少条记忆进 prompt —— 这是成本上限，不是检索参数。
MEMORY_CONTEXT_LIMIT = 20

# 按相关度取几条。
MEMORY_TOP_K = 5

# 再按时间兜几条。
#
# 为什么不能只要「相关」：语义相关和重要是两件事。「纪念日是 5 月 20 日」
# 和「今晚点什么外卖」毫不相关，但它们句句都该在。纯相似度会把这类
# 记忆永久挡在外面，所以留一条按时间进的后门。
MEMORY_RECENT_N = 5


def list_memories(session, *, user_id: int, space_id: int) -> list[Memory]:
    """这个空间记住的全部内容，最近的在前。"""
    require_membership(session, user_id=user_id, space_id=space_id)
    return session.exec(
        visible_memories(space_id, user_id)
        .order_by(Memory.created_at.desc(), Memory.id.desc())
    ).all()


def _clean_category(category: str | None) -> str:
    text = (category or "").strip() or "其他"
    if text not in CATEGORIES:
        raise InvalidProfile("类别只能是：饮食、纪念日、喜好、习惯、其他")
    return text


def _clean_subject(subject: str | None, *, default: str = SUBJECT_UNSPECIFIED) -> str:
    if subject is None or str(subject).strip() == "":
        return default
    canonical = canonicalize_subject(subject)
    if canonical is None:
        raise InvalidProfile("主体只能是：关于我、关于对方、关于我们俩，或未指定")
    return canonical


def add_memory(
    session,
    *,
    user_id: int,
    space_id: int,
    content: str,
    category: str = "其他",
    subject: str = SUBJECT_UNSPECIFIED,
    subject_user_id: int | None = None,
    visibility: str = "private",
) -> Memory:
    """记一条。记住是谁记的——删除权限靠这个字段。

    `subject` 不传就是 unspecified：老接口和老数据都不假装这条是关于某一个人的。
    显式选了「我 / 对方 / 我们俩」时，锚点是当前这个用户。
    """
    require_membership(session, user_id=user_id, space_id=space_id, for_write=True)
    text = (content or "").strip()
    if not text:
        raise InvalidProfile("记忆内容不能为空")
    if len(text) > MEMORY_CONTENT_MAX:
        raise InvalidProfile(f"记忆最多 {MEMORY_CONTENT_MAX} 个字")

    chosen = _clean_subject(subject)
    if subject_user_id is not None and subject_user_id != user_id:
        raise InvalidProfile("记忆主体必须以记录者为参照")
    anchor = None if chosen == SUBJECT_UNSPECIFIED else user_id
    category = _clean_category(category)
    kind, existing = find_memory_match(
        session, space_id=space_id, user_id=user_id, subject=chosen, category=category, content=text, visibility=visibility,
    )
    if kind == "duplicate":
        session.commit()
        return existing

    memory = Memory(
        space_id=space_id,
        content=text,
        category=category,
        created_by=user_id,
        subject=chosen,
        subject_user_id=anchor,
        visibility=visibility,
    )
    session.add(memory)
    session.commit()
    session.refresh(memory)
    return memory


def _visible_memory(session, space_id: int, memory_id: int, user_id: int, *, lock=False) -> Memory | None:
    query = visible_memories(space_id, user_id).where(Memory.id == memory_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return session.exec(query).first()


def _require_memory(session, user_id: int, memory_id: int, expected: str | None) -> Memory:
    space_id = session.exec(select(Memory.space_id).where(Memory.id == memory_id)).first()
    if space_id is not None:
        require_membership(session, user_id=user_id, space_id=space_id, for_write=True)
        row = _visible_memory(session, space_id, memory_id, user_id, lock=True)
        if row is not None:
            if row.created_by != user_id:
                raise NotMemoryOwner("只能修改或删除自己记下的内容")
            # 在关系写锁及记录锁内校验，只接受页面读到的那个强版本。
            if expected != row.etag:
                raise MemoryConflict("记忆已变化或缺少版本，请刷新后重新确认。旧版客户端请升级。")
            return row
    raise MemoryNotFound(f"记忆 {memory_id} 不存在")


def delete_memory(session, *, user_id: int, memory_id: int, expected: str | None) -> None:
    """删一条。**只有记录的那个人能删。**

    三步都是安全边界，顺序不能换：
      ① 记 not found → 404
      ② 不是这个空间的成员 → 403（连「这条记忆存在」都不该让外人知道）
      ③ 是成员，但不是记录者 → 403
    """
    memory = _require_memory(session, user_id, memory_id, expected)

    # 提议表用外键指着这条。先摘掉，否则开了外键的库删不掉。
    for proposal in session.exec(
        select(MemoryProposal).where(
            (MemoryProposal.supersedes_id == memory_id) | (MemoryProposal.memory_id == memory_id)
        ).with_for_update().execution_options(populate_existing=True)
    ).all():
        if proposal.supersedes_id == memory_id:
            if proposal.status == "pending":
                proposal.status = "expired"
            proposal.supersedes_id = None
        if proposal.memory_id == memory_id:
            proposal.memory_id = None
        session.add(proposal)
    session.flush()

    session.delete(memory)
    session.commit()


def _sync_index(session, *, space_id: int) -> None:
    """让这个空间的向量索引和 `memories` 表对齐。

    只在 id 集合不一致时才重建 —— 正常路径（都是通过 add/delete 接口改的）
    每次检索只多一次 id 列表查询，代价可以忽略。

    为什么不要求写入时同步维护索引：那样就有两条写入路径，任何一条漏掉
    （脚本、测试、手改数据、进程在 commit 和索引之间崩掉）都会留下
    永久性的检索缺失，而且**不报错**。派生数据能重建，就应该允许它不一致。
    """
    ids = session.exec(indexable_memories(space_id).with_only_columns(Memory.id)).all()
    if set(ids) != vector_store.ids_for_space(space_id):
        _reindex(session, space_id)


def retrieve_memories(
    session, *, space_id: int, query: str, viewer_id: int | None = None, limit: int = MEMORY_CONTEXT_LIMIT
) -> list[Memory]:
    """要拼进 prompt 的记忆：**相关的 k 条 ∪ 最近的 N 条**。

    取并集而不是二选一，是因为它们回答的是两个不同的问题：
      - 相关：用户这句话，需要哪条记忆才能答对？
      - 最近：这段关系刚记下什么？（用户刚说的话，往往是最该被体现的）
    只留前者会永久丢掉「不相关但重要」的记忆，只留后者又退回到第一层。

    相关那半边交给 Chroma（它只回 id），正文仍然回 SQLite 取 —— 所以
    类别、作者、时间永远是最新的，索引里没有第二份可写的正文。

    `limit` 是最后的成本闸门，不是检索参数。并集通常 10 条以内，够不着它。
    """
    base = visible_memories(space_id, viewer_id)
    candidates = set(session.exec(base.with_only_columns(Memory.id)).all())
    if not candidates:
        # 删除最后一条之后仍清理残留向量。无可读记录时不加载其他人的正文。
        if viewer_id is not None and session.exec(select(SpaceMember.id).where(
            SpaceMember.space_id == space_id, SpaceMember.user_id == viewer_id,
        )).first() is not None:
            remaining = indexable_memories(space_id).with_only_columns(Memory.id).limit(1)
            if session.exec(remaining).first() is None and vector_store.ids_for_space(space_id):
                vector_store.replace_space(space_id, [])
        return []
    _sync_index(session, space_id=space_id)
    ids = vector_store.search(space_id, query, MEMORY_TOP_K, candidates)
    # 索引仅排序。排序期间可能撤回或删除，取正文时重新按授权过滤。
    rows = session.exec(base.order_by(Memory.created_at.desc(), Memory.id.desc())).all()
    allowed = {row.id: row for row in rows}
    picked = [allowed[mid] for mid in dict.fromkeys(ids) if mid in allowed]
    seen = {row.id for row in picked}
    picked.extend(row for row in rows[:MEMORY_RECENT_N] if row.id not in seen)

    return picked[:limit]


def _compact(text: str) -> str:
    return "".join(ch for ch in (text or "").strip().lower() if not ch.isspace())


def _subject_key(subject, anchor, author, members):
    """self / partner 从各自的说话视角换算到同一个实际成员。"""
    if subject == SUBJECT_SELF and anchor in members:
        return ("user", anchor)
    if subject == SUBJECT_PARTNER and anchor in members and len(members) == 2:
        return ("user", next(uid for uid in members if uid != anchor))
    if subject == SUBJECT_BOTH:
        return ("both", None)
    if subject == SUBJECT_UNSPECIFIED:
        return ("unspecified", author)
    return None


def find_memory_match(
    session, *, space_id: int, content: str, user_id: int, subject: str,
    category: str, exclude_id: int | None = None, visibility: str = "private",
) -> tuple[str, Memory | None]:
    """同关系、同实际对象、同类别才查重。文字相近不代表可以覆盖。"""
    members = set(session.exec(select(SpaceMember.user_id).where(
        SpaceMember.space_id == space_id
    )).all())
    key = _subject_key(subject, user_id, user_id, members)
    if user_id not in members or key is None:
        raise InvalidProfile("无法确定记忆对象，请确认对方已加入空间")
    target = _compact(content)
    if visibility not in ("private", "shared"):
        raise InvalidProfile("无效的记忆可见范围")
    if visibility == "shared" and len(members) != 2:
        raise InvalidProfile("请等对方加入后再共享")
    query = visible_memories(space_id, user_id).where(
        Memory.category == category, Memory.visibility == visibility, Memory.created_by == user_id
    )
    if exclude_id is not None:
        query = query.where(Memory.id != exclude_id)
    # 写操作已锁住空间。MySQL 下也要用当前读，避免前面建立的快照漏掉刚确认的记录。
    rows = session.exec(query.order_by(Memory.id).with_for_update().execution_options(populate_existing=True))
    for row in rows:
        if (target and _compact(row.content) == target and
                _subject_key(row.subject, row.subject_user_id, row.created_by, members) == key):
            return "duplicate", row
    return "new", None


def _members(session, space_id: int) -> list[User]:
    return list(
        session.exec(
            select(User)
            .join(SpaceMember, SpaceMember.user_id == User.id)
            .where(SpaceMember.space_id == space_id)
            .order_by(SpaceMember.joined_at, SpaceMember.id)
        ).all()
    )


def viewer_names(session, *, space_id: int, viewer_id: int | None) -> tuple[str, int | None, str]:
    """当前说话人的显示名、对方的 id、对方的显示名。对方还没加入时 id 和名字都空。"""
    from app.ai.couple_prompt import disambiguate

    people = _members(session, space_id)
    labels = disambiguate([(person.id, person.display_name, person.username) for person in people])
    viewer = next((person for person in people if person.id == viewer_id), None)
    if viewer is None and viewer_id is not None:
        viewer = session.get(User, viewer_id)
        if viewer is not None and viewer.id not in labels:
            labels.update(disambiguate([(viewer.id, viewer.display_name, viewer.username)]))
    partner = next((person for person in people if viewer is None or person.id != viewer.id), None)
    viewer_name = labels.get(viewer.id, "未知") if viewer is not None else "未知"
    partner_name = labels.get(partner.id, "") if partner is not None else ""
    partner_id = partner.id if partner is not None else None
    return viewer_name, partner_id, partner_name


def render_memories_for_prompt(session, rows: list[Memory], *, space_id: int, viewer_id: int | None) -> str:
    viewer_name, partner_id, partner_name = viewer_names(session, space_id=space_id, viewer_id=viewer_id)
    return "\n".join(
        render_memory_line(
            memory_id=row.id,
            category=row.category,
            content=row.content,
            subject=row.subject or SUBJECT_UNSPECIFIED,
            anchor_id=row.subject_user_id,
            viewer_id=viewer_id,
            viewer_name=viewer_name,
            partner_id=partner_id,
            partner_name=partner_name,
        )
        for row in rows
    )


def describe_memory(session, memory: Memory, *, viewer_id: int) -> dict:
    viewer_name, partner_id, partner_name = viewer_names(
        session, space_id=memory.space_id, viewer_id=viewer_id
    )
    return {
        "id": memory.id,
        "etag": memory.etag,
        "visibility": memory.visibility,
        "content": memory.content,
        "category": memory.category,
        "created_by": memory.created_by,
        "created_at": memory.created_at,
        "subject": memory.subject or SUBJECT_UNSPECIFIED,
        "subject_user_id": memory.subject_user_id,
        "about": about_text(
            memory.subject or SUBJECT_UNSPECIFIED,
            memory.subject_user_id,
            viewer_id=viewer_id,
            viewer_name=viewer_name,
            partner_id=partner_id,
            partner_name=partner_name,
        ),
    }


def _reindex(session, space_id: int) -> None:
    """正文改了，id 集合却没变，按需对齐发现不了。更新之后整份重建。"""
    rows = session.exec(indexable_memories(space_id)).all()
    vector_store.replace_space(space_id, rows)


def update_memory(session, *, user_id: int, memory_id: int, changes: dict, expected: str | None) -> Memory:
    """只有原记录者可编辑。先核对修改后的完整内容，再改 ORM 行。"""
    memory = _require_memory(session, user_id, memory_id, expected)
    text = (changes.get("content", memory.content) or "").strip()
    if not text or len(text) > MEMORY_CONTENT_MAX:
        raise InvalidProfile(f"记忆内容应为 1–{MEMORY_CONTENT_MAX} 个字")
    category = _clean_category(changes.get("category", memory.category))
    subject = _clean_subject(changes.get("subject", memory.subject))
    visibility = changes.get("visibility", memory.visibility)
    kind, _ = find_memory_match(
        session, space_id=memory.space_id, user_id=user_id, content=text,
        category=category, subject=subject, exclude_id=memory_id, visibility=visibility,
    )
    if kind == "duplicate" and visibility == memory.visibility:
        raise InvalidProfile("这个对象已有相同记忆")
    content_changed = memory.content != text
    memory.revision += 1
    memory.visibility = visibility
    memory.content = text
    memory.category = category
    memory.subject = subject
    memory.subject_user_id = None if subject == SUBJECT_UNSPECIFIED else user_id

    session.add(memory)
    session.commit()
    session.refresh(memory)
    if content_changed:
        _reindex(session, memory.space_id)
    return memory


def _can_replace(row, user_id, subject, category):
    # 同一记录者视角下，主体枚举必须一致。提议不能改变原记录归属。
    return (
        row is not None and row.created_by == user_id and row.subject == subject
        and row.subject_user_id == user_id and row.category == category
    )


def _fingerprint(proposal, row):
    data = [
        proposal.id, proposal.space_id, proposal.proposed_by, proposal.subject, proposal.category,
        proposal.content, row.id, row.etag, row.created_by, row.subject, row.subject_user_id, row.category, row.content,
    ]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def _replacement_target(session, proposal, *, lock=False):
    """列表、卡片与确认共用校验。旧版没有原文版本的覆盖提议不可继续执行。"""
    version = session.get(MemoryReplacement, proposal.id)
    if proposal.supersedes_id is None:
        if version is None:
            return None
    elif version is not None:
        old = _visible_memory(session, proposal.space_id, proposal.supersedes_id, proposal.proposed_by, lock=lock)
        if (_can_replace(old, proposal.proposed_by, proposal.subject, proposal.category)
                and version.fingerprint == _fingerprint(proposal, old)):
            return old
    raise ProposalNotFound("原记忆已变化，请重新提议")


def proposal_payload(session, proposal: MemoryProposal, *, viewer_id: int) -> dict:
    viewer_name, partner_id, partner_name = viewer_names(
        session, space_id=proposal.space_id, viewer_id=viewer_id
    )
    old = _replacement_target(session, proposal)
    return {
        "id": proposal.id,
        "visibility": old.visibility if old else "private",
        "content": proposal.content,
        "category": proposal.category,
        "subject": proposal.subject,
        "about": about_text(
            proposal.subject,
            proposal.proposed_by,
            viewer_id=viewer_id,
            viewer_name=viewer_name,
            partner_id=partner_id,
            partner_name=partner_name,
        ),
        "note": f"原来记的是「{old.content}」，确认后改成这条。" if old else "",
        "supersedes_id": proposal.supersedes_id,
        "status": proposal.status,
    }


def submit_proposal(session, *, user_id: int, space_id: int, conversation_id: int | None, args: dict, sink: list) -> str:
    """模型调用 propose_memory 时落一条待确认记录。不写 memories。"""
    require_membership(session, user_id=user_id, space_id=space_id)
    if conversation_id is not None:
        conversation = require_conversation_member(
            session, user_id=user_id, conversation_id=conversation_id
        )
        if conversation.space_id != space_id:
            raise ProposalNotFound("提议来源不属于当前空间")
    content = str((args or {}).get("content") or "").strip()
    if not content:
        return "提议失败：没有内容。不要说已经记下了。"
    if len(content) > MEMORY_CONTENT_MAX:
        content = content[:MEMORY_CONTENT_MAX]

    subject = canonicalize_subject((args or {}).get("subject"))
    if subject not in (SUBJECT_SELF, SUBJECT_PARTNER, SUBJECT_BOTH):
        return (
            "提议失败：subject 只能是 self（我）、partner（对方）或 both（我们俩）。"
            "不要说已经记下了。"
        )
    try:
        category = _clean_category((args or {}).get("category"))
    except InvalidProfile:
        category = "其他"

    require_membership(session, user_id=user_id, space_id=space_id, for_write=True)
    try:
        kind, match = find_memory_match(
            session, space_id=space_id, user_id=user_id, subject=subject, category=category, content=content,
        )
    except InvalidProfile:
        session.rollback()
        return "提议失败：无法确定记忆对象，请先确认对方已加入。不要说已经记下了。"
    if kind == "duplicate":
        # 后面还有模型调用，不能让重复提议一直占着空间写锁。
        result = f"这条已经记下了（#{match.id}）：{match.content}。不要再提议，也不要说又记了一遍。"
        session.commit()
        return result

    supersedes = None
    pointed = (args or {}).get("supersedes_id")
    if isinstance(pointed, int) and not isinstance(pointed, bool) and 0 < pointed < 2**63:
        old = _visible_memory(session, space_id, pointed, user_id, lock=True)
        if _can_replace(old, user_id, subject, category):
            supersedes = old

    target_id = supersedes.id if supersedes is not None else None
    # 只复用本人的同一来源、同一操作，避免给其他会话绑定错误的提议来源。
    pending = session.exec(
        visible_proposals(space_id=space_id, user_id=user_id).where(
            MemoryProposal.conversation_id == conversation_id,
            MemoryProposal.status == "pending", MemoryProposal.subject == subject,
            MemoryProposal.category == category, MemoryProposal.supersedes_id == target_id,
        ).with_for_update().execution_options(populate_existing=True)
    ).all()
    for previous in pending:
        if _compact(previous.content) != _compact(content):
            continue
        try:
            payload = proposal_payload(session, previous, viewer_id=user_id)
        except ProposalNotFound:
            continue
        session.commit()
        if not any(item["id"] == payload["id"] for item in sink):
            sink.append(payload)
        return "已有完全相同的待确认卡片，请等待确认，不要说已经记下了。"

    proposal = MemoryProposal(
        space_id=space_id,
        conversation_id=conversation_id,
        proposed_by=user_id,
        content=content,
        category=category,
        subject=subject,
        supersedes_id=target_id,
    )
    session.add(proposal)
    session.flush()
    if supersedes is not None:
        session.add(MemoryReplacement(
            proposal_id=proposal.id, fingerprint=_fingerprint(proposal, supersedes),
        ))
        session.flush()
    payload = proposal_payload(session, proposal, viewer_id=user_id)
    session.commit()
    sink.append(payload)
    extra = ""
    if payload["note"]:
        extra = payload["note"] + "用一句话说你会改原来那条，不要说已经记下了。"
    else:
        extra = "用一句口语问要不要记下。不要复述「还没写入」或「确认后才会记下」，也不要说已经记下了。"
    return f"内部：待确认 #{payload['id']}，内容是「{content}」。界面上已有确认卡片。{extra}"


def list_open_proposals(session, *, user_id: int, space_id: int) -> list[MemoryProposal]:
    require_membership(session, user_id=user_id, space_id=space_id)
    rows = session.exec(
        visible_proposals(space_id=space_id, user_id=user_id)
        .where(MemoryProposal.status == "pending").order_by(MemoryProposal.id)
    ).all()
    valid = []
    for proposal in rows:
        try:
            _replacement_target(session, proposal)
        except ProposalNotFound:
            continue
        valid.append(proposal)
    return valid


def _require_proposal(session, user_id: int, proposal_id: int) -> MemoryProposal:
    space_id = session.exec(select(MemoryProposal.space_id).where(
        MemoryProposal.id == proposal_id, MemoryProposal.proposed_by == user_id
    )).first()
    if space_id is not None:
        require_membership(session, user_id=user_id, space_id=space_id, for_write=True)
        row = session.exec(visible_proposals(space_id=space_id, user_id=user_id).where(
            MemoryProposal.id == proposal_id
        ).with_for_update().execution_options(populate_existing=True)).first()
        if row is not None:
            return row
    raise ProposalNotFound(f"提议 {proposal_id} 不存在")


def accept_proposal(session, *, user_id: int, proposal_id: int) -> tuple[Memory, str]:
    """用户确认之后才写入。重复确认不会再插一行。"""
    proposal = _require_proposal(session, user_id, proposal_id)
    if proposal.status == "accepted" and proposal.memory_id:
        existing = _visible_memory(session, proposal.space_id, proposal.memory_id, user_id, lock=True)
        if existing is not None:
            return existing, "duplicate"
    if proposal.status not in ("pending", "duplicate"):
        raise InvalidProfile("这条提议已经处理过了")

    supersedes = _replacement_target(session, proposal, lock=True)
    kind, match = find_memory_match(
        session, space_id=proposal.space_id, user_id=user_id, subject=proposal.subject,
        category=proposal.category, content=proposal.content,
        visibility=supersedes.visibility if supersedes else "private",
    )
    if kind == "duplicate":
        # 查到的记录可能由另一方写入。当前提议没有贡献正文，不能成为它的来源。
        proposal.status = "duplicate"
        session.commit()
        return match, "duplicate"
    if proposal.status == "duplicate":
        raise ProposalNotFound("已处理过的记忆发生了变化，请重新提议")

    # 只执行卡片展示过的替换。确认期间出现的相似记录不改变原提议的操作。
    if supersedes is not None:
        supersedes.revision += 1
        supersedes.content = proposal.content
        memory = supersedes
        action = "updated"
    else:
        memory = Memory(
            space_id=proposal.space_id,
            content=proposal.content,
            category=proposal.category,
            created_by=user_id,
            subject=proposal.subject,
            subject_user_id=proposal.proposed_by,
        )
        session.add(memory)
        session.flush()
        action = "created"

    proposal.status = "accepted"
    proposal.memory_id = memory.id
    session.add(proposal)
    session.commit()
    session.refresh(memory)
    if action == "updated":
        _reindex(session, memory.space_id)
    return memory, action


def dismiss_proposal(session, *, user_id: int, proposal_id: int) -> None:
    proposal = _require_proposal(session, user_id, proposal_id)
    if proposal.status != "pending":
        raise InvalidProfile("这条提议已经处理过了")
    proposal.status = "dismissed"
    session.add(proposal)
    session.commit()
