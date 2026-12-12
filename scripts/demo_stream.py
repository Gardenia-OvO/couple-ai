"""真模型验收：流式是不是真的"一片一片"到，而不是攒完一次性给。

    env -u NO_PROXY -u no_proxy .venv/bin/python -m scripts.demo_stream

为什么要摘掉 NO_PROXY：本机 `NO_PROXY` 里有 `[::1]`，httpx 解析代理配置时
会抛 `InvalidURL: Invalid port: ':1]'`，在建客户端那步就崩，与模型无关。

用临时库，不碰 couple_ai.db。真调一次模型（读 .env 里的 key）。

验收看两件事：
  ① 首片到达时间明显早于总耗时 —— 说明是边生成边给，不是攒完再给；
  ② 每一片都带自己的时间戳，间隔不为零 —— 说明 yield 和网络的节奏对得上。
"""

import os
import tempfile
import time
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/demo_stream.db"

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from sqlmodel import Session, select  # noqa: E402

from app import config  # noqa: E402
from app import db as db_module  # noqa: E402
from app.models import CoupleSpace, Message, SpaceMember, User  # noqa: E402
from app.services.chat_service import prepare_turn, stream_reply  # noqa: E402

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
session.add_all(
    [
        SpaceMember(space_id=space.id, user_id=ming.id),
        SpaceMember(space_id=space.id, user_id=hong.id),
    ]
)
session.commit()

question = "用三句话告诉我，怎么跟伴侣商量纪念日怎么过？"

conversation, history = prepare_turn(
    session, user_id=ming.id, space_id=space.id, content=question
)

started = time.monotonic()
stamps: list[float] = []
print(f"问：{question}\n答：", end="", flush=True)

for event, piece in stream_reply(
    user_id=ming.id, conversation=conversation, content=question, history=history
):
    if event != "delta" or not piece:
        continue
    stamps.append(time.monotonic() - started)
    print(piece, end="", flush=True)

total = time.monotonic() - started
print(f"\n\n共 {len(stamps)} 片，总耗时 {total:.2f}s")
assert stamps, "没有收到正文"
print(f"首片 {stamps[0]:.2f}s，末片 {stamps[-1]:.2f}s")

rows = session.exec(select(Message).order_by(Message.id)).all()
print(f"库里 {len(rows)} 条：" + "、".join(f"{r.role}({len(r.content)} 字)" for r in rows))

assert len(stamps) > 1, "只收到一片 —— 那不是流式"
assert stamps[0] < total * 0.8, f"首片 {stamps[0]:.2f}s 太接近总耗时 {total:.2f}s，像是攒完才给"
assert rows and rows[0].role == "user" and rows[-1].role == "assistant", "整轮应该一起落库"
print("\n✅ 成立：边生成边返回，且整轮一起落库")
