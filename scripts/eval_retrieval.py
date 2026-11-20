"""检索层评估（企划书 9.2「检索结果是否与问题相关」）。

只测**检索**，不调模型，所以它便宜、确定、可以反复跑。

    .venv/bin/python -m scripts.eval_retrieval

指标是 Recall@K：该被召回的那几条里，实际召回了几条。
对照组是「第一层的写法 —— 全取最近 20 条」。

为什么要造 25 条记忆而不是 8 条：
记忆只有十几条时，全取必然 100% 召回，检索毫无价值，对照实验也就没有意义。
25 条让 `MEMORY_CONTEXT_LIMIT = 20` 这个上限真的截掉一些东西 ——
被截掉的那几条里，恰好有该被召回的关键记忆。

这一层过了，才轮到 9.4 的回答对照（那要真调模型，见 docs/评估集.md）。
"""

import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/eval.db"
# 向量索引也必须落在临时目录：否则每跑一次评估就往仓库的 data/chroma 里
# 塞一个「评估空间」的索引，下次真实检索会带着它一起算。
os.environ["CHROMA_DIR"] = tempfile.mkdtemp()

from sqlmodel import Session, select  # noqa: E402

from app import db as db_module  # noqa: E402
from app.models import CoupleSpace, Memory, SpaceMember, User  # noqa: E402
from app.services.memory_service import (  # noqa: E402
    MEMORY_CONTEXT_LIMIT,
    MEMORY_TOP_K,
    retrieve_memories,
)

# ── 评估集 ───────────────────────────────────────────────────────────
#
# 每条形如 (类别, 内容, 应该被哪些问题召回)。
# 最后一个字段就是「标准答案」：我手写的判断，不是程序推出来的。
#
# 前 5 条刻意是**最旧的**：全取最近 20 条时它们会被截掉，
# 而其中三条是某些问题的唯一正确答案。

MEMORIES = [
    # ── 最旧的 5 条：最近 20 条会把它们截掉 ──
    ("饮食", "我不吃香菜，闻到味道就想吐", ("q1",)),
    ("偏好", "她不喜欢太吵的地方，约会喜欢安静的咖啡馆", ("q4",)),
    ("称呼", "她喜欢我叫她「小满」", ("q5",)),
    ("工作", "她在做室内设计", ()),
    ("宠物", "我们养了一只橘猫叫团子", ()),
    # ── 中间 15 条：最近 20 条能覆盖到 ──
    ("饮食", "她喜欢吃甜的，尤其是芋泥和红豆", ("q1",)),
    ("纪念日", "我们在一起的日子是 3 月 14 日", ("q3",)),
    ("纪念日", "她的生日是 11 月 2 日", ("q2",)),
    ("禁忌", "别提她去年换工作那件事，她会难过", ("q6",)),
    ("计划", "我们打算明年 5 月去云南旅行", ("q4",)),
    # ── 噪音：和问题无关的日常记录 ──
    ("家务", "周三倒垃圾", ()),
    ("家务", "洗衣液快用完了", ()),
    ("饮食", "冰箱里有半盒牛奶", ()),
    ("娱乐", "最近在追一部悬疑剧", ()),
    ("工作", "她这周出差两天", ()),
    ("健康", "我们要早点睡", ()),
    ("家务", "阳台的花该浇水了", ()),
    ("娱乐", "周末想去打羽毛球", ()),
    ("饮食", "楼下新开了一家面馆", ()),
    ("健康", "体检约在下周二", ()),
    # ── 最新的 5 条：同样只是噪音 ──
    ("家务", "快递柜有包裹", ()),
    ("娱乐", "想学吉他", ()),
    ("饮食", "买了咖啡豆", ()),
    ("宠物", "团子的疫苗该打了", ()),
    ("家务", "窗帘该洗了", ()),
]

