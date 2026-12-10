"""数据库模型。

关于列类型：SQLModel 把 `str` 映射成 `VARCHAR(255)`（AutoString 的默认值）。
SQLite 不检查长度，所以开发期怎么都看不出来；换 MySQL 之后 255 就是**硬上限**，
超了整条插入失败（严格模式下报 `Data too long`，不是截断）。

因此凡是「长度由用户或模型决定」的字段都显式指定类型：

- `CONTENT`：普通长文本（一条回答、一条记忆、一段简介）
- `BLOB_TEXT`：可能到几百 KB 的文本（头像的 data URL），MySQL 要用 MEDIUMTEXT，
  因为 TEXT 的上限只有 64KB

`with_variant` 让同一个字段在两种库上各取各的类型，模型里不出现方言分支。
"""

from datetime import datetime, timezone

from sqlalchemy import Text, UniqueConstraint
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlmodel import Field, SQLModel

# 回答 / 记忆 / 简介这类正文：MySQL 的 TEXT 够用（64KB）
CONTENT = Text()
# 头像 data URL（后端上限 256KB）：MySQL 的 TEXT 装不下，要 MEDIUMTEXT（16MB）
BLOB_TEXT = Text().with_variant(MEDIUMTEXT(), "mysql")

def utcnow() -> datetime:
    """
    当前时间（带时区）。

    为什么不用 datetime.now()：它给的是"没有时区的本地时间"，数据库会拒绝；
    而且不带时区的时间一旦换服务器时区，历史数据就全错位。

    """
    return datetime.now(timezone.utc)

class User(SQLModel, table=True):
    """一个真人用户"""

    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True)
    display_name: str = Field(default="")
    # 手机号：正式环境里和账号绑定；测试阶段允许为空。
    # unique 在 SQLite 里允许多个 NULL，所以「都没绑」不会互相冲突。
    phone: str | None = Field(default=None, unique=True, index=True)
    # 头像存 data URL（前端压到 320×320 的 JPEG），不引对象存储。
    # 只接受 png/jpeg/webp 的 data:image，不接受 SVG——SVG 能带脚本。
    avatar: str = Field(default="", sa_type=BLOB_TEXT)
    birthday: str = Field(default="")          # YYYY-MM-DD，空串表示没填
    hobbies: str = Field(default="", sa_type=CONTENT)  # 自由文本，空串表示没填
    # 可选。空串表示没填。只接受 female / male，不凭名字猜。
    # 助手对另一半说「她 / 他」时用它；没填就用名字。
    gender: str = Field(default="")
    # 所在城市或区域。手机定位被拒绝时，周边搜索用它兜底。
    # 不进花名册：位置比爱好敏感，不因为同处一个空间就互相可见。
    area: str = Field(default="")
    created_at: datetime = Field(default_factory = utcnow)
    password_hash: str = Field(default="")

class CoupleSpace(SQLModel, table=True):
    """情侣空间"""

    __tablename__ = "couple_spaces"

    id: int | None = Field(default=None, primary_key=True)
    spacename: str
    invite_code: str = Field(unique=True)
    # 空间资料：两个人共享、都能改。纪念日同样用 YYYY-MM-DD 字符串，
    # 空串表示没填——不引入 date 类型是为了和 birthday 保持同一种读写口径。
    anniversary: str = Field(default="")
    description: str = Field(default="", sa_type=CONTENT)
    created_at: datetime = Field(default_factory = utcnow)
    created_by: int | None = Field(default=None, foreign_key="users.id")

class SpaceMember(SQLModel, table=True):
    """成员关系表"""

    __tablename__ = "space_members"
    __table_args__ = (UniqueConstraint("space_id", "user_id", name="uq_space_member"),)

    id: int | None = Field(default=None, primary_key=True)
    space_id: int = Field(foreign_key="couple_spaces.id", index=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    role: str = Field(default="owner")
    joined_at: datetime = Field(default_factory = utcnow)

class Conversation(SQLModel, table=True):
    """会话表"""

    __tablename__ = "conversations"

    id: int | None = Field(default=None, primary_key=True)
    space_id: int = Field(foreign_key="couple_spaces.id", index=True)
    title: str = Field(default="新的会话")
    created_by: int | None = Field(default=None, foreign_key="users.id")
    created_at: datetime = Field(default_factory = utcnow)
    updated_at: datetime = Field(default_factory = utcnow)

class Message(SQLModel, table=True):
    """消息表"""

    __tablename__ = "messages"

    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(foreign_key="conversations.id", index=True)
    role: str
    content: str = Field(sa_type=CONTENT)
    # 说话的人。只有 role="user" 的行才有值——AI 那条不挂在某个人名下，
    # 它是这个空间的共同产物。这一列加上之前写的旧行留空，前端把它当
    # 「不知道是谁」，不猜。
    user_id: int | None = Field(default=None, foreign_key="users.id", index=True)
    first_token_ms: int | None = Field(default=None)
    total_ms: int | None = Field(default=None)
    created_at: datetime = Field(default_factory = utcnow)

class Memory(SQLModel, table=True):
    """情侣共享的长期记忆表"""

    __tablename__ = "memories"

    id: int | None = Field(default=None, primary_key=True)
    space_id: int = Field(foreign_key="couple_spaces.id", index=True)
    content: str = Field(sa_type=CONTENT)
    category: str = Field(default="其他")
    created_by: int | None = Field(default=None, foreign_key="users.id")
    # 主体是相对「当时的说话人」的：self=关于我，partner=关于对方，both=关于我们俩。
    # 老数据没有这个概念，默认 unspecified，不猜成某一个人。
    # subject_user_id 是当时说「我」的那个人。换一个人看提示词时，self/partner 要对调。
    subject: str = Field(default="unspecified")
    subject_user_id: int | None = Field(default=None, foreign_key="users.id")
    created_at: datetime = Field(default_factory=utcnow)


class MemoryProposal(SQLModel, table=True):
    """还没经用户确认的记忆提议。

    模型只能写到这张表。真正的 memories 行要等用户点确认。
    这样「默认不记录」不是一句提示词，而是模型手里没有写入工具。
    """

    __tablename__ = "memory_proposals"

    id: int | None = Field(default=None, primary_key=True)
    space_id: int = Field(foreign_key="couple_spaces.id", index=True)
    conversation_id: int | None = Field(default=None, foreign_key="conversations.id")
    proposed_by: int = Field(foreign_key="users.id")
    content: str = Field(sa_type=CONTENT)
    category: str = Field(default="其他")
    subject: str = Field(default="both")
    # 口味变了、说得更具体了：确认后改这一条，而不是再插一条。
    supersedes_id: int | None = Field(default=None, foreign_key="memories.id")
    status: str = Field(default="pending")
    memory_id: int | None = Field(default=None, foreign_key="memories.id")
    created_at: datetime = Field(default_factory=utcnow)

class RefreshToken(SQLModel, table=True):
    """长期登录凭证（可撤销）。

    为什么它不是 JWT：JWT 一旦签出去就收不回来，只能等它过期。要「退出登录
    真的退出」「换手机旧设备掉线」，就必须有一张**服务端能改的表**。

    存哈希不存原文：这个串等同于密码，库被看到时不能直接拿去登录。
    轮换：每次刷新作废旧的那条、发一条新的——旧 token 被偷走也只用得了一次。
    """

    __tablename__ = "refresh_tokens"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    token_hash: str = Field(unique=True, index=True)
    expires_at: datetime
    created_at: datetime = Field(default_factory=utcnow)
    revoked_at: datetime | None = Field(default=None)