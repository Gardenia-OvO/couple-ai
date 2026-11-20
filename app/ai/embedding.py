"""嵌入：把一段文本变成一串定长的数。

**这里的实现是占位品，不是真的语义嵌入。** 它做的是「字符 hash 分桶」：
每个字（和相邻两字）用 md5 摊到一个固定维度上，带正负号累加。

能做到的三件事：
  1. 同一段文本永远得到同一个向量（md5 跨进程稳定，不像内置 hash()）；
  2. 不同文本几乎必然得到不同向量；
  3. 分享字词的文本（「不吃香菜」和「香菜不吃」）会有一点相似度。

做不到的事，一定要记住：
  - 它不懂意思。「不吃香菜」和「讨厌香菜」在它眼里毫不相干；
  - 相似度的数值没有语义含义，第 2 块的检索效果在这个基础上评估没有意义。
  第 4 块换成真模型时，整个 embed 的**函数体**会被替换掉，
  外面的调用方（retrieve_memories）一行不用改 —— 这就是把接缝留在这里的理由。
"""

import hashlib

import numpy as np

# 输出维度。改这个数会改变所有已存的向量，所以换真模型前它就是个占位值。
EMBED_DIM = 64

# 固定的盐。不写死的话，换个前缀所有向量都会变，和历史数据对不上。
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


def embed(text: str) -> list[float]:
    """文本 → EMBED_DIM 个浮点数。

    每个 n-gram 贡献 +1 或 -1：落在哪一维、给什么符号，都由 md5 决定。
    用 md5 而不是 Python 的 hash()，是因为 hash() 每个进程带不同的随机种子
    —— 同样一句话，重启一次就换一个向量，第 2 块的检索会莫名失效。
    """
    vec = np.zeros(EMBED_DIM, dtype=float)
    for gram in _grams(text):
        digest = hashlib.md5(_SALT + gram.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % EMBED_DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vec[index] += sign
    return [float(x) for x in vec]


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
