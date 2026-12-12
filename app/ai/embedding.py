"""嵌入：把一段文本变成一串定长的数。

两种后端，由环境变量 `EMBED_BACKEND` 选：

  - `fastembed`（默认）：BAAI/bge-small-zh-v1.5，512 维，**真语义**。
    首次运行会从 HF 镜像下载约 95MB 的模型，之后走本地缓存。
  - `placeholder`：字符 hash 分桶，64 维，**完全没有语义**。
    它不懂意思，只保证「同一句话永远同一个向量、不同话基本不同」。
    `pytest` 用这个（见 tests/conftest.py），因为测试不能依赖网络和 100MB 模型。

为什么要留两套：测试守的是「接口的形状与性质」（定长、稳定、可区分），
这些性质与后端无关；而「检索准不准」只能拿真模型量，那是
`scripts/eval_retrieval.py` 的事。把这两件事混在一起，会导致要么测试很慢，
要么效果没人量。

接缝只有一个 `embed()`：换模型、换后端、以后塞进 Chroma，调用方都不动。
"""

import hashlib
import os
from pathlib import Path

import numpy as np

# 国内直连 huggingface.co 会 TLS 断流（2026-11-20 实测），必须走镜像。
# 用 setdefault，让外部显式设置的值优先。
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

MODEL_NAME = "BAAI/bge-small-zh-v1.5"

BACKEND = os.environ.get("EMBED_BACKEND", "fastembed")

# 模型缓存放哪。
#
# 不给默认值的话 fastembed 会落在系统临时目录（/tmp/fastembed_cache）：重启
# 一次就没了，下次启动重下 95MB（实测 21.8s，而且发生在**第一句聊天**上）。
# 所以默认放进项目的 data/（已在 .gitignore 里），和 Chroma 一样当派生数据。
# 部署时仍然建议用 FASTEMBED_CACHE 指到持久卷，别放在容器临时层。
_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = os.environ.get("FASTEMBED_CACHE") or str(_ROOT / "data" / "fastembed")

# 两个后端的维度必须各自固定：它可以随后端变，但不可以在同一后端里变。
EMBED_DIM = 512 if BACKEND == "fastembed" else 64

_model = None


def _get_model():
    """懒加载：测试和 health check 不该为一个没用到的东西付 95MB 的下载。"""
    global _model
    if _model is None:
        from fastembed import TextEmbedding

        _model = TextEmbedding(model_name=MODEL_NAME, cache_dir=CACHE_DIR or None)
    return _model


def warm_up() -> bool:
    """启动时把模型加载好，别让第一句聊天替全站付这 95MB 的加载时间。

    实测：缓存命中时一次加载 0.3–0.7s；首次下载 95MB 约 22s。这两种代价放在
    启动阶段都能看见、都能等，放在用户第一句话里就只是「卡住」。

    返回 False = 这个后端没有模型可加载（placeholder），调用方不必打日志。
    """
    if BACKEND == "placeholder":
        return False
    _get_model()
    embed("预热")     # 只构造 TextEmbedding 还不够：让 ONNX 会话真正跑一次
    return True


def embed(text: str) -> list[float]:
    """文本 → EMBED_DIM 个浮点数。

    空文本返回全零向量（两种后端一致）。这不是偷懒：`cosine` 对零向量
    有明确处理（返回 0.0），而一个会抛异常的分支只会让调用方到处写 try。
    """
    if BACKEND == "placeholder":
        return _placeholder_embed(text)

    if not text.strip():
        return [0.0] * EMBED_DIM

    vector = next(iter(_get_model().embed([text])))
    return [float(x) for x in vector]


def cosine(a: list[float], b: list[float]) -> float:
    """两个向量的夹角余弦。

    长度不一致会直接 ValueError（numpy 的 matmul 检查），不会静默截断。
    任一向量是零向量时返回 0.0：除零会得到 nan，而 nan 在排序里
    既不会报错也不会消失，只会让某条结果莫名其妙地掉了。
    """
    va = np.array(a, dtype=float)
    vb = np.array(b, dtype=float)
    norm = np.linalg.norm(va) * np.linalg.norm(vb)
    if norm == 0.0:
        return 0.0
    return float(va @ vb / norm)


# ── 以下是占位后端 ────────────────────────────────────────────────────
#
# 留着不是为了「以后可能用得上」，而是因为 tests/conftest.py 默认走它：
# 105 条测试要在 3 秒内跑完，不能因为嵌入模型而变成「先下 95MB」。

_SALT = b"couple-ai/placeholder-embed/v1"


def _grams(text: str):
    """单字 + 相邻两字。

    只取单字的话，「香菜不吃」和「不吃香菜」拿到的是同一批字符，
    向量会完全一样；加上两字组合，顺序就参与进来了。
    """
    for ch in text:
        yield ch
    for i in range(len(text) - 1):
        yield text[i : i + 2]


def _placeholder_embed(text: str) -> list[float]:
    """字符 hash 分桶，带正负号。

    用 md5 而不是 Python 的 hash()，因为 hash() 每个进程带随机种子：
    同样一句话，重启一次就换一个向量，检索会莫名失效。
    """
    vec = np.zeros(EMBED_DIM, dtype=float)
    for gram in _grams(text):
        digest = hashlib.md5(_SALT + gram.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % EMBED_DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vec[index] += sign
    return [float(x) for x in vec]
