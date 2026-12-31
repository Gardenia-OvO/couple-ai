"""向量索引的三条契约。

索引是**派生数据**，所以这里守的不是「检索准不准」（那是
`scripts/eval_retrieval.py` 的事），而是三件结构上的事：

1. 自愈：绕过服务层直接写库，检索也必须能查到（索引按需对齐）；
2. 删除：库里没有的记忆，索引里不能还留着；
3. 隔离：一个空间的向量不能出现在另一个空间的检索结果里。
"""

from app.ai import vector_store
from app.ai.embedding import BACKEND, EMBED_DIM
from app.models import Memory
from app.services.memory_service import retrieve_memories


def remember(session, demo, content: str, space: str = "space_a"):
    """直接写库，**故意不走 add_memory**：模拟脚本/手工修数据的路径。"""
    memory = Memory(
        space_id=demo[space], content=content, category="饮食", created_by=demo["hong"]
    )
    session.add(memory)
    session.commit()
    return memory


def test_index_repairs_itself_on_first_search(session, demo):
    """直接写库（索引里没有）→ 第一次检索时自动补上。

    这条守的是「派生数据必须能重建」。如果索引要求和写入同步维护，
    任何一条绕过服务层的路径都会造成**不报错**的检索缺失。
    """
    memory = remember(session, demo, "我不吃香菜，闻到味道就想吐")

    found = retrieve_memories(session, viewer_id=demo["hong"], space_id=demo["space_a"], query="晚饭想放香菜吗")

    assert memory.id in {row.id for row in found}
    assert vector_store.ids_for_space(demo["space_a"]) == {memory.id}


def test_deleted_memory_leaves_the_index(session, demo):
    """删掉之后，索引里不能再留着它 —— 否则会检索到一个不存在的 id。"""
    memory = remember(session, demo, "我不吃香菜，闻到味道就想吐")
    retrieve_memories(session, viewer_id=demo["hong"], space_id=demo["space_a"], query="晚饭吃香菜吗")

    session.delete(memory)
    session.commit()

    found = retrieve_memories(session, viewer_id=demo["hong"], space_id=demo["space_a"], query="晚饭吃香菜吗")

    assert memory.id not in {row.id for row in found}
    assert memory.id not in vector_store.ids_for_space(demo["space_a"])


def test_vectors_do_not_cross_spaces(session, demo):
    """space_b 的记忆不能出现在 space_a 的检索结果里。

    即便两句话字面几乎相同，`where={"space_id": ...}` 也必须挡住它。
    """
    mine = remember(session, demo, "我不吃香菜，闻到味道就想吐")
    remember(session, demo, "我不吃香菜，闻到味道就想吐", space="space_b")

    found = retrieve_memories(session, viewer_id=demo["hong"], space_id=demo["space_a"], query="晚饭想放香菜吗")

    assert {row.id for row in found} == {mine.id}


def test_collection_name_is_per_backend_and_dimension():
    """集合名里必须带后端和维度。

    切换后端（占位 64 维 ↔ fastembed 512 维）时，如果集合名不变，
    Chroma 会在旧集合上报维度不匹配 —— 那是一个很难读懂的运行时错误。
    换名字的代价只是需要重建索引，但错误变成了「检索不到」而不是「崩」。
    """
    assert BACKEND in vector_store.COLLECTION_NAME
    assert str(EMBED_DIM) in vector_store.COLLECTION_NAME
