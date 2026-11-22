"""
    业务异常。
    接口层负责把这些异常翻译成状态码（404 / 403）。
"""


class SpaceNotFound(Exception):
    """情侣空间不存在。"""


class NotSpaceMember(Exception):
    """用户不是这个空间的成员。"""

class UsernameAlreadyExist(Exception):
    """用户名已存在。"""

class InvalidPassword(Exception):
    """密码不符合强度规则。"""

class InvalidCredentials(Exception):
    """用户名或密码错误。"""

class ConversationNotFound(Exception):
    """会话不存在。"""

class InvalidInviteCode(Exception):
    """邀请码无效（没有空间用这个码）。"""


class MemoryNotFound(Exception):
    """记忆不存在。"""


class NotMemoryOwner(Exception):
    """是空间成员，但这条记忆不是你记的。"""
