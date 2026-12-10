"""双方资料、倒计时、记忆主体：拼进 system prompt 的纯文本。

不读库、不调模型。聊天服务把已经查好的昵称和日期传进来，这里只负责
「空字段不占一行、日期按北京时间算对、2 月 29 日不编成 2 月 28 日」。

手机号、头像、所在城市都不在入参里：它们不该出现在模型能看见的文本中。
"""

from datetime import date

from app.ai.tools import format_date, next_annual


PROFILE_SECTION_TITLE = "## 双方资料"

# 人设里「默认不记录」那一段不在这里改。这里只告诉模型：天数已经算好，
# 没写的字段就是没填，约会建议不要编店名。
PROFILE_RULES = """\
使用规则：
1. 当前说话人说「我」就是上面的「当前说话人」；「对方」是另一位。
   历史里用户每句话开头的【名字】是说话人，助手的话没有这个标记。
2. 「还有 N 天」和「到今天相差 N 天」按北京时间已经算好。2 月 29 日只落在闰年，
   非闰年不把 2 月 28 日或 3 月 1 日当成那一天。问还有多久时直接用这些数字，不要重算。
3. 没写出来的生日、爱好、纪念日就是没填。不要编造，也不要提及手机号。
4. 「到今天相差 N 天」是结束日期减开始日期，同一天为 0。
   问「在一起第 100 天是哪天」时，起始当天算第 1 天，用日期工具从纪念日往后加 99 天，不要心算。
5. 用户问约会、怎么过生日或纪念日时：用这里的倒计时和双方爱好；如果下面有带主体的记忆，
   一并考虑谁不吃什么、谁喜欢什么。不要编造店名和距离。能用周边搜索就用；
   没有位置、没有地图密钥或地图失败时，只给不依赖具体店铺的建议，并说明查不了附近。
"""

SUBJECT_SELF = "self"
SUBJECT_PARTNER = "partner"
SUBJECT_BOTH = "both"
SUBJECT_UNSPECIFIED = "unspecified"
SUBJECTS = (SUBJECT_SELF, SUBJECT_PARTNER, SUBJECT_BOTH, SUBJECT_UNSPECIFIED)

# 模型有时会传中文。写入和提议都先归一，认不出就当无效，不猜一个主体。
SUBJECT_ALIASES = {
    "self": SUBJECT_SELF,
    "me": SUBJECT_SELF,
    "我": SUBJECT_SELF,
    "自己": SUBJECT_SELF,
    "partner": SUBJECT_PARTNER,
    "对方": SUBJECT_PARTNER,
    "她": SUBJECT_PARTNER,
    "他": SUBJECT_PARTNER,
    "both": SUBJECT_BOTH,
    "我们": SUBJECT_BOTH,
    "我们俩": SUBJECT_BOTH,
    "两个人": SUBJECT_BOTH,
    "unspecified": SUBJECT_UNSPECIFIED,
    "未指定": SUBJECT_UNSPECIFIED,
}


def canonicalize_subject(value) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    return SUBJECT_ALIASES.get(raw) or SUBJECT_ALIASES.get(raw.lower())


def spoken_line(name: str, content: str) -> str:
    """用户消息前的说话人标记。只出现在发给模型的文本里，不写回数据库。"""
    label = (name or "").strip() or "未知"
    return f"【{label}】{content}"


def public_name(display_name: str, username: str) -> str:
    return (display_name or "").strip() or (username or "").strip() or "未知"


def disambiguate(people: list[tuple[int, str, str]]) -> dict[int, str]:
    """同一空间里两个昵称一样时，括号里补上用户名，否则【名字】分不清谁说的。

    `people` 是 (user_id, display_name, username)。
    """
    labels = {user_id: public_name(display, username) for user_id, display, username in people}
    buckets: dict[str, list[int]] = {}
    for user_id, label in labels.items():
        buckets.setdefault(label, []).append(user_id)
    by_id = {user_id: username for user_id, _, username in people}
    for label, ids in buckets.items():
        if len(ids) < 2:
            continue
        for user_id in ids:
            username = (by_id.get(user_id) or "").strip()
            if username:
                labels[user_id] = f"{label}（{username}）"
    return labels


