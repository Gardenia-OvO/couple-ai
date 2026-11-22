"""真模型 + 真接口：工具调用跑在 HTTP 上（第八天的验收）。

和 `scripts/demo_tools.py` 的区别只在一个字：那个直接调 `run_tools`，
这个走 `POST /api/spaces/{id}/chat` 一路到底——注册、建空间、发消息、
查库。它证明的是「接上了」，不是「循环能跑」。

用临时数据库，不碰 couple_ai.db：

    env -u NO_PROXY -u no_proxy .venv/bin/python scripts/demo_tools_http.py
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_tmp = tempfile.mkdtemp(prefix="couple-ai-demo-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/demo.db"
os.environ.setdefault("JWT_SECRET", "demo-only-secret-0123456789abcdef")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Message  # noqa: E402

QUESTIONS = [
    "今天几号，星期几？",
    "我们从 2026-10-15 开始，到今天多少天了？",
]


def main() -> None:
    with TestClient(app) as client:
        client.post("/api/auth/register", json={"username": "ming", "password": "couple2026"})
        token = client.post(
            "/api/auth/login", json={"username": "ming", "password": "couple2026"}
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        space_id = client.post(
            "/api/spaces", json={"spacename": "小明 & 小红"}, headers=headers
        ).json()["id"]
        print(f"空间 {space_id} 建好（临时库 {_tmp}）")

        for question in QUESTIONS:
            response = client.post(
                f"/api/spaces/{space_id}/chat",
                json={"content": question},
                headers=headers,
            )
            print(f"\n问：{question}")
            print(f"状态码：{response.status_code}")
            print(f"答：{response.json().get('answer')}")

        with Session(db.get_engine()) as session:
            rows = session.exec(select(Message)).all()
        print(f"\n落库 {len(rows)} 条：")
        for row in rows:
            print(f"  [{row.role}] {row.content[:60]}")


if __name__ == "__main__":
    main()
