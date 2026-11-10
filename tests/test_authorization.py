"""越权测试：不是自己空间的人，必须被挡在门外。

注意这里测的是「授权」（你有没有资格动这个空间），不是「认证」（你是谁）。
所以 token 直接用 create_token 签一个就行，不必真的走一遍登录——
注册 + scrypt 哈希每次 40ms，对这个测试要证明的东西毫无帮助。
"""

from app.security import create_token

from tests.helpers import TEST_SECRET


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_missing_token_401(client, demo):
    """不带 token → 401，而且不该碰到业务逻辑。"""
    r = client.post(f"/api/spaces/{demo['space_a']}/chat", json={"content": "在吗"})
    print(r.status_code, r.json())
    assert r.status_code == 401


def test_forged_token_401(client, demo):
    """签名不对的 token → 401（改一位签名）。"""
    token = create_token(demo["ming"], TEST_SECRET)
    forged = token[:-3] + ("AAA" if not token.endswith("AAA") else "BBB")
    r = client.post(
        f"/api/spaces/{demo['space_a']}/chat",
        json={"content": "在吗"},
        headers=auth(forged),
    )
    print(r.status_code, r.json())
    assert r.status_code == 401


def test_other_space_member_403(client, demo):
    """小刚（space_b 的人）拿自己的合法 token 打 space_a → 403。

    这是最容易漏的一条：token 是真的、用户是真的、空间也是真的，
    唯一的问题是「这个人不属于这个空间」。
    """
    r = client.post(
        f"/api/spaces/{demo['space_a']}/chat",
        json={"content": "我想偷看"},
        headers=auth(create_token(demo["gang"], TEST_SECRET)),
    )
    print(r.status_code, r.json())
    assert r.status_code == 403


def test_space_not_exist_404(client, demo):
    """空间不存在 → 404（而不是 403，避免泄露"这个 id 有没有人用"）。"""
    r = client.post(
        "/api/spaces/999999/chat",
        json={"content": "有这个地方吗"},
        headers=auth(create_token(demo["ming"], TEST_SECRET)),
    )
    print(r.status_code, r.json())
    assert r.status_code == 404

