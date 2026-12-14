"""首句验收不能只看 HTTP 200。"""

import pytest

from scripts.check_first_turn import read_answer


class Stream:
    headers = {"content-type": "text/event-stream; charset=utf-8"}

    def __init__(self, *lines):
        self.lines = lines

    def raise_for_status(self):
        pass

    def iter_lines(self):
        return iter(self.lines)


DELTA = 'data: {"delta":"你好"}'
DONE = 'data: {"done":true}'


def test_answer_with_heartbeat():
    stream = Stream(": ping", "", DELTA, 'data: {"delta":"！"}', DONE)
    assert read_answer(stream) == "你好！"


@pytest.mark.parametrize("lines", [
    (DELTA,),
    (DONE,),
    (DELTA, 'data: {"error":"生成中断"}', DONE),
    (DELTA, DONE, DELTA),
    (DELTA, DONE, DONE),
])
def test_reject_incomplete_or_invalid_stream(lines):
    with pytest.raises(ValueError):
        read_answer(Stream(*lines))
