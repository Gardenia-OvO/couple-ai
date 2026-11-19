"""探针：StreamingResponse 的生成器跑起来时，Depends 给的 session 还活着吗？

    .venv/bin/python -m scripts.probe_stream_session

为什么要测而不是查文档：FastAPI 0.106 改过一次 yield 依赖的退出时机，
"当前版本是哪一边"这种结论靠记忆不可靠。20 行探针比猜便宜。

2026-11-19 实测（FastAPI 0.143.3 / starlette 1.8.0）：三片都是 closed=False，
即整条流期间 session 可用。真正的坑不在关闭时机，在线程——
依赖在一处建 session，同步生成器由 starlette 丢进线程池迭代，可能是另一个线程。

这不是测试，pytest 的 testpaths=tests 也不会收集它。
"""
import time
from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

class FakeSession:
    def __init__(self):
        self.closed = False
    def close(self):
        self.closed = True

def get_session():
    s = FakeSession()
    try:
        yield s
    finally:
        s.close()

app = FastAPI()

@app.get("/stream")
def stream(session=Depends(get_session)):
    def gen():
        yield f"生成器第一片：session.closed={session.closed}\n"
        time.sleep(0.05)
        yield f"生成器第二片：session.closed={session.closed}\n"
        yield f"收尾：session.closed={session.closed}\n"
    return StreamingResponse(gen(), media_type="text/plain")

with TestClient(app) as c:
    r = c.get("/stream")
    print(r.text)
