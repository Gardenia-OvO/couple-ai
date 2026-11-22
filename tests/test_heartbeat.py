"""心跳：等模型的那段安静里，连接不能看起来已经死了。

这一层唯一要证明的事：**源卡住的时候会吐 ping，源正常的时候 ping 不添乱**。

三条里第二条和第三条最容易漏——一个只写了「能吐 ping」的版本，可能会在
源结束之后不退出（挂住客户端），也可能会把源抛的异常吞掉（前端再也收不到
error 帧）。所以它们分开测。
"""

import time

import pytest

from app.services.heartbeat import PING, with_heartbeat


def slow_items(count=3, delay=0.05):
    """一个「每项都要等一会儿才来」的源，模拟模型推理/网络读的阻塞。"""
    for index in range(count):
        time.sleep(delay)
        yield ("delta", str(index))


def test_pings_appear_while_waiting():
    """等得比 interval 久，就必须有 ping 填补这段安静，而正文一项不少。"""
    events = list(with_heartbeat(slow_items(), interval_seconds=0.01))

    kinds = [kind for kind, _ in events]
    assert kinds.count("ping") >= 2
    assert [payload for kind, payload in events if kind == "delta"] == ["0", "1", "2"]


def test_ending_stops_the_stream():
    """源结束就结束：多吐一个 ping、或者挂住不返回，都会让客户端等下去。"""
    events = list(with_heartbeat(iter([("delta", "a")]), interval_seconds=1))

    assert events == [("delta", "a")]


def test_ping_shape_is_what_the_route_expects():
    """心跳的 payload 是 None：路由只靠 kind 决定怎么写字节。"""
    events = list(with_heartbeat(slow_items(count=1, delay=0.05), interval_seconds=0.01))

    assert PING in events
    assert all(kind == "ping" for kind, _ in events if _ is None)


def test_source_exception_reaches_the_consumer():
    """源抛异常时，异常必须在消费方抛出——否则路由层的 error 帧就没了。"""

    def boom():
        yield ("delta", "半句")
        raise RuntimeError("网络断了")

    received = []
    with pytest.raises(RuntimeError):
        for event in with_heartbeat(boom(), interval_seconds=1):
            received.append(event)

    assert received == [("delta", "半句")]


def test_closing_the_consumer_does_not_raise():
    """客户端中途断开时，生成器会被 close()：这里不能炸，也不能等很久。"""
    gen = with_heartbeat(slow_items(count=10, delay=0.05), interval_seconds=1)

    assert next(gen) == ("delta", "0")
    gen.close()
