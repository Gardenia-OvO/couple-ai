# 部署用的后端镜像。
#
# 为什么不是「一个文件搞定」：这个项目多两样东西——向量索引（Chroma 的目录）
# 和嵌入模型（95MB 的 onnx）。它们都必须在**卷**里，否则每次重建容器
# 都要重下模型、历史上的记忆也检索不到。

# Python 版本跟 .venv 一致（3.14）。如果 Docker Hub 上没有这个 tag，
# 改成 3.12-slim 也行——requirements 里的包都有 3.12 的 wheel。
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    # 向量索引和模型缓存都在 /data 下，挂一个卷就够
    CHROMA_DIR=/data/chroma \
    FASTEMBED_CACHE=/data/fastembed

WORKDIR /app

# curl 给 HEALTHCHECK 用；build-essential 是「某个包没有 wheel、只能源码编译」
# 时的保险（真正编译时还需要 libgomp，onnxruntime 用它）。
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# 先装依赖再拷代码：改业务代码不会让依赖层失效
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts

VOLUME ["/data"]

EXPOSE 8000

# 起始 40 秒：fastembed 第一次加载模型要一点时间
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

# 单 worker：SSE + 后台落库线程都在进程内，多 worker 不会更稳
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
