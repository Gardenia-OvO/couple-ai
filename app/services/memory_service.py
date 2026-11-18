"""长期记忆：一段关系里的两个人共享。

三个动作：看、记、删。删除比别的接口多一层授权——
不是这个空间的人 403（和别处一样），**是成员却想删别人记的**也 403。

检索部分只在 `retrieve_memories` 一个函数里：第一层是「全取」，
第二层换成向量检索时只改它内部，调用方一行都不用动。
"""

from sqlmodel import select

from app.models import Memory
from app.services.errors import MemoryNotFound, NotMemoryOwner
from app.services.space_service import require_membership

# 一个空间最多带多少条记忆进 prompt。第一层没有检索，全靠这个上限兜住成本。
MEMORY_CONTEXT_LIMIT = 20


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


def retrieve_memories(session, *, space_id: int, limit: int = MEMORY_CONTEXT_LIMIT) -> list[Memory]:
    """要拼进 prompt 的记忆。

    **第一层故意不做检索**：空间里的记忆通常十几条，全取进 prompt 的成本
    远小于「关键词匹配不到」的代价（`LIKE '%今晚吃什么%'` 匹配不上「不吃香菜」）。

    第二层的形状已经留好：加一个 `query` 参数，内部换成向量相似度检索，
    返回的仍然是一个 `list[Memory]`。调用方（build_history）感觉不到区别。
    """
    return session.exec(
        select(Memory)
        .where(Memory.space_id == space_id)
        .order_by(Memory.created_at.desc(), Memory.id.desc())
        .limit(limit)
    ).all()
