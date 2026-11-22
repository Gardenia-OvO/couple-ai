"""「断线也存」的真实验收：读到第一帧就断开，过一会儿回来查历史。

单元测试用 `gen.close()` 模拟断开；这个脚本不模拟——它真的用一条 TCP 连接
发 SSE 请求，真的在读了一半时把连接关掉，让 uvicorn / Starlette 自己走
「客户端没了」那条路。三件事只有这里才验证得到：

  ① 服务端察觉断开之后，后台线程还在继续跑（不是跟着请求一起死）；
  ② 那一轮最终**落库**，且回答是完整的（不是半句）；
  ③ 断开之后重新拉历史，看到的就是「一问一答」。

跑法（后端先起在 8000，要有 .env 里那个真模型的 key）：

    env -u NO_PROXY -u no_proxy .venv/bin/python scripts/probe_disconnect.py
"""

import json
import os
import sys
import time

import httpx

API = os.getenv("API", "http://127.0.0.1:8000").rstrip("/")
STAMP = str(int(time.time()))
USERNAME = f"drop_{STAMP}"
PASSWORD = "couple2026"
QUESTION = "用三句话说说，情侣之间为什么需要记住对方的小事？"

WAIT_SECONDS = 40


def json_headers(token: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def main() -> int:
    with httpx.Client(base_url=API, timeout=60) as client:
        client.post("/api/auth/register", json={"username": USERNAME, "password": PASSWORD}).raise_for_status()
        token = client.post(
            "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
        ).json()["token"]
        space = client.post(
            "/api/spaces", headers=json_headers(token), json={"spacename": "断线测试"}
        ).json()

        # ① 发一句话，读到第一帧就断开
        first_frame = None
        with client.stream(
            "POST",
            f"/api/spaces/{space['id']}/chat/stream",
            headers=json_headers(token),
            json={"content": QUESTION},
        ) as response:
            assert response.status_code == 200, response.status_code
            for line in response.iter_lines():
                line = line.strip()
                if not line:
                    continue
                first_frame = line
                break  # ← 读到一帧就走人：with 退出时连接被关掉
        print(f"收到第一帧就断开：{first_frame[:80]!r}")

        conversation_id = client.get(
            f"/api/spaces/{space['id']}/conversations", headers=json_headers(token)
        ).json()[0]["id"]

        # ② 等后台把这一轮写完（不能立刻查，那时可能还没到落库那一步）
        deadline = time.time() + WAIT_SECONDS
        items = []
        while time.time() < deadline:
            time.sleep(1)
            items = client.get(
                f"/api/conversations/{conversation_id}/messages?limit=50",
                headers=json_headers(token),
            ).json()["items"]
            if len(items) >= 2:
                break
            print(f"  等后台写完…（现有 {len(items)} 条）")

        # ③ 断言
        if len(items) != 2:
            print(f"✗ 断开后没有落库：{len(items)} 条")
            return 1
        user_row, answer_row = items
        if user_row["role"] != "user" or user_row["content"] != QUESTION:
            print(f"✗ 用户那句不对：{user_row}")
            return 1
        if answer_row["role"] != "assistant" or len(answer_row["content"]) < 10:
            print(f"✗ 回答不完整：{answer_row}")
            return 1
        print(f"✓ 断开后落库：用户 {len(user_row['content'])} 字 / 回答 {len(answer_row['content'])} 字")
        print(f"✓ 回答开头：{answer_row['content'][:40]!r}")
        print("✓ 断线也存：成立")
        return 0


if __name__ == "__main__":
    sys.exit(main())
