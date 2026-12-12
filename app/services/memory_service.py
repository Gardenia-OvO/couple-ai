"""长期记忆：一段关系里的两个人共享。

三个动作：看、记、删。删除比别的接口多一层授权——
不是这个空间的人 403（和别处一样），**是成员却想删别人记的**也 403。

检索部分只在 `retrieve_memories` 一个函数里：从「全取最近 N 条」
换成「相关的 + 最近的」，调用方一行都没动 —— 接缝留对了。

向量索引（Chroma）是**派生数据**，不是第二份真相：正文永远以 `memories` 表为准，
索引只在检索前按需对齐。所以「建了记忆却在索引里查不到」不可能长期存在，
除非数据库本身的写入没提交。
"""

from sqlalchemy import or_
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
from app.models import CoupleSpace, Memory, MemoryProposal, SpaceMember, User
from app.services.errors import InvalidProfile, MemoryNotFound, NotMemoryOwner, ProposalNotFound
from app.services.space_service import require_membership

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
        select(Memory)
        .where(Memory.space_id == space_id)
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
) -> Memory:
    """记一条。记住是谁记的——删除权限靠这个字段。

    `subject` 不传就是 unspecified：老接口和老数据都不假装这条是关于某一个人的。
    显式选了「我 / 对方 / 我们俩」时，锚点是当前这个用户。
    """
    require_membership(session, user_id=user_id, space_id=space_id)
    text = (content or "").strip()
    if not text:
        raise InvalidProfile("记忆内容不能为空")
    if len(text) > MEMORY_CONTENT_MAX:
        raise InvalidProfile(f"记忆最多 {MEMORY_CONTENT_MAX} 个字")

    chosen = _clean_subject(subject)
    anchor = None
    if chosen in (SUBJECT_SELF, SUBJECT_PARTNER, SUBJECT_BOTH):
        anchor = user_id if subject_user_id is None else subject_user_id

    memory = Memory(
        space_id=space_id,
        content=text,
        category=_clean_category(category),
        created_by=user_id,
        subject=chosen,
        subject_user_id=anchor,
    )
    session.add(memory)
    session.commit()
    session.refresh(memory)
    return memory


def delete_memory(session, *, user_id: int, memory_id: int) -> None:
    """删一条。**只有记录的那个人能删。**

    三步都是安全边界，顺序不能换：
      ① 记 not found → 404
      ② 不是这个空间的成员 → 403（连「这条记忆存在」都不该让外人知道）
      ③ 是成员，但不是记录者 → 403
    """
    memory = session.get(Memory, memory_id)
    if memory is None:
        raise MemoryNotFound(f"记忆 {memory_id} 不存在")

    require_membership(session, user_id=user_id, space_id=memory.space_id)

    if memory.created_by != user_id:
        raise NotMemoryOwner(f"记忆 {memory_id} 不是你记的，不能删")

    # 提议表用外键指着这条。先摘掉，否则开了外键的库删不掉。
    for proposal in session.exec(
        select(MemoryProposal).where(
            (MemoryProposal.supersedes_id == memory_id) | (MemoryProposal.memory_id == memory_id)
        )
    ).all():
        if proposal.supersedes_id == memory_id:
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
    rows = session.exec(select(Memory).where(Memory.space_id == space_id)).all()
    if {row.id for row in rows} != vector_store.ids_for_space(space_id):
        vector_store.replace_space(space_id, rows)


