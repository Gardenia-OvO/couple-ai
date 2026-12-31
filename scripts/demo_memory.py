"""真模型验收：存一条记忆 → 问一句 → 看回答有没有用上它。

    .venv/bin/python -m scripts.demo_memory

用临时库，不碰 couple_ai.db；会真调一次模型（读 .env 里的 key）。

坑（2026-11-18 实测）：本机 NO_PROXY 里有 `[::1]`，httpx2 解析代理配置时
会抛 `InvalidURL: Invalid port: ':1]'`，在**建立客户端**那一步就崩，
跟模型和网络都无关。绕法是把这两个变量摘掉再跑：

    env -u NO_PROXY -u no_proxy .venv/bin/python -m scripts.demo_memory
"""

import os
import tempfile
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/demo_memory.db"

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from sqlmodel import Session  # noqa: E402

from app import config  # noqa: E402
from app import db as db_module  # noqa: E402
from app.models import CoupleSpace, SpaceMember, User  # noqa: E402
from app.services.chat_service import build_system_prompt, send_message  # noqa: E402
from app.services.memory_service import add_memory  # noqa: E402

config.load()
db_module.reset_engine()
db_module.init_db()

session = Session(db_module.get_engine())

ming = User(username="ming", display_name="小明")
hong = User(username="hong", display_name="小红")
session.add_all([ming, hong])
session.commit()

space = CoupleSpace(spacename="小明 & 小红", invite_code="DEMO0001", created_by=ming.id)
session.add(space)
session.commit()
session.refresh(space)

session.add_all(
    [
        SpaceMember(space_id=space.id, user_id=ming.id, role="owner"),
        SpaceMember(space_id=space.id, user_id=hong.id, role="partner"),
    ]
)
session.commit()

add_memory(
    session,
    user_id=hong.id, visibility="shared",
    space_id=space.id,
    content="我不吃香菜，闻到味道就想吐",
    category="饮食",
)

question = "今晚我想点个外卖，你觉得吃什么好？"

print("=== 拼进 system prompt 的那一段 ===")
print(
    build_system_prompt(session, user_id=ming.id, space_id=space.id, query=question)
    .split("已经记下的事")[-1]
    .strip()
)

print("\n=== 问 ===")
print(question)

answer = send_message(session, user_id=ming.id, space_id=space.id, content=question)

print("\n=== 答 ===")
print(answer)
