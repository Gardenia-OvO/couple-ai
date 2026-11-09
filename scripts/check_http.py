"""认证接口的 HTTP 验收脚本。跑：.venv/bin/python -m scripts.check_http

用临时数据库 + FastAPI TestClient，不启动服务、不联网、不碰 couple_ai.db。
"""

import os
import tempfile

tmpdir = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{tmpdir}/http_check.db"

from fastapi.testclient import TestClient  # noqa: E402

from app import db as db_module  # noqa: E402
from app.main import app  # noqa: E402

db_module.reset_engine()

with TestClient(app) as client:
    # ① 注册 → 201
    r = client.post("/api/auth/register", json={"username": "xiaoming", "password": "couple2026"})
    print("注册:", r.status_code, r.json())
    assert r.status_code == 201, f"注册应该 201，实际 {r.status_code}"
    body = r.json()
    assert body["username"] == "xiaoming"
    assert isinstance(body["id"], int) and body["id"] > 0
    assert "password" not in str(body), f"响应体泄露了密码相关字段: {body}"
    print("① 注册 201 ✓")

    # ② 重名注册 → 409
    r = client.post("/api/auth/register", json={"username": "xiaoming", "password": "other"})
    print("重名:", r.status_code, r.json())
    assert r.status_code == 409, f"重名应该 409，实际 {r.status_code}"
    print("② 重名 409 ✓")

    # ③ 登录 → 200 + token
    r = client.post("/api/auth/login", json={"username": "xiaoming", "password": "couple2026"})
    print("登录:", r.status_code, r.json())
    assert r.status_code == 200, f"登录应该 200，实际 {r.status_code}"
    token = r.json()["token"]
    assert token.count(".") == 2, f"token 不像 JWT: {token}"
    print("③ 登录 200 ✓")

    # ④ 密码错 → 401
    r = client.post("/api/auth/login", json={"username": "xiaoming", "password": "wrong"})
    print("密码错:", r.status_code, r.json())
    assert r.status_code == 401, f"密码错应该 401，实际 {r.status_code}"
    pwd_wrong_body = r.json()

    # ⑤ 用户不存在 → 401，且响应体与 ④ 完全一致
    r = client.post("/api/auth/login", json={"username": "nobody", "password": "wrong"})
    print("无此人:", r.status_code, r.json())
    assert r.status_code == 401, f"无此人应该 401，实际 {r.status_code}"
    assert r.json() == pwd_wrong_body, f"两种失败响应不同，会泄露用户名是否存在:\n  {pwd_wrong_body}\n  {r.json()}"
    print("④⑤ 登录失败 401 且无法区分 ✓")

db_module.reset_engine()
print("\n全部通过")