def retrieve_memories(
    session, *, space_id: int, query: str, limit: int = MEMORY_CONTEXT_LIMIT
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
    _sync_index(session, space_id=space_id)

    picked = [
        row
        for row in (session.get(Memory, memory_id) for memory_id in vector_store.search(space_id, query, MEMORY_TOP_K))
        if row is not None and row.space_id == space_id
    ]

    seen = {row.id for row in picked}
    recent = session.exec(
        select(Memory)
        .where(Memory.space_id == space_id)
        .order_by(Memory.created_at.desc(), Memory.id.desc())
        .limit(MEMORY_RECENT_N)
    ).all()
    for row in recent:
        if row.id not in seen:
            picked.append(row)
            seen.add(row.id)

    return picked[:limit]


def _compact(text: str) -> str:
    return "".join(ch for ch in (text or "").strip().lower() if not ch.isspace())


def _core(text: str) -> str:
    for token in ("不", "没", "别", "现在", "了"):
        text = text.replace(token, "")
    return text


def _bigrams(text: str) -> set[str]:
    if len(text) < 2:
        return {text} if text else set()
    return {text[i : i + 2] for i in range(len(text) - 1)}


def find_memory_match(session, *, space_id: int, content: str) -> tuple[str, Memory | None]:
    """同一空间里有没有已经记过的、或该被这条新说法替换的记忆。

    duplicate：去掉空白后完全一样，确认时不另插一行。
    update：一句话包着另一句，或去掉「不/没」之后是同一件事（口味变了）。
    new：没有能对上的。
    """
    target = _compact(content)
    rows = session.exec(select(Memory).where(Memory.space_id == space_id)).all()
    for row in rows:
        if target and _compact(row.content) == target:
            return "duplicate", row

    target_core = _core(target)
    best: Memory | None = None
    best_score = 0.0
    target_grams = _bigrams(target)
    for row in rows:
        other = _compact(row.content)
        if len(other) >= 4 and len(target) >= 4 and (other in target or target in other):
            return "update", row
        other_core = _core(other)
        if len(target_core) >= 4 and target_core == other_core and target != other:
            return "update", row
        other_grams = _bigrams(other)
        if target_grams and other_grams:
            score = len(target_grams & other_grams) / len(target_grams | other_grams)
            if score > best_score:
                best_score = score
                best = row
    if best is not None and best_score >= 0.55:
        return "update", best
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
    rows = session.exec(select(Memory).where(Memory.space_id == space_id)).all()
    vector_store.replace_space(space_id, rows)


def update_memory(session, *, user_id: int, memory_id: int, changes: dict) -> Memory:
    """改一条。空间里的两个人都能改：口味变化不一定是记录者先发现的。

    删除仍只有记录者能删，这条边界不动。
    """
    memory = session.get(Memory, memory_id)
    if memory is None:
        raise MemoryNotFound(f"记忆 {memory_id} 不存在")
    require_membership(session, user_id=user_id, space_id=memory.space_id)

    if "content" in changes:
        text = (changes["content"] or "").strip()
        if not text:
            raise InvalidProfile("记忆内容不能为空")
        if len(text) > MEMORY_CONTENT_MAX:
            raise InvalidProfile(f"记忆最多 {MEMORY_CONTENT_MAX} 个字")
        memory.content = text
    if "category" in changes:
        memory.category = _clean_category(changes["category"])
    if "subject" in changes:
        chosen = _clean_subject(changes["subject"])
        memory.subject = chosen
        memory.subject_user_id = None if chosen == SUBJECT_UNSPECIFIED else user_id

    session.add(memory)
    session.commit()
    session.refresh(memory)
    _reindex(session, memory.space_id)
    return memory


def _as_int(value) -> int:
    if value in (None, "", False):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _proposal_note(session, proposal: MemoryProposal) -> str:
    if proposal.supersedes_id:
        old = session.get(Memory, proposal.supersedes_id)
        if old is not None:
            return f"原来记的是「{old.content}」，确认后改成这条。"
    return ""


def proposal_payload(session, proposal: MemoryProposal, *, viewer_id: int) -> dict:
    viewer_name, partner_id, partner_name = viewer_names(
        session, space_id=proposal.space_id, viewer_id=viewer_id
    )
    return {
        "id": proposal.id,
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
        "note": _proposal_note(session, proposal),
        "supersedes_id": proposal.supersedes_id,
        "status": proposal.status,
    }


def submit_proposal(session, *, user_id: int, space_id: int, conversation_id: int | None, args: dict, sink: list) -> str:
    """模型调用 propose_memory 时落一条待确认记录。不写 memories。"""
    require_membership(session, user_id=user_id, space_id=space_id)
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

    kind, match = find_memory_match(session, space_id=space_id, content=content)
    if kind == "duplicate" and match is not None:
        return f"这条已经记下了（#{match.id}）：{match.content}。不要再提议，也不要说又记了一遍。"

    supersedes = None
    pointed = _as_int((args or {}).get("supersedes_id"))
    if pointed:
        row = session.get(Memory, pointed)
        if row is not None and row.space_id == space_id:
            supersedes = row
    if supersedes is None and kind == "update":
        supersedes = match

    proposal = MemoryProposal(
        space_id=space_id,
        conversation_id=conversation_id,
        proposed_by=user_id,
        content=content,
        category=category,
        subject=subject,
        supersedes_id=supersedes.id if supersedes is not None else None,
    )
    session.add(proposal)
    session.commit()
    session.refresh(proposal)
    payload = proposal_payload(session, proposal, viewer_id=user_id)
    sink.append(payload)
    extra = ""
    if payload["note"]:
        extra = payload["note"] + "用一句话说你会改原来那条，不要说已经记下了。"
    else:
        extra = "用一句口语问要不要记下。不要复述「还没写入」或「确认后才会记下」，也不要说已经记下了。"
    return f"内部：待确认 #{proposal.id}，内容是「{content}」。界面上已有确认卡片。{extra}"


def list_open_proposals(session, *, user_id: int, space_id: int) -> list[MemoryProposal]:
    require_membership(session, user_id=user_id, space_id=space_id)
    return list(
        session.exec(
            select(MemoryProposal)
            .where(
                MemoryProposal.space_id == space_id,
                MemoryProposal.status == "pending",
                MemoryProposal.proposed_by == user_id,
            )
            .order_by(MemoryProposal.id)
        ).all()
    )


def accept_proposal(session, *, user_id: int, proposal_id: int) -> tuple[Memory, str]:
    """用户确认之后才写入。重复确认不会再插一行。"""
    proposal = session.get(MemoryProposal, proposal_id)
    if proposal is None or proposal.proposed_by != user_id:
        raise ProposalNotFound(f"提议 {proposal_id} 不存在")
    require_membership(session, user_id=user_id, space_id=proposal.space_id)
    if proposal.status == "accepted" and proposal.memory_id:
        existing = session.get(Memory, proposal.memory_id)
        if existing is not None:
            return existing, "duplicate"
    if proposal.status != "pending":
        raise InvalidProfile("这条提议已经处理过了")

    supersedes = None
    if proposal.supersedes_id:
        row = session.get(Memory, proposal.supersedes_id)
        if row is not None and row.space_id == proposal.space_id:
            supersedes = row
    kind, match = find_memory_match(session, space_id=proposal.space_id, content=proposal.content)

    action = "created"
    if supersedes is not None:
        supersedes.content = proposal.content
        supersedes.category = proposal.category
        supersedes.subject = proposal.subject
        supersedes.subject_user_id = proposal.proposed_by
        session.add(supersedes)
        memory = supersedes
        action = "updated"
    elif kind == "duplicate" and match is not None:
        memory = match
        action = "duplicate"
    elif kind == "update" and match is not None:
        match.content = proposal.content
        match.category = proposal.category
        match.subject = proposal.subject
        match.subject_user_id = proposal.proposed_by
        session.add(match)
        memory = match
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
    proposal = session.get(MemoryProposal, proposal_id)
    if proposal is None or proposal.proposed_by != user_id:
        raise ProposalNotFound(f"提议 {proposal_id} 不存在")
    require_membership(session, user_id=user_id, space_id=proposal.space_id)
    if proposal.status != "pending":
        raise InvalidProfile("这条提议已经处理过了")
    proposal.status = "dismissed"
    session.add(proposal)
    session.commit()


def space_anniversary(session, space_id: int) -> str:
    space = session.get(CoupleSpace, space_id)
    if space is None:
        return ""
    return space.anniversary or ""
