"""移动端 API 的双人冒烟：真 HTTP、真库、真模型（一次），不碰界面。

和 `tests/` 的区别：那些用假模型、临时库，守的是契约；这个跑在
**正在运行的后端 + 开发库**上，守的是「装到手机上之后，两个人真的能各走一遍」。

覆盖 2026-11-22 的六件事：
  ① 消息带发送者（对方说的话不能显示成「我发的」）
  ② 会话能新建、能点名续写（不串到别的会话）
  ③ 记忆能看/记/删，且删不了对方记的
  ④ 登录发一对凭证；refresh 轮换；重放旧串 401；退出后失效
  ⑤ 用户名规则：不合规 400，中文可用

跑法（后端要先起在 8000）：

    env -u NO_PROXY -u no_proxy .venv/bin/python scripts/smoke_mobile_api.py
    API=http://192.168.31.11:8000 env -u NO_PROXY -u no_proxy .venv/bin/python scripts/smoke_mobile_api.py
"""

import os
import sys
import time

import httpx

API = os.getenv("API", "http://127.0.0.1:8000").rstrip("/")
STAMP = str(int(time.time()))
PASSWORD = "smoke2026"

# 每次跑都用新账号，不和开发库里已有的数据打架
MING = f"smoke_a_{STAMP}"
HONG = f"smoke_b_{STAMP}"

client = httpx.Client(base_url=API, timeout=60)

passed = 0


def check(condition, label: str) -> None:
    global passed
    if not condition:
        print(f"✗ {label}")
        sys.exit(1)
    passed += 1
    print(f"✓ {label}")


def call(method: str, path: str, *, token: str | None = None, **kwargs):
    headers = {"Content-Type": "application/json", **kwargs.pop("headers", {})}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = client.request(method, path, headers=headers, **kwargs)
    return response


def register_and_login(username: str) -> str:
    r = call("POST", "/api/auth/register", json={"username": username, "password": PASSWORD})
    check(r.status_code == 201, f"注册 {username}")
    r = call("POST", "/api/auth/login", json={"username": username, "password": PASSWORD})
    check(r.status_code == 200, f"登录 {username}")
    return r.json()["token"]


