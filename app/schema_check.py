"""表结构体检：模型里写的表 / 列，数据库里是不是真的都有。

`init_db()` 只 `create_all` —— 表不存在就建，**表已存在就一个字都不改**。
所以「代码里加了 `users.gender`」这种改动，老库不会自己长出来：
表在、列不在，直到某条查询真的用到它才炸，而且是 500。

这里只读不写：把差的东西列出来，交给 `scripts/migrate_*.py` 或手工 ALTER。
不做自动补列：改库这件事应该由一个看得懂的脚本做，不该藏在启动流程里。
"""

from sqlalchemy import inspect
from sqlmodel import SQLModel


def missing_tables(engine) -> list[str]:
    """模型里有、库里没有的表。

    这些表会在下次启动时被 `create_all` 自动建出来，所以单独列，
    不算「必须手工处理」的问题。
    """
    existing = set(inspect(engine).get_table_names())
    return [name for name in SQLModel.metadata.tables if name not in existing]


def missing_columns(engine) -> list[str]:
    """库里缺的列，形如 `users.gender`。

    只检查已经存在的表：整张表都没有时，逐列报一遍没有意义。
    只看缺少的东西。库里多出来的列不算问题（旧字段还没删干净时也是这样），
    列类型变窄（TEXT → VARCHAR）也不在这里管 —— 那属于迁移脚本的活，
    而且 SQLite 本来就不强制类型。
    """
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())

    problems: list[str] = []
    for table_name, table in SQLModel.metadata.tables.items():
        if table_name not in existing:
            continue

        have = {column["name"] for column in inspector.get_columns(table_name)}
        for column in table.columns:
            if column.name not in have:
                problems.append(f"{table_name}.{column.name}")

    return problems


def schema_problems(engine) -> list[str]:
    """起步前的硬检查：缺表、缺列都算。

    启动流程里是 `init_db()` 之后调它 —— 那时表该建都已经建了，
    还缺表就说明建表本身失败了；缺列则是迁移没跑。两种都不该带着启动。
    """
    problems = [f"缺表：{name}" for name in missing_tables(engine)]
    problems += [f"缺列：{name}" for name in missing_columns(engine)]
    return problems
