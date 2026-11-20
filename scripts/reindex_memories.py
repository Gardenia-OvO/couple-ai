"""把 `memories` 表整份重建成向量索引（Chroma）。

什么时候需要它：

  - 换了嵌入后端（`placeholder` 64 维 ↔ `fastembed` 512 维）。集合名里带后端和
    维度，所以旧索引等于不存在 —— 不重建的话，检索会静默地什么都查不到。
  - 换了嵌入模型、维度也跟着变了。
  - `data/chroma` 被删掉或损坏。

平时**不需要**跑：`retrieve_memories` 会在检索前按需对齐索引，只是那意味着
第一次查询要现场把整个空间重新 embed 一遍。想省掉那一次，就在切换后先跑这个。

    env -u NO_PROXY -u no_proxy .venv/bin/python -m scripts.reindex_memories
"""

from dotenv import load_dotenv
from pathlib import Path
from sqlmodel import Session, select

from app import db as db_module
from app.ai import vector_store
from app.models import CoupleSpace, Memory

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

db_module.reset_engine()
db_module.init_db()

session = Session(db_module.get_engine())

print(f"后端 {vector_store.COLLECTION_NAME}，索引目录 {vector_store._path()}")

spaces = session.exec(select(CoupleSpace)).all()
if not spaces:
    print("（库里没有任何空间，无事可做）")

total = 0
for space in spaces:
    rows = session.exec(select(Memory).where(Memory.space_id == space.id)).all()
    vector_store.replace_space(space.id, rows)
    total += len(rows)
    print(f"空间 {space.id} {space.spacename}: {len(rows)} 条")

print(f"完成，共 {total} 条")
