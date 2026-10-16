"""业务异常。

单独放一个模块，是为了让「服务层抛什么」和「接口层返回什么状态码」之间的
对应关系一眼可见：服务层不认识 HTTP，接口层靠捕获这些异常来翻译状态码。
"""

from __future__ import annotations


class ServiceError(Exception):
    """本层所有业务异常的基类。"""


class NotFound(ServiceError):
    """目标对象不存在。接口层翻译成 404。"""


class SpaceNotFound(NotFound):
    pass


class ConversationNotFound(NotFound):
    pass


class UserNotFound(NotFound):
    pass


class NotPermitted(ServiceError):
    """已登录，但无权访问该资源。接口层翻译成 403。"""


class NotSpaceMember(NotPermitted):
    """不是这个情侣空间的成员。

    这是整个项目最重要的一个异常：第一天「历史隔离」靠的是字典 key 不同，
    第二天换成真实接口之后，隔离必须由**每次请求都校验成员关系**来保证，
    否则别人只要猜一个 space_id 就能读到你们两个人的对话。
    """


class Conflict(ServiceError):
    """与已有数据冲突，比如用户名重复、邀请码无效。接口层翻译成 409。"""
