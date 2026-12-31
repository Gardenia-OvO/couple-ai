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

class InvalidUsername(Exception):
    """用户名不符合格式规则（空、太短、太长、含不允许的字符）。"""

class InvalidPhone(Exception):
    """手机号格式不对（只接受 11 位中国大陆号码）。"""

class PhoneAlreadyBound(Exception):
    """这个手机号已经绑在另一个账号上。"""

class InvalidProfile(Exception):
    """资料字段不合规：昵称太长、生日格式不对、头像类型不允许等。"""

class UserNotFound(Exception):
    """token 还没过期，但对应的用户已经不存在了。"""

class InvalidCurrentPassword(Exception):
    """改密码时旧密码不对。和「登录失败」分开，界面才能给出可操作的原因。"""

class InvalidRefreshToken(Exception):
    """refresh token 无效：不存在、已撤销、已过期，或对应的用户没了。"""

class ConversationNotFound(Exception):
    """会话不存在。"""

class InvalidInviteCode(Exception):
    """邀请码无效（没有空间用这个码）。"""

class SpaceFull(Exception):
    """空间已经有两个人了。情侣空间是二人空间，不接第三个人。"""

class AlreadyInFullSpace(Exception):
    """沿用原错误码。只要已有情侣空间，就要先退出才能新建或加入其他空间。"""


class MemoryConflict(Exception):
    """客户端看到的记忆版本已经过期或缺失。"""


class MemoryNotFound(Exception):
    """记忆不存在。"""


class ProposalNotFound(Exception):
    """记忆提议不存在。"""


class NotMemoryOwner(Exception):
    """是空间成员，但这条记忆不是你记的。"""