def _optional_date(text: str) -> date | None:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def countdown_phrase(stored: str, today: date) -> str | None:
    """下一次月-日距离今天几天。空串返回 None；填了但不是日期，返回一句不编造的说明。"""
    raw = (stored or "").strip()
    if not raw:
        return None
    parsed = _optional_date(raw)
    if parsed is None:
        return "填写的不是有效日期，不要据此推算，也不要编造"
    nxt = next_annual(parsed.month, parsed.day, today)
    days = (nxt - today).days
    if days == 0:
        return f"{parsed.isoformat()}，今天就是"
    return f"{parsed.isoformat()}，下一次是 {format_date(nxt)}，还有 {days} 天"


def person_line(name: str, role: str, birthday: str, hobbies: str, today: date) -> str:
    bits: list[str] = []
    birthday_text = countdown_phrase(birthday, today)
    if birthday_text:
        bits.append(f"生日 {birthday_text}")
    hobby = (hobbies or "").strip()
    if hobby:
        bits.append(f"爱好：{hobby}")
    head = f"- {name}（{role}）"
    if not bits:
        return head
    return head + "：" + "；".join(bits)


def anniversary_line(stored: str, today: date) -> str | None:
    raw = (stored or "").strip()
    if not raw:
        return None
    parsed = _optional_date(raw)
    if parsed is None:
        return "- 空间纪念日：填写的不是有效日期，不要据此推算，也不要编造。"
    if parsed > today:
        days = (parsed - today).days
        return f"- 空间纪念日：{format_date(parsed)}。这一天还没到，还有 {days} 天。"
    elapsed = (today - parsed).days
    nxt = next_annual(parsed.month, parsed.day, today)
    days = (nxt - today).days
    base = f"- 空间纪念日：{parsed.isoformat()}。到今天相差 {elapsed} 天（同一天为 0）。"
    if days == 0:
        return base + "今天就是纪念日。"
    return base + f"下一次是 {format_date(nxt)}，还有 {days} 天。"


def render_couple_section(
    *,
    speaker_name: str,
    partner_name: str | None,
    speaker_birthday: str = "",
    speaker_hobbies: str = "",
    partner_birthday: str = "",
    partner_hobbies: str = "",
    anniversary: str = "",
    today: date,
) -> str:
    lines = [
        PROFILE_SECTION_TITLE,
        f"今天是 {format_date(today)}，按北京时间。",
    ]
    if partner_name:
        lines.append(f"当前在跟「{speaker_name}」说话。对方是「{partner_name}」。")
    else:
        lines.append(f"当前在跟「{speaker_name}」说话。对方还没有加入这个空间。")
    lines.append(
        person_line(speaker_name, "当前说话人", speaker_birthday, speaker_hobbies, today)
    )
    if partner_name:
        lines.append(person_line(partner_name, "对方", partner_birthday, partner_hobbies, today))
    anniversary_text = anniversary_line(anniversary, today)
    if anniversary_text:
        lines.append(anniversary_text)
    lines.append("")
    lines.append(PROFILE_RULES.rstrip("\n"))
    return "\n".join(lines)


def about_text(
    subject: str,
    anchor_id: int | None,
    *,
    viewer_id: int | None,
    viewer_name: str,
    partner_id: int | None,
    partner_name: str,
) -> str:
    """把记下时的「我 / 对方 / 我们俩」翻译成当前说话人能看懂的那一句。

    `anchor_id` 是当时说「我」的那个人。换一个人来看，self 和 partner 要对调。
    """
    if subject == SUBJECT_BOTH:
        return "关于你们俩"
    if subject not in (SUBJECT_SELF, SUBJECT_PARTNER) or anchor_id is None:
        return "未指定是关于谁"
    if viewer_id is None:
        return "关于记下时的某一方（这一轮没有说话人，无法换算）"

    if subject == SUBJECT_SELF:
        about_id = anchor_id
    elif anchor_id == viewer_id:
        about_id = partner_id
    elif partner_id is not None and anchor_id == partner_id:
        about_id = viewer_id
    else:
        return "关于当时的另一方（现在对不上人）"

    if about_id == viewer_id:
        return f"关于你（{viewer_name}）"
    if partner_id is not None and about_id == partner_id:
        return f"关于对方（{partner_name}）"
    return "关于当时的另一方（现在对不上人）"


def render_memory_line(
    *,
    memory_id: int,
    category: str,
    content: str,
    subject: str,
    anchor_id: int | None,
    viewer_id: int | None,
    viewer_name: str,
    partner_id: int | None,
    partner_name: str,
) -> str:
    about = about_text(
        subject,
        anchor_id,
        viewer_id=viewer_id,
        viewer_name=viewer_name,
        partner_id=partner_id,
        partner_name=partner_name,
    )
    return f"- [#{memory_id} {category} · {about}] {content}"
