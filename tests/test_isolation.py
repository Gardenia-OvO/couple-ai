"""交叉隔离测试。

第一天日志里写得很清楚：「仅凭回答内容还不足以严格证明历史隔离完全正确，
因为模型生成有随机性」。所以这里不再看模型答了什么，而是直接检查
**实际发给模型的消息列表**——隔离到底成没成立，这份列表说了算。

两个空间、四个人、四轮对话，互相都不该看到对方说过的任何一句话。
"""

from __future__ import annotations

from tests.helpers import headers, make_stream


def _setup_two_spaces(client):
    """建两个互相无关的情侣空间，各两人。"""
    people = {}
    for key, name in [("ming", "小明"), ("hong", "小红"), ("gang", "小刚"), ("lan", "小蓝")]:
        people[key] = client.post(
            "/api/users", json={"username": key, "display_name": name}
        ).json()

    space_a = client.post(
        "/api/spaces", json={"name": "小明 & 小红"}, headers=headers(people["ming"])
    ).json()
    client.post(
        "/api/spaces/join",
        json={"invite_code": space_a["invite_code"]},
        headers=headers(people["hong"]),
    )

    space_b = client.post(
        "/api/spaces", json={"name": "小刚 & 小蓝"}, headers=headers(people["gang"])
    ).json()
    client.post(
        "/api/spaces/join",
        json={"invite_code": space_b["invite_code"]},
        headers=headers(people["lan"]),
    )

    return space_a, space_b, people


def _texts(messages) -> str:
    return "\n".join(f"{type(m).__name__}: {m.content}" for m in messages)


def test_two_spaces_never_see_each_other(client, use_stream):
    """核心断言：A 的请求里没有 B 的任何一句话，B 的请求里也没有 A 的。"""
    space_a, space_b, people = _setup_two_spaces(client)
    factory = use_stream(make_stream(["好的，我记住了。"]))

    def chat(space, user, content):
        response = client.post(
            f"/api/spaces/{space['id']}/chat",
            json={"content": content},
            headers=headers(people[user]),
        )
        assert response.status_code == 200, response.text
        return response.json()

    # ① A 空间说猫  ② B 空间说兔子  ③ 各自追问
    chat(space_a, "ming", "我女朋友最喜欢的动物是猫。")
    chat(space_b, "gang", "我女朋友最喜欢的动物是兔子。")
    chat(space_a, "ming", "我女朋友最喜欢什么动物？")
    chat(space_b, "gang", "我女朋友最喜欢什么动物？")

    assert len(factory.calls) == 4, "四次对话应该对应四次模型调用"

    a_first, b_first, a_second, b_second = (_texts(messages) for messages in factory.calls)

    # 第一轮：各自只有自己那一句
    assert "猫" in a_first and "兔子" not in a_first
    assert "兔子" in b_first and "猫" not in b_first

    # 第二轮：只有自己的历史被带上了
    assert "猫" in a_second
    assert "兔子" not in a_second, "A 空间的请求里出现了 B 空间的内容"
    assert "兔子" in b_second
    assert "猫" not in b_second, "B 空间的请求里出现了 A 空间的内容"


def test_history_shape(client, use_stream):
    """顺带把「历史列表长什么样」钉住：一条 system 开头，长度按轮次增长。"""
    space_a, _, people = _setup_two_spaces(client)
    factory = use_stream(make_stream(["嗯嗯。", "记下了。"]))

    client.post(
        f"/api/spaces/{space_a['id']}/chat",
        json={"content": "我们第一次见面是在图书馆。"},
        headers=headers(people["ming"]),
    )
    client.post(
        f"/api/spaces/{space_a['id']}/chat",
        json={"content": "当时外面在下雨。"},
        headers=headers(people["hong"]),
    )

    first, second = factory.calls
    # 第一轮：system + 用户消息
    assert len(first) == 2
    assert type(first[0]).__name__ == "SystemMessage"
    assert type(first[1]).__name__ == "HumanMessage"

    # 第二轮：system + 用户 + 回答 + 用户（此时第二轮的回答还没产生）
    assert len(second) == 4
    assert [type(m).__name__ for m in second] == [
        "SystemMessage",
        "HumanMessage",
        "AIMessage",
        "HumanMessage",
    ]


def test_partner_shares_history_within_one_space(client, use_stream):
    """同一个空间里的两个人共享历史——这正是「情侣共同记忆」该有的样子。"""
    space_a, _, people = _setup_two_spaces(client)
    factory = use_stream(make_stream(["好的。"]))

    client.post(
        f"/api/spaces/{space_a['id']}/chat",
        json={"content": "下周三是我女朋友生日。"},
        headers=headers(people["ming"]),
    )
    client.post(
        f"/api/spaces/{space_a['id']}/chat",
        json={"content": "那天我该准备什么？"},
        headers=headers(people["hong"]),
    )

    _, second = factory.calls
    assert "下周三是我女朋友生日" in _texts(second), "同一个空间里应该能看到对方说过的话"


def test_outsider_cannot_touch_another_space(client, use_stream):
    """不是成员就什么都拿不到：读会话列表、读历史、发消息全部拦下。"""
    space_a, space_b, people = _setup_two_spaces(client)
    use_stream(make_stream(["不该被调用"]))

    # 小刚是 B 空间的人，拿 A 空间的 id 来试
    outsider = headers(people["gang"])

    response = client.get(f"/api/spaces/{space_a['id']}/conversations", headers=outsider)
    assert response.status_code == 403

    response = client.post(
        f"/api/spaces/{space_a['id']}/chat",
        json={"content": "偷偷看一眼"},
        headers=outsider,
    )
    assert response.status_code == 403

    # 反过来，A 空间的人也不能去 B 空间
    response = client.get(
        f"/api/spaces/{space_b['id']}/conversations", headers=headers(people["ming"])
    )
    assert response.status_code == 403


def test_conversation_cannot_be_reached_through_another_space(client, use_stream):
    """会话是挂在空间下的：拿 A 空间的会话 id 去 B 空间的路径里访问，必须 404。"""
    space_a, space_b, people = _setup_two_spaces(client)
    use_stream(make_stream(["好的。"]))

    created = client.post(
        f"/api/spaces/{space_a['id']}/chat",
        json={"content": "只属于 A 空间的一句话"},
        headers=headers(people["ming"]),
    ).json()
    conversation_id = created["conversation_id"]

    # 小刚是 B 空间的成员，B 空间是合法空间，但这个会话不属于 B
    response = client.get(
        f"/api/spaces/{space_b['id']}/conversations/{conversation_id}/messages",
        headers=headers(people["gang"]),
    )
    assert response.status_code == 404
