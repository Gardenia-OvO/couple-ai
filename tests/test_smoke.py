"""冒烟测试：一轮成功对话，数据库应该多两条消息。"""

from sqlmodel import select

from app.models import Message
from app.services.chat_service import send_message
from tests.helpers import make_stream


def test_success_saves_two_messages(session, demo):
    factory = make_stream(["记", "下", "了。"])

    answer = send_message(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="我们第一次见面在图书馆。",
        stream_factory=factory,
    )

    assert answer == "记下了。"

    rows = session.exec(select(Message)).all()
    assert [(r.role, r.content) for r in rows] == [
        ("user", "我们第一次见面在图书馆。"),
        ("assistant", "记下了。"),
    ]