def main() -> int:
    token_a = register_and_login(MING)
    token_b = register_and_login(HONG)

    me_a = call("GET", "/api/auth/me", token=token_a).json()
    me_b = call("GET", "/api/auth/me", token=token_b).json()
    check(me_a["username"] == MING and me_b["username"] == HONG, "/auth/me 各自返回自己")
    check(
        set(me_a) == {"id", "username", "display_name", "phone", "avatar", "birthday", "hobbies", "gender", "area"},
        "/auth/me 返回资料字段，但不泄露 password_hash",
    )

    # ── 空间：A 建、B 凭邀请码加入 ─────────────────────────────
    space = call("POST", "/api/spaces", token=token_a, json={"spacename": "冒烟情侣空间"}).json()
    r = call("POST", "/api/spaces/join", token=token_b, json={"invite_code": space["invite_code"]})
    check(r.status_code == 201 and r.json()["id"] == space["id"], "B 凭邀请码加入同一个空间")

    # ── 资料：个人资料各自改，空间资料双方共享 ─────────────────
    phone_a = f"139{STAMP[-8:]}"
    r = call(
        "PATCH",
        "/api/auth/me",
        token=token_a,
        json={
            "display_name": "冒烟阿明",
            "phone": phone_a,
            "birthday": "2000-03-02",
            "hobbies": "摄影、散步",
        },
    )
    check(r.status_code == 200 and r.json()["phone"] == phone_a, "A 绑定手机号并改资料")
    r = call(
        "PATCH",
        "/api/auth/me",
        token=token_b,
        json={"display_name": "冒烟小红", "birthday": "2001-05-20", "hobbies": "画画"},
    )
    check(r.status_code == 200 and r.json()["display_name"] == "冒烟小红", "B 改自己的资料")

    r = call(
        "PATCH",
        f"/api/spaces/{space['id']}",
        token=token_b,
        json={"anniversary": "2024-03-02", "description": "一起把日子过成喜欢的样子。"},
    )
    check(r.status_code == 200, "B 能改空间资料（不是只有创建者能改）")
    shared = call("GET", f"/api/spaces/{space['id']}", token=token_a).json()
    check(
        shared["anniversary"] == "2024-03-02" and shared["description"].startswith("一起"),
        "A 看到 B 改的空间资料（双方共享同一份）",
    )

    members = call("GET", f"/api/spaces/{space['id']}/members", token=token_b).json()
    check({one["username"] for one in members} == {MING, HONG}, "花名册里两个人都在")
    check(
        {one["display_name"] for one in members} == {"冒烟阿明", "冒烟小红"},
        "花名册带双方昵称（空间资料卡片要用）",
    )
    check(
        all("phone" not in one for one in members),
        "花名册不带手机号（同处一个空间不代表手机号互相可见）",
    )

    # ── 会话：A 新建、B 也能看到（会话是空间级的）────────────────
    travel = call(
        "POST", f"/api/spaces/{space['id']}/conversations", token=token_a, json={"title": "旅行计划"}
    ).json()
    titles = [one["title"] for one in call(
        "GET", f"/api/spaces/{space['id']}/conversations", token=token_b
    ).json()]
    check("旅行计划" not in titles, "刚建、还没说话的会话不进历史")

    # ── 发消息：真模型一次，验发送者 ──────────────────────────
    r = call(
        "POST",
        f"/api/spaces/{space['id']}/chat",
        token=token_a,
        json={"content": "我叫小明，记住我不吃香菜", "conversation_id": travel["id"]},
    )
    check(r.status_code == 200 and r.json()["answer"], "A 在指定会话里问了一句（真模型）")

    titles = [one["title"] for one in call(
        "GET", f"/api/spaces/{space['id']}/conversations", token=token_b
    ).json()]
    check("旅行计划" not in titles, "说过第一句之后，会话仍然只有本人能看见")

    hidden = call(
        "GET", f"/api/conversations/{travel['id']}/messages?limit=50", token=token_b
    )
    check(hidden.status_code == 404, "另一半打开这段对话得到 404")

    page = call(
        "GET", f"/api/conversations/{travel['id']}/messages?limit=50", token=token_a
    ).json()
    check(len(page["items"]) == 2, "一问一答两条都落库")
    check(page["items"][0]["user_id"] == me_a["id"], "用户那条记下了发送者（A）")
    check(page["items"][1]["user_id"] is None, "AI 那条没有发送者")

    r = call(
        "POST",
        f"/api/spaces/{space['id']}/chat",
        token=token_b,
        json={"content": "那今晚别点香菜", "conversation_id": travel["id"]},
    )
    check(r.status_code == 404, "另一半不能接着这段私聊说")

    # ── 新会话不串台 ─────────────────────────────────────────
    daily = call(
        "POST", f"/api/spaces/{space['id']}/conversations", token=token_a, json={"title": ""}
    ).json()
    check(daily["title"] == "新的对话", "空标题先给占位符")

    # 拿 space_b 的会话 id 往 space_a 写 → 404（用另一个空间造一条）
    other_space = call(
        "POST", "/api/spaces", token=token_b, json={"spacename": "另一个空间"}
    ).json()
    foreign = call(
        "POST", f"/api/spaces/{other_space['id']}/conversations", token=token_b, json={"title": "外人"}
    ).json()
    r = call(
        "POST",
        f"/api/spaces/{space['id']}/chat",
        token=token_a,
        json={"content": "想写进去", "conversation_id": foreign["id"]},
    )
    check(r.status_code == 404, "别的空间的会话 id → 404，不串台")

    # ── 记忆：看 / 记 / 删（只有记录者能删）────────────────────
    r = call(
        "POST",
        f"/api/spaces/{space['id']}/memories",
        token=token_a,
        json={"content": "我不吃香菜", "category": "饮食"},
    )
    check(r.status_code == 201, "A 记下一条")
    memory = r.json()

    rows = call("GET", f"/api/spaces/{space['id']}/memories", token=token_b).json()
    check(not rows and memory["visibility"] == "private", "默认私人，B 看不到")
    r = call("PATCH", f"/api/memories/{memory['id']}", token=token_a,
             headers={"If-Match": memory["etag"]}, json={"visibility": "shared"})
    check(r.status_code == 200, "记录者主动共享")
    memory = r.json()
    rows = call("GET", f"/api/spaces/{space['id']}/memories", token=token_b).json()
    check([row["content"] for row in rows] == ["我不吃香菜"], "授权后 B 能看到这条")
    check(rows[0]["created_by"] == me_a["id"], "记着是谁记的")

    r = call("DELETE", f"/api/memories/{memory['id']}", token=token_b)
    check(r.status_code == 403 and r.json()["error"] == "NotMemoryOwner", "B 删不了 A 记的")
    r = call("DELETE", f"/api/memories/{memory['id']}", token=token_a, headers={"If-Match": memory["etag"]})
    check(r.status_code == 204, "A 删得掉自己记的")

    # ── 长期登录：refresh 轮换 ────────────────────────────────
    pair = call("POST", "/api/auth/login", json={"username": MING, "password": PASSWORD}).json()
    check(bool(pair.get("refresh_token")), "登录同时发了 refresh token")
    check(pair.get("expires_in", 0) > 0, "登录告诉了客户端 access token 还剩多久")

    fresh = call("POST", "/api/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    check(fresh.status_code == 200, "用 refresh 换到新的一对")
    rotated = fresh.json()
    check(
        call("POST", "/api/auth/refresh", json={"refresh_token": pair["refresh_token"]}).status_code == 401,
        "旧的 refresh 轮换后立刻失效（重放 401）",
    )
    check(
        call("GET", "/api/auth/me", token=rotated["token"]).json()["username"] == MING,
        "新的 access token 能用",
    )
    check(
        call("POST", "/api/auth/logout", json={"refresh_token": rotated["refresh_token"]}).status_code == 204,
        "退出登录回 204",
    )
    check(
        call("POST", "/api/auth/refresh", json={"refresh_token": rotated["refresh_token"]}).status_code == 401,
        "退出之后 refresh 失效",
    )

    # ── 用户名规则 ────────────────────────────────────────────
    r = call("POST", "/api/auth/register", json={"username": "小明 红", "password": PASSWORD})
    check(r.status_code == 400 and r.json()["error"] == "InvalidUsername", "带空格的用户名 400")
    r = call("POST", "/api/auth/register", json={"username": f"中文_{STAMP}", "password": PASSWORD})
    check(r.status_code == 201, "中文 + 下划线的用户名可以注册")

    # ── 二人空间的上限 ────────────────────────────────────────
    token_c = register_and_login(f"smoke_c_{STAMP}")
    r = call(
        "POST",
        "/api/spaces/join",
        token=token_c,
        json={"invite_code": space["invite_code"]},
    )
    check(
        r.status_code == 409 and r.json()["error"] == "SpaceFull",
        "第三个人进不了已经满员的情侣空间",
    )

    print(f"\n全部通过：{passed} 项检查（{API}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
