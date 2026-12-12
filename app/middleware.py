"""请求计时：每个请求一行，带一个能对上客户端日志的 request id。

注意计时的边界：`call_next` 返回的是**响应头已经就绪**，不是响应体发完。
所以：

  · 普通接口：这个毫秒数就是整条请求的耗时；
  · SSE（/chat/stream）：这是**首字节时间**，不是整轮生成时间。整轮看
    `metrics_report.py` 汇总的 `llm` 事件，那里的 ms / ttft 才是模型那段。

不记 query string：里面可能有用户输入，日志只留路径。
"""

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

log = logging.getLogger(__name__)


class RequestMetrics(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:8]
        started = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            # 交给 FastAPI 的异常处理之前先留一行：否则 500 只在 ASGI 日志里
            # 留一段 traceback，对不上是哪个请求、哪个 id。
            elapsed = (time.perf_counter() - started) * 1000
            log.warning(
                "api %s %s -> 500 %.1fms rid=%s",
                request.method,
                request.url.path,
                elapsed,
                request_id,
            )
            raise

        elapsed = (time.perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request_id
        log.info(
            "api %s %s -> %d %.1fms rid=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed,
            request_id,
        )
        return response
