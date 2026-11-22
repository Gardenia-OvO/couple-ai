"""真模型跑一遍流式工具调用（第八天的验收）。

分两段，因为两件事要看的东西不一样：

**第一段（走 HTTP）**：帧的**内容与顺序**。
  `{"tool": ...}` 必须在正文之前、`{"done": true}` 在最后、没有 `error`，
  并且落库仍然只有一问一答。

**第二段（直接调 `stream_reply`）**：字是**一片片到的**还是攒完给的。
  这一段不能走 TestClient —— 它会把整条流缓冲起来一次性交给你，
  于是每一帧的时间戳都一样，看起来像「攒完再给」。11-20 那个坑就是这么来的。

为什么心跳在本机通常一帧都没有：模型首字 ~2s，短于 15s 的心跳间隔。
它防的是长推理和慢网络，不是日常。

跑法（NO_PROXY 含 [::1] 会拖垮 httpx，必须绕）：

    env -u NO_PROXY -u no_proxy .venv/bin/python scripts/probe_stream_tools.py
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_tmp = tempfile.mkdtemp(prefix="couple-ai-stream-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/demo.db"
os.environ.setdefault("JWT_SECRET", "demo-only-secret-0123456789abcdef")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Message  # noqa: E402
from app.services.chat_service import prepare_turn, stream_reply  # noqa: E402

QUESTION = "今天几号？我们从 2026-10-15 在一起，到今天多少天了？"


def via_http() -> tuple[int, int]:
    """第 1 段：帧的顺序与落库。"""
    with TestClient(app) as client:
        account = {"username": "ming", "password": "couple2026"}
        user_id = client.post("/api/auth/register", json=account).json()["id"]
        token = client.post("/api/auth/login", json=account).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        space_id = client.post(
            "/api/spaces", json={"spacename": "小明 & 小红"}, headers=headers
        ).json()["id"]

        print(f"问：{QUESTION}\n")
        buffer, frames = "", []
        with client.stream(
            "POST",
            f"/api/spaces/{space_id}/chat/stream",
            json={"content": QUESTION},
            headers=headers,
        ) as response:
            for chunk in response.iter_text():
                buffer += chunk
                while "\n\n" in buffer:
                    block, buffer = buffer.split("\n\n", 1)
                    frames.append(block)

        events = [json.loads(block.removeprefix("data: ")) for block in frames]
        kinds = [next(iter(event)) for event in events]
        text = "".join(event.get("delta", "") for event in events)
        print("帧顺序（前 10 个）：", kinds[:10])
        print(f"共 {len(frames)} 帧：delta×{kinds.count('delta')} tool×{kinds.count('tool')} "
              f"ping×{kinds.count('ping')} done×{kinds.count('done')} error×{kinds.count('error')}")
        print(f"工具帧位置：{[i for i, k in enumerate(kinds) if k == 'tool']}")
        print(f"正文前 60 字：{text[:60]}")

    with Session(db.get_engine()) as session:
        rows = session.exec(select(Message)).all()
    print(f"落库 {len(rows)} 条：{[row.role for row in rows]}")

    return space_id, user_id


def via_service(space_id: int, user_id: int) -> None:
    """第 2 段：直接调服务层，才量得到「一片片到」的节奏。"""
    print("\n—— 直接调 stream_reply（不走 HTTP，才看得见节奏）——")
    with Session(db.get_engine()) as session:
        conversation, history = prepare_turn(
            session, user_id=user_id, space_id=space_id, content="今天几号？"
        )
        started = time.monotonic()
        stamps: list[tuple[float, str]] = []
        for kind, payload in stream_reply(
            session, conversation=conversation, content="今天几号？", history=history
        ):
            stamps.append((time.monotonic() - started, kind))

    deltas = [at for at, kind in stamps if kind == "delta"]
    print(f"共 {len(stamps)} 个事件，首片 {deltas[0]:.2f}s，末片 {deltas[-1]:.2f}s")
    print(f"工具帧：{[f'{at:.2f}s' for at, kind in stamps if kind == 'tool']}")
    print(f"心跳 {sum(1 for _, kind in stamps if kind == 'ping')} 次")
    # 判据只看「首片和末片之间有没有跨度」：攒完再给的实现里这两个数会相等
    # （第一批字节就是最后一批）。不要用「首片 < 总耗时 × 0.8」这种阈值——
    # 回答短的时候，生成阶段本来就只占零点几秒。
    spread = deltas[-1] - deltas[0]
    verdict = "边生成边给 ✅" if spread > 0.01 else "⚠ 首片≈末片，这次没观察到分流"
    print(f"首片到末片的跨度：{spread:.2f}s —— {verdict}")


if __name__ == "__main__":
    space, user = via_http()
    via_service(space, user)
