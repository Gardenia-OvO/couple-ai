"""日志格式：一行一条，时间 + 级别 + 模块 + 正文。

为什么要统一：默认没有 handler 时，`log.info` 会被 root 的兜底级别压掉
（只有 WARNING 以上才显示）。业务里打了日志却什么也看不到，比不打更迷惑。

`LOG_LEVEL` 可以覆盖，默认 INFO：每个请求一行、每次模型调用一行。
排查问题时设 DEBUG，不会因为日志太吵而改代码。
"""

import logging
import os


def setup_logging() -> None:
    raw = (os.getenv("LOG_LEVEL") or "INFO").strip().upper()
    level = getattr(logging, raw, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # 避免 HTTP 客户端的调试日志输出请求参数。
    for name in ("httpx", "httpx2", "httpcore"):
        logger = logging.getLogger(name)
        logger.setLevel(max(logging.WARNING, logger.level))
