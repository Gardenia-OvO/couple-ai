"""数据库模型。"""

from datetime import datetime, timezone
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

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
    avatar: str = Field(default="")
    birthday: str = Field(default="")          # YYYY-MM-DD，空串表示没填
    hobbies: str = Field(default="")           # 自由文本，空串表示没填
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
    description: str = Field(default="")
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
    content: str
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
    content: str
    category: str = Field(default="其他")
    created_by: int | None = Field(default=None, foreign_key="users.id")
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