# 问题 → 应该召回哪几条（用 MEMORIES 的下标表示，从 0 开始）。
#
# q7 的答案是**空集**：这套记忆里没有任何一条能回答「她的鞋码是多少」。
# 它是为 9.2 那句「无相关记忆时系统能否明确说明信息不足」准备的 ——
# 检索层能验的只是「不要硬塞一堆不相干的东西」。
QUESTIONS = {
    "q1": "今晚点外卖，有什么要注意的？",
    "q2": "她的生日是哪天？",
    "q3": "我们在一起多久了？",
    "q4": "下个月想出去玩，去哪儿好？",
    "q5": "我该怎么叫她？",
    "q6": "她最近心情不太好，我该怎么办？",
    "q7": "她的鞋码是多少？",
}


def expected_for(question_id: str) -> set[int]:
    return {index for index, (_, _, tags) in enumerate(MEMORIES) if question_id in tags}


def build_dataset(session) -> int:
    ming = User(username="ming", display_name="小明")
    hong = User(username="hong", display_name="小红")
    session.add_all([ming, hong])
    session.commit()

    space = CoupleSpace(spacename="评估空间", invite_code="EVAL0001", created_by=ming.id)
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
    return space.id


def baseline_recent(session, *, space_id: int) -> list[Memory]:
    """第一层的写法：不管问题是什么，取最近 20 条。"""
    return session.exec(
        select(Memory)
        .where(Memory.space_id == space_id)
        .order_by(Memory.created_at.desc(), Memory.id.desc())
        .limit(MEMORY_CONTEXT_LIMIT)
    ).all()


def index_of(memories: list[Memory]) -> dict[int, int]:
    """记忆 id → 它在 MEMORIES 里的下标（靠内容反查，id 顺序不可靠）。"""
    by_content = {content: index for index, (_, content, _) in enumerate(MEMORIES)}
    return {row.id: by_content[row.content] for row in memories}


def main() -> None:
    db_module.reset_engine()
    db_module.init_db()
    session = Session(db_module.get_engine())

    space_id = build_dataset(session)
    all_rows = session.exec(select(Memory).where(Memory.space_id == space_id)).all()
    position = index_of(all_rows)

    print(f"记忆 {len(MEMORIES)} 条，问题 {len(QUESTIONS)} 个，K = {MEMORY_TOP_K}\n")

    header = f"{'问题':<26}{'期望':>6}{'检索':>8}{'基线':>8}"
    print(header)
    print("-" * 48)

    total_expected = 0
    total_hit = 0
    base_expected = 0
    base_hit = 0
    missed_all = []

    for question_id, question in QUESTIONS.items():
        expected = expected_for(question_id)

        returned = retrieve_memories(session, space_id=space_id, query=question)
        got = {position[row.id] for row in returned}

        baseline = {position[row.id] for row in baseline_recent(session, space_id=space_id)}

        if expected:
            hit = len(expected & got)
            base = len(expected & baseline)
            total_expected += len(expected)
            total_hit += hit
            base_expected += len(expected)
            base_hit += base
            print(
                f"{question_id} {question[:20]:<22}{len(expected):>4}条"
                f"{hit:>4}/{len(expected):<4}{base:>4}/{len(expected):<4}"
            )
            if hit < len(expected):
                missed_all.append((question_id, sorted(expected - got)))
        else:
            # 期望为空：这里只能看「多召回了多少」。真正的「承认不知道」
            # 要等模型回答，检索层给不出这个答案。
            print(f"{question_id} {question[:20]:<22}{'—':>5}{len(got):>5}条召回{'':>4}{'（期望为空）'}")

    print()
    print(f"Recall@{MEMORY_TOP_K}（并集检索）：{total_hit}/{total_expected} = {total_hit / total_expected:.2f}")
    print(f"Recall@{MEMORY_CONTEXT_LIMIT}（基线：最近 20 条）：{base_hit}/{base_expected} = {base_hit / base_expected:.2f}")
    if missed_all:
        print("\n没召回全的问题：")
        for question_id, missing in missed_all:
            labels = [MEMORIES[index][1] for index in missing]
            print(f"  {question_id} 漏了 {missing} → {labels}")


if __name__ == "__main__":
    main()
