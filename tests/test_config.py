"""部署形态的配置检查（`APP_ENV=production` 时缺一项就起不来）。

这些检查的价值只有一个：把「第一个用户发消息时才 500」提前到「进程根本起不来」。
所以测试的重点不是「能通过」，而是**每条该拦的都能单独拦下来**。
"""

import pytest

from app import config


GOOD = {
    "APP_ENV": "production",
    "JWT_SECRET": "x" * 40,
    "DATABASE_URL": "mysql+pymysql://u:p@127.0.0.1:3306/couple_ai?charset=utf8mb4",
    "CORS_ORIGINS": "https://couple.example.com",
    "EMBED_BACKEND": "fastembed",
    "DEEPSEEK_API_KEY": "sk-test",
}


def test_complete_production_env_has_no_problems():
    assert config.production_problems(GOOD) == []


def test_development_env_is_never_checked(monkeypatch):
    """本机开发缺一堆也能跑 —— 否则每次拉代码都要先配齐生产变量。"""
    assert config.production_problems({"APP_ENV": "development"}) == []


@pytest.mark.parametrize(
    "key, value, fragment",
    [
        # 换成短串 = 谁都能签 token
        ("JWT_SECRET", "short", "JWT_SECRET"),
        # 生产环境不许回退到 SQLite（换个进程就锁库、也没法多实例）
        ("DATABASE_URL", "sqlite:///couple_ai.db", "SQLite"),
        ("DATABASE_URL", "", "DATABASE_URL"),
        # 不显式配来源，前端域名换了才发现
        ("CORS_ORIGINS", "", "CORS_ORIGINS"),
        # 占位后端无语义，检索等于随机
        ("EMBED_BACKEND", "placeholder", "EMBED_BACKEND"),
        # 没 key，第一个用户发消息才报错
        ("DEEPSEEK_API_KEY", "", "DEEPSEEK_API_KEY"),
    ],
)
def test_each_missing_piece_is_caught_individually(key, value, fragment):
    env = dict(GOOD)
    env[key] = value

    problems = config.production_problems(env)

    assert len(problems) == 1, problems
    assert fragment in problems[0]


def test_load_refuses_incomplete_production_env(monkeypatch):
    """不是「记一条 warn 继续跑」，是直接抛 —— 起不来比带病上线好。"""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    with pytest.raises(RuntimeError) as caught:
        config.load()

    message = str(caught.value)
    assert "DATABASE_URL" in message
    assert "CORS_ORIGINS" in message


def test_load_still_requires_a_secret_in_development(monkeypatch):
    """开发环境可以缺别的，但签名密钥不能缺（否则谁都能伪造 token）。"""
    monkeypatch.setattr(config, "_secret", None)
    monkeypatch.delenv("JWT_SECRET", raising=False)

    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        config.load()


def test_load_in_development_sets_the_secret(monkeypatch):
    monkeypatch.setattr(config, "_secret", None)
    monkeypatch.setenv("JWT_SECRET", "dev-secret-0123456789abcdef")
    monkeypatch.setenv("APP_ENV", "development")

    config.load()

    assert config.get_secret() == b"dev-secret-0123456789abcdef"
