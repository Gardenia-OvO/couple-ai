"""SQLModel 最小示例：走完「声明表 → 建表 → 写入 → 查询」四步。

    .venv/bin/python -m scripts.demo_sqlmodel

只建一张两字段的表，够看清结构就行。
跑完会生成 mini.db，随便删，重跑会重建。
"""

from __future__ import annotations

import os

from sqlmodel import Field, Session, SQLModel, create_engine, select

# ========== 1. 声明表 ==========
# 一个普通的 Python 类，但它同时是「数据库里的一张表」。
# 开关就是 table=True —— 去掉它，这就只是个普通数据类，不会建表。


class Notebook(SQLModel, table=True):
    """笔记本。只要两个字段，够看清结构。"""

    __tablename__ = "notebooks"

    # 主键。为什么是 int | None 而不是 int？新建对象时数据库还没分配编号，
    # 那一刻它就是 None。写 int 就等于逼自己瞎填一个号。
    id: int | None = Field(default=None, primary_key=True)

    # 普通字段。没有默认值 = 必须传。
    name: str


# ========== 2. 建表 ==========
if os.path.exists("mini.db"):
    os.remove("mini.db")

engine = create_engine("sqlite:///mini.db")
# 注意：create_all 靠的是 SQLModel.metadata 这个全局注册表。
# 每个声明了 table=True 的类，在【定义时】就自动登记进去了。
SQLModel.metadata.create_all(engine)
print("① 建表完成，登记在册的表：", list(SQLModel.metadata.tables))

# ========== 3. 写入 ==========
with Session(engine) as session:
    session.add(Notebook(name="购物清单"))
    session.add(Notebook(name="约会计划"))
    session.commit()  # 到这里才真正写进数据库

# ========== 4. 查询 ==========
with Session(engine) as session:
    rows = session.exec(select(Notebook)).all()

print("② 查出来：")
for row in rows:
    print(f"     id={row.id}  name={row.name}")

print()
print("③ 结论：")
print("     - 类 = 表；实例 = 一行；属性 = 一列")
print("     - id 是数据库给的，不是你给的")
print("     - add() 只是排队，commit() 才落库")
