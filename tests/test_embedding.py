"""嵌入与相似度的行为约束。

这一层是「向量检索」的地基，但它现在**不代表任何语义**：`embed` 是假的，
`cosine` 算出来的数只反映字符层面的巧合。所以这个文件此刻守的不是
「检索准不准」，而是几条更朴素、而且换真模型后依然必须成立的性质：

1. 方向：同向是 1、垂直是 0、反向是 -1；
2. 归一化：同向但长度不同的向量也必须给 1（漏掉除以模长时这里会变成 2）；
3. 稳定：同一段文本不管算几次、在哪个进程里算，都必须是同一个向量；
4. 可区分：不同的文本必须落到不同的向量上；
5. 零向量不出 nan。

`cosine` 的输入全部手写，不经过 `embed`：这样它可以单独验证，
不必等上游写好。
"""

import os
from pathlib import Path

import pytest

from app.ai.embedding import EMBED_DIM, cosine, embed


# ── cosine ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "a, b, expected",
    [
        ([1, 0], [0, 1], 0.0),     # 垂直：一个指 x 轴，一个指 y 轴
        ([1, 0], [1, 0], 1.0),     # 自己跟自己
        ([1, 0], [-1, 0], -1.0),   # 反向
        ([1, 0], [2, 0], 1.0),     # 归一化：同向、长度 2 倍，仍然是 1
    ],
)
def test_cosine(a, b, expected):
    """四种角度关系。

    第四条是唯一能抓住「漏了除以模长」的：错版实现会给 2.0。
    前三条正版错版都给同一个数，所以它们守的是方向、不是归一化。
    """
    assert cosine(a, b) == pytest.approx(expected)


def test_cosine_of_zero_vector_is_zero_not_nan():
    """零向量和谁都没有夹角，但绝不能给 nan。

    nan 不会报错，它只会在排序里悄悄让某条结果消失。
    ``embed("")`` 恰好就会产出零向量 —— 这不是假想的输入，是空消息。
    """
    assert cosine([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_cosine_rejects_mismatched_lengths():
    """维度不一致必须响，而不是静默截断。"""
    with pytest.raises(ValueError):
        cosine([1.0, 0.0], [1.0, 0.0, 0.0])


# ── embed ────────────────────────────────────────────────────────────


def test_embed_returns_fixed_dimension_of_floats():
    vector = embed("我不吃香菜")
    assert len(vector) == EMBED_DIM
    assert all(isinstance(x, float) for x in vector)


def test_embed_is_deterministic():
    """两次算、两个进程算，必须是同一个向量。

    Python 内置 hash() 每个进程带随机种子，用它实现这一条会直接红。
    """
    assert embed("我不吃香菜") == embed("我不吃香菜")


def test_embed_distinguishes_different_texts():
    dislike = embed("我不吃香菜")
    dinner = embed("今晚我想点个外卖")

    assert dislike != dinner
    assert cosine(dislike, dinner) < 1.0


def test_same_text_has_cosine_one():
    """自己跟自己的相似度是 1 —— 检索时「完全命中」的那个极端。"""
    vector = embed("纪念日是 5 月 20 日")
    assert cosine(vector, vector) == pytest.approx(1.0)


def test_embed_of_empty_text_is_the_zero_vector():
    """空文本没有 n-gram，累加不出东西来 —— 记为已知行为，而不是意外。"""
    assert embed("") == [0.0] * EMBED_DIM


# ── 启动预热 ─────────────────────────────────────────────────────────

def test_warm_up_is_free_for_the_placeholder_backend(monkeypatch):
    """placeholder 没有模型：预热必须直接返回，不能顺手触发加载。"""
    from app.ai import embedding

    def boom(*args, **kwargs):
        raise AssertionError("placeholder 不该加载模型")

    monkeypatch.setattr(embedding, "_get_model", boom)
    monkeypatch.setattr(embedding, "embed", boom)

    assert embedding.warm_up() is False


def test_warm_up_loads_the_model_and_runs_once(monkeypatch):
    """真后端：既构造模型，也真跑一次（ONNX 会话是在第一次推理时才热的）。"""
    from app.ai import embedding

    steps = []
    monkeypatch.setattr(embedding, "BACKEND", "fastembed")
    monkeypatch.setattr(embedding, "_get_model", lambda: steps.append("model") or object())
    monkeypatch.setattr(embedding, "embed", lambda text: steps.append(text) or [0.0])

    assert embedding.warm_up() is True
    assert steps == ["model", "预热"]


def test_default_model_cache_lives_in_the_project():
    """默认缓存必须落在仓库里，否则重启一次就要重下 95MB。"""
    from app.ai import embedding

    if os.getenv("FASTEMBED_CACHE"):
        pytest.skip("显式设置了 FASTEMBED_CACHE")

    expected = Path(embedding.__file__).resolve().parents[2] / "data" / "fastembed"
    assert Path(embedding.CACHE_DIR) == expected
