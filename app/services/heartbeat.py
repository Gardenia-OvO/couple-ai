"""给流式接口加心跳：等模型的时候，别让连接看起来已经死了。

问题：SSE 的价值是「边生成边给」，但**生成之前**那段时间（模型推理、还没出
第一个 token）一个字节都没有。中间任何一层（浏览器、nginx、代理、手机网络）
都可能在这段安静里判定连接已死并掐掉它。

为什么非要换一个线程：源生成器里是一次**阻塞**的网络读。同一根线程在等它
返回的时候，没有任何机会去执行「该发心跳了」这一句。要么把「等」和「发」
拆到两根线程，要么整条路改成 async —— 后者的改动面比这个函数大得多，而且
会把「同步的数据库会话」拖进异步上下文。

线程的边界划在「模型流」这一层，**不包含数据库**：调用方负责攒字和落库，
都在原线程里（见 `agent.stream_tools` 的说明）。
"""

from queue import Empty, Queue
from threading import Event, Thread

# 心跳帧的形态定在这里（不是 SSE 文本）：
# 「怎么把它写成一行字节」是路由层的事，这一层只管「该发了」。
PING = ("ping", None)

# 15 秒：常见代理的空闲超时多在 60 秒以上，留足余量；再密就是白流量。
HEARTBEAT_SECONDS = 15.0


def with_heartbeat(source, *, interval_seconds: float = HEARTBEAT_SECONDS, ping=PING):
    """把 `source` 放到工作线程里跑；主线程每 `interval_seconds` 没收到东西就吐一次 ping。

    产出的是 `source` 原本的每一项，中间插入 `ping`。`source` 抛异常时，
    异常在**消费方**抛出（保持「谁消费谁负责处理」的形状，路由层的 try/except
    才能照常工作）。
    """
    queue: Queue = Queue()
    finished = object()
    stop = Event()

    def pump() -> None:
        try:
            for item in source:
                if stop.is_set():
                    break
                queue.put((item, None))
        except BaseException as exc:  # noqa: BLE001 —— 原样交给消费方
            queue.put((None, exc))
        finally:
            queue.put((finished, None))
            # 生成器的关闭放在它自己的线程里做：别的线程调 close()
            # 会撞上「generator already executing」。
            closer = getattr(source, "close", None)
            if closer is not None:
                try:
                    closer()
                except Exception:  # noqa: BLE001
                    pass

    worker = Thread(target=pump, daemon=True, name="sse-heartbeat")
    worker.start()

    try:
        while True:
            try:
                item, error = queue.get(timeout=interval_seconds)
            except Empty:
                yield ping
                continue

            if item is finished:
                return
            if error is not None:
                raise error
            yield item
    finally:
        # 客户端断线时生成器会被 close()：让工作线程在下一次拿到东西后尽快收手。
        stop.set()
