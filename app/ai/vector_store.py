"""记忆的向量索引（Chroma）。

**分工先说清楚，这是整个文件唯一的重点：**

| | SQLite | Chroma |
| :--- | :--- | :--- |
| 身份 | **真相源** | **派生索引** |
| 存什么 | 正文、类别、作者、时间 | 只有 id、space_id、向量 |
| 丢了会怎样 | 数据没了 | 重建就行 |

这条分工决定了三个写法上的选择：

1. **检索只拿 id 回来**，正文仍然回 SQLite 取。所以「记忆改名/改类别」之后，
   检索结果立刻是新的，不存在「索引里的旧正文」这种不一致。
2. **索引在检索时按需对齐**（`sync_space`），而不是要求每条写入路径都记得更新索引。
   绕过服务层直接写库（脚本、测试、手工修数据）不会造成永久性的检索丢失。
3. **集合名带后端和维度**：`memories_{backend}_{dim}`。切后端（placeholder 64 维 ↔
   fastembed 512 维）时集合自然换一个，而不是让 Chroma 在旧集合上报维度不匹配。
   代价是切换后要跑一次 `scripts/reindex_memories.py`。
"""

import os

import chromadb

from app.ai.embedding import BACKEND, EMBED_DIM, embed

COLLECTION_NAME = f"memories_{BACKEND}_{EMBED_DIM}"

_client = None
_collection = None


def _path() -> str:
    """索引目录。默认在仓库的 data/chroma，测试里由 fixture 指到临时目录。"""
    return os.environ.get("CHROMA_DIR", "data/chroma")


def _get_collection():
    global _client, _collection
    if _collection is None:
        _client = chromadb.PersistentClient(path=_path())
        # 余弦距离：我们的向量没有归一化，用 l2 会偏向短向量。
        _collection = _client.get_or_create_collection(
            COLLECTION_NAME, configuration={"hnsw": {"space": "cosine"}}
        )
    return _collection


def reset() -> None:
    """丢掉进程内的客户端缓存。

    测试之间必须调用：同一个路径的 PersistentClient 会被 Chroma 缓存，
    换了 CHROMA_DIR 却拿到旧对象，是很典型的「测试互相污染」来源。
    """
    global _client, _collection
    _client = None
    _collection = None


def ids_for_space(space_id: int) -> set[int]:
    """这个空间已经索引了哪些记忆 id。"""
    result = _get_collection().get(where={"space_id": space_id}, include=[])
    return {int(value) for value in result["ids"]}


def replace_space(space_id: int, rows) -> int:
    """整份重建一个空间的索引，返回写了多少条。

    「整份重建」而不是「增量补齐」，是因为记忆是几十条的量级：
    算清楚哪几条缺了、哪几条该删，比推平重来更容易写错。
    """
    collection = _get_collection()
    collection.delete(where={"space_id": space_id})

    if rows:
        collection.add(
            ids=[str(row.id) for row in rows],
            embeddings=[embed(row.content) for row in rows],
            metadatas=[{"space_id": space_id} for _ in rows],
        )
    return len(rows)


def search(space_id: int, query: str, k: int, allowed_ids: set[int]) -> list[int]:
    """按相似度取这个空间最近的 k 条 id，最像的在前。"""
    collection = _get_collection()
    if not allowed_ids or collection.count() == 0:
        return []

    result = collection.query(
        query_embeddings=[embed(query)],
        ids=[str(mid) for mid in allowed_ids],
        n_results=min(k, len(allowed_ids)),
        where={"space_id": space_id},
    )
    # query 返回的是「每个查询一串结果」，我们只有一个查询。
    return [int(value) for value in result["ids"][0]]
