"""独立进程验收启动后的第一轮聊天。默认用替身，--live 调用真实模型。"""

import argparse
import json
import os
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient


def read_answer(response):
    response.raise_for_status()
    if not response.headers.get("content-type", "").startswith("text/event-stream"):
        raise ValueError("聊天接口未返回 SSE")
    pieces = []
    done = False
    for line in response.iter_lines():
        if not line or line.startswith(":"):
            continue
        if done or not line.startswith("data:"):
            raise ValueError("事件格式或结束顺序异常")
        event = json.loads(line[5:])
        if "error" in event:
            raise ValueError(f"生成失败：{event['error']}")
        if event.get("done") is True:
            done = True
        elif "delta" in event:
            pieces.append(event["delta"])
        elif "tool" not in event:
            raise ValueError("未知聊天事件")
    answer = "".join(pieces)
    if not done or not answer.strip():
        raise ValueError("缺少正文或完成事件")
    return answer


def check_turn(client):
    account = {"username": "first_turn", "password": "DemoPass123!"}
    client.post("/api/auth/register", json=account).raise_for_status()
    login = client.post("/api/auth/login", json=account).raise_for_status()
    client.headers["Authorization"] = "Bearer " + login.json()["token"]
    space = client.post("/api/spaces", json={"spacename": "首句验收"}).raise_for_status()
    path = f"/api/spaces/{space.json()['id']}"
    question = "用一句话给我一个周末约会建议。"
    response = client.post(path + "/chat/stream", json={"content": question})
    answer = read_answer(response)
    conversations = client.get(path + "/conversations").raise_for_status().json()
    if len(conversations) != 1:
        raise ValueError("首轮应只创建一个会话")
    url = f"/api/conversations/{conversations[0]['id']}/messages"
    page = client.get(url).raise_for_status().json()
    rows = [(m["role"], m["content"]) for m in page["items"]]
    if page["has_more"] or rows != [("user", question), ("assistant", answer)]:
        raise ValueError("历史记录与首轮问答不一致")
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="使用真实模型，会消耗额度")
    args = parser.parse_args()
    with TemporaryDirectory() as root:
        os.environ.update(
            DATABASE_URL=f"sqlite:///{root}/chat.db",
            CHROMA_DIR=f"{root}/chroma",
            CHAT_STUB="0" if args.live else "1",
        )
        from app.main import app

        with TestClient(app) as client:
            answer = check_turn(client)
        mode = "真实模型" if args.live else "演示替身"
        print(f"{mode}首轮通过，正文、完成事件和历史一致。回复：{answer}")


if __name__ == "__main__":
    main()
