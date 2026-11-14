def test_register_returns_201(client):
    r = client.post("/api/auth/register", json={"username": "xiaoming", "password": "couple2026"})

    assert r.status_code == 201

def test_register_response_shape(client):
    r = client.post("/api/auth/register", json={"username": "xiaoming", "password": "couple2026"})
    assert r.status_code == 201
    body = r.json()
    assert set(body) == {"id", "username"}

def test_register_never_returns_password(client):
    r = client.post("/api/auth/register", json={"username": "xiaoming", "password": "couple2026"})
    assert r.status_code == 201
    assert b"password" not in r.content.lower()

def test_duplicate_username_409(client):
    r1 = client.post("/api/auth/register", json={"username": "xiaoming", "password": "couple2026"})
    r2 = client.post("/api/auth/register", json={"username": "xiaoming", "password": "couple2026"})
    assert r1.status_code == 201
    assert r2.status_code == 409

def test_login_returns_jwt(client):
    client.post("/api/auth/register",json={"username": "xiaoming", "password": "couple2026"})
    r = client.post("/api/auth/login", json={"username": "xiaoming", "password": "couple2026"})
    assert r.status_code == 200
    token = r.json()["token"]          # ← 填字段名
    assert token.count(".") == 2

def test_failed_logins_are_indistinguishable(client):
    client.post("/api/auth/register",json={"username": "xiaoming", "password": "couple2026"})

    r1 = client.post("/api/auth/login", json={"username": "xiaoming", "password": "123"})
    r2 = client.post("/api/auth/login", json={"username": "daming", "password": "couple2026"})
    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r1.json() == r2.json()