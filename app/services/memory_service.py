"""长期记忆：一段关系里的两个人共享。

三个动作：看、记、删。删除比别的接口多一层授权——
不是这个空间的人 403（和别处一样），**是成员却想删别人记的**也 403。

检索部分只在 `retrieve_memories` 一个函数里：从「全取最近 N 条」
换成了「相关的 + 最近的」，调用方一行都没动 —— 接缝留对了。
"""

from sqlmodel import select

from app.ai.embedding import cosine, embed
from app.models import Memory
from app.services.errors import MemoryNotFound, NotMemoryOwner
from app.services.space_service import require_membership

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


def add_memory(session, *, user_id: int, space_id: int, content: str, category: str) -> Memory:
    """记一条。记住是谁记的——删除权限靠这个字段。"""
    require_membership(session, user_id=user_id, space_id=space_id)

    memory = Memory(
        space_id=space_id,
        content=content,
        category=category,
        created_by=user_id,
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

    session.delete(memory)
    session.commit()


def retrieve_memories(
    session, *, space_id: int, query: str, limit: int = MEMORY_CONTEXT_LIMIT
) -> list[Memory]:
    """要拼进 prompt 的记忆：**相关的 k 条 ∪ 最近的 N 条**。

    取并集而不是二选一，是因为它们回答的是两个不同的问题：
      - 相关：用户这句话，需要哪条记忆才能答对？
      - 最近：这段关系刚记下什么？（用户刚说的话，往往是最该被体现的）
    只留前者会永久丢掉「不相关但重要」的记忆，只留后者又退回到第一层。

    全部记忆都取出来再算 —— 一个空间的记忆是十几条的量级，O(n) 的
    `embed` 调用可以忽略。真到了几千条，这里才是要换 Chroma 的地方。

    `limit` 是最后的成本闸门，不是检索参数。并集通常 10 条以内，够不着它。
    """
    rows = session.exec(
        select(Memory)
        .where(Memory.space_id == space_id)
        .order_by(Memory.created_at.desc(), Memory.id.desc())
    ).all()
    if not rows:
        return []

    query_vector = embed(query)
    ranked = sorted(
        rows, key=lambda row: cosine(query_vector, embed(row.content)), reverse=True
    )

    picked = ranked[:MEMORY_TOP_K]
    seen = {row.id for row in picked}
    # rows 已经按时间倒序，所以 rows[:MEMORY_RECENT_N] 就是「最近记的 N 条」。
    for row in rows[:MEMORY_RECENT_N]:
        if row.id not in seen:
            picked.append(row)
            seen.add(row.id)

    return picked[:limit]
