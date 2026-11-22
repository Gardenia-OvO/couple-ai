"""用户名规则：2–20 个字符，中文 / 字母 / 数字 / 下划线 / 短横线。

规则本身很小，但它管的是「两个人在花名册里分得清谁是谁」——
空串、一个字符、带空格的用户名都会让这句话不成立。

三条边界值得单独记：
  ① 首尾空白先 strip：注册「ming」、登录「 ming 」必须进同一个账号
  ② 不合规 → 400 InvalidUsername，文案要能直接显示给用户
  ③ **登录**时不报格式错误，只报「用户名或密码错误」——否则登录页
     又能被用来探测「这个用户名是否合规」
"""

import pytest

from app.services.auth_service import USERNAME_RULE


def register(client, username, password="couple2026"):
    return client.post("/api/auth/register", json={"username": username, "password": password})


def login(client, username, password="couple2026"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


@pytest.mark.parametrize(
    "username",
    [
        "ming",
        "小明",
        "ming_2026",
        "ming-hong",
        "小 明".replace(" ", ""),         # 小明
        "a1",                              # 最短
        "x" * 20,                          # 最长
        "情侣空间2026",
    ],
)
def test_valid_usernames_are_accepted(client, username):
    assert register(client, username).status_code == 201


@pytest.mark.parametrize(
    "username",
    [
        "",                    # 空
        "   ",                 # 只有空白（strip 后是空）
        "a",                   # 太短
        "x" * 21,              # 太长
        "小 明",               # 中间有空格
        "ming hong",
        "ming!",
        "ming@home",
        "小明。",              # 中文标点
        "😀😀",                # emoji
        "ming\nhong",          # 换行
        "ming\thong",          # 制表符
    ],
)
def test_invalid_usernames_are_400(client, username):
    response = register(client, username)

    assert response.status_code == 400
    assert response.json()["error"] == "InvalidUsername"
    assert response.json()["detail"] == USERNAME_RULE


def test_trimming_is_symmetric(client):
    """注册带空格、登录不带（以及反过来）都要找到同一个账号。"""
    assert register(client, "  ming  ").status_code == 201

    assert login(client, "ming").status_code == 200
    assert login(client, " ming ").status_code == 200


def test_duplicate_after_trimming_is_409(client):
    assert register(client, "ming").status_code == 201

    response = register(client, "  ming  ")

    assert response.status_code == 409
    assert response.json()["error"] == "UsernameAlreadyExist"


def test_username_is_saved_trimmed(client):
    register(client, "  ming  ")
    body = client.post("/api/auth/login", json={"username": "ming", "password": "couple2026"}).json()

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['token']}"}).json()
    assert me["username"] == "ming", "首尾空白被一起存进去了"


@pytest.mark.parametrize("username", ["", "a", "ming!", "小 明"])
def test_login_with_bad_format_is_401_not_400(client, username):
    """格式不合规在登录页只表现成「用户名或密码错误」——不暴露规则。"""
    response = login(client, username)

    assert response.status_code == 401
    assert response.json()["error"] == "InvalidCredentials"
    assert response.json()["detail"] == "用户名或密码错误"


def test_rule_string_is_user_facing():
    """这句话会原样显示在注册页上，长度和标点都按界面来。"""
    assert "2–20" in USERNAME_RULE
    assert "中文" in USERNAME_RULE
