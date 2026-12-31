"""回答层对照实验（企划书 9.4 的三组）。

    A 基础      只有人设 + 这一句问题
    B 多轮      A + 前面两轮对话（模拟「接着聊」）
    C 记忆      B + 检索出来的记忆（现在线上的真实行为）

判据：回答里有没有出现那条记忆的关键词（见 `scripts/eval_dataset.py` 的
`KEYWORDS`）。这是「事实一致性」的可操作代理 —— 便宜、可重复，但只认字面，
同义改写会漏判。

跑法（这条路径要联网，NO_PROXY 那个坑必须先摘掉）：

    env -u NO_PROXY -u no_proxy .venv/bin/python -m scripts.compare_rag

三组各问同样的问题，所以能看出「差异是不是来自记忆」，而不是来自措辞不同。
一共 3 × 问题数 次模型调用。
"""

import os
import tempfile
import time

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/compare.db"
os.environ["CHROMA_DIR"] = tempfile.mkdtemp()

from pathlib import Path  # noqa: E402

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app import db as db_module  # noqa: E402
from app.ai.chat import ask, system_prompt  # noqa: E402
from app.models import CoupleSpace, Memory, SpaceMember, User  # noqa: E402
from app.services.chat_service import build_system_prompt  # noqa: E402
from scripts.eval_dataset import MEMORIES, QUESTIONS, expected_keywords  # noqa: E402

# 选哪三个问题，是这个实验最容易做错的地方。
#
# 一开始我选的是 q1「今晚点外卖，有什么要注意的？」。跑出来 A、B 两组都是 ✅，
# 打开回答一看：模型在泛泛的送礼/点餐建议里**顺手举了个「比如有人不吃香菜」的例子**。
# 关键词命中了，但那条记忆它根本没见过 —— 这是假阳性。
#
# 教训：**关键词判据只对「不可猜测的事实」有效**。生日、纪念日、昵称这类，
# 没有记忆绝不可能说对；而「注意事项」「怎么哄人」这类开放建议里，
# 模型本来就会列举各种情况，字面命中说明不了任何事。
#
# 所以打分只用下面三个，q1 留在检索层（docs/评估集.md）作为失败证据。
RUN = ("q2", "q3", "q5")

# B、C 组的前置对话。两组必须有同一份历史，否则差异就不只是「有没有记忆」了。
SEED_TURNS = [
    HumanMessage(content="今天加班到九点，好累"),
    AIMessage(content="辛苦了，早点休息。"),
]

GROUPS = {
    "A": "只人设",
    "B": "人设 + 两轮历史",
    "C": "人设 + 历史 + 检索记忆",
}


def build_space(session) -> tuple[int, int]:
    ming = User(username="ming", display_name="小明")
    hong = User(username="hong", display_name="小红")
    session.add_all([ming, hong])
    session.commit()

    space = CoupleSpace(spacename="对照实验", invite_code="CMP0001", created_by=ming.id)
    session.add(space)
    session.commit()
    session.add_all(
        [
            SpaceMember(space_id=space.id, user_id=ming.id),
            SpaceMember(space_id=space.id, user_id=hong.id),
        ]
    )
    session.commit()

    for category, content, _ in MEMORIES:
        session.add(
            Memory(space_id=space.id, content=content, category=category, created_by=hong.id)
        )
    session.commit()
    return space.id, hong.id


def history_for(group: str, session, *, space_id: int, user_id: int, question: str) -> list:
    """各组的 system 消息不同，历史对话相同。问题本身由 ask() 追加。"""
    if group == "A":
        return [SystemMessage(content=system_prompt)]

    system = (
        system_prompt
        if group == "B"
        else build_system_prompt(session, user_id=user_id, space_id=space_id, query=question)
    )
    return [SystemMessage(content=system), *SEED_TURNS]


def hit(answer: str, keywords: tuple[str, ...]) -> bool:
    return bool(keywords) and any(word in answer for word in keywords)


def main() -> None:
    db_module.reset_engine()
    db_module.init_db()
    session = Session(db_module.get_engine())
    space_id, user_id = build_space(session)

    print(f"三组 × {len(RUN)} 问 = {3 * len(RUN)} 次模型调用\n")

    hits = {group: 0 for group in GROUPS}
    for question_id in RUN:
        question = QUESTIONS[question_id]
        keywords = expected_keywords(question_id)
        print(f"── {question_id}｜{question}")
        print(f"   关键词（出现即算用上了记忆）：{keywords or '（无，期望回答说明没记下）'}")

        for group, label in GROUPS.items():
            history = history_for(group, session, user_id=user_id, space_id=space_id, question=question)
            started = time.monotonic()
            answer = ask(question, history, label=group, verbose=False)
            cost = time.monotonic() - started

            ok = hit(answer, keywords)
            hits[group] += 1 if ok else 0
            mark = "✅" if ok else "❌"
            snippet = answer.replace("\n", " ")[:70]
            print(f"   {group} {mark} {cost:5.1f}s  {snippet}")
        print()

    print("== 汇总 ==")
    for group, label in GROUPS.items():
        print(f"  {group} {label:<22}{hits[group]}/{len(RUN)}")
    print(
        "\n读法：A → B 的差值是多轮上下文的作用（这里应该没有），"
        "B → C 的差值才是记忆检索的作用。"
    )


if __name__ == "__main__":
    main()
