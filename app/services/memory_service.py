"""长期记忆：一段关系里的两个人共享。

三个动作：看、记、删。删除比别的接口多一层授权——
不是这个空间的人 403（和别处一样），**是成员却想删别人记的**也 403。

检索部分只在 `retrieve_memories` 一个函数里：从「全取最近 N 条」
换成「相关的 + 最近的」，调用方一行都没动 —— 接缝留对了。

向量索引（Chroma）是**派生数据**，不是第二份真相：正文永远以 `memories` 表为准，
索引只在检索前按需对齐。所以「建了记忆却在索引里查不到」不可能长期存在，
除非数据库本身的写入没提交。
"""

from sqlmodel import select

from app.ai import vector_store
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
        if row is not None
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
