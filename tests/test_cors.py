"""跨源准入（CORS）：手机和另一台电脑上的前端，能不能访问这台机器的后端。

这一层最容易「后端一切正常、前端就是不动」：浏览器在拿到响应**之前**就
按 CORS 头拦掉了，请求根本没到业务代码，后端日志里一片干净。所以这几条
只能从 HTTP 层看响应头，不能靠调服务层函数。

两个来源要区分清楚：
  · 本机前端（localhost:5173）
  · 手机访问电脑的局域网地址（192.168.x.x:5173）—— 这个地址随 WiFi 变
"""

LOCAL = "http://localhost:5173"
LAN = "http://192.168.31.11:5173"


def preflight(client, origin: str):
    """浏览器在真发请求之前先问的那一句。"""
    return client.options(
        "/api/auth/login",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )


def test_local_dev_server_is_allowed(client):
    response = preflight(client, LOCAL)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == LOCAL


def test_lan_address_is_allowed(client):
    """手机连同一个 WiFi 时用的就是这种地址，写死一个会在换网后失效。"""
    response = preflight(client, LAN)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == LAN


def test_real_request_carries_the_header(client):
    """预检过了还不够：真正的请求也要带这个头，否则浏览器照样丢响应。

    这里故意不带 token —— 401 是对的，但 401 也必须带着 CORS 头，
    否则前端连「你没登录」这句话都读不到。
    """
    response = client.get("/api/spaces", headers={"Origin": LAN})

    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == LAN


def test_foreign_origin_gets_no_permission(client):
    """别的站点的脚本不能借用户的浏览器读这个后端的数据。"""
    response = client.get("/api/spaces", headers={"Origin": "https://evil.example"})

    assert "access-control-allow-origin" not in response.headers


def test_streaming_endpoint_is_also_allowed(client, demo, monkeypatch):
    """流式接口同样要过跨源这一关 —— 它是前端最依赖的那个。"""
    from tests.test_chat_stream_http import use_fake_model

    use_fake_model(monkeypatch, ["好"])
    from app.security import create_token
    from tests.helpers import TEST_SECRET, auth

    response = client.post(
        f"/api/spaces/{demo['space_a']}/chat/stream",
        json={"content": "在吗"},
        headers={**auth(create_token(demo["ming"], TEST_SECRET)), "Origin": LAN},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == LAN


def test_packaged_app_origins_are_allowed(client):
    """打包后的 App 里页面不是 http：Android 是 https://localhost，iOS 是 capacitor://localhost。

    这两个 Origin 都没有端口、协议也不一样，正则漏掉它们的话，
    **装到手机上的包里每一个请求都会被浏览器内核拦掉**，而后端日志一片干净。
    """
    for origin in ("https://localhost", "capacitor://localhost"):
        response = client.get("/api/spaces", headers={"Origin": origin})

        assert response.status_code == 401
        assert response.headers["access-control-allow-origin"] == origin
