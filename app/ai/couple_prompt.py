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
内部规则（回答时不要复述，也不要出现「内部规则」「按北京时间已经算好」「我没有重算」）：
1. 这是当前用户和你的私人对话，另一半看不到，也不会在这里插话。
   历史里的用户消息都是这个人说的，不要加说话人标记。
   另一半的生日、爱好、纪念日和共同记忆是背景，来自空间资料和已经确认的记忆，
   不是另一半在这个对话里说的话。
2. 对正在聊天的人说「你」，不要叫这个人的名字。
   另一半：这一节写了「她」或「他」就用那个字；写了「用名字」就用名字。
   不要凭名字猜性别。
3. 「还有 N 天」和「到今天相差 N 天」按北京时间已经算好。2 月 29 日只落在闰年，
   非闰年不把 2 月 28 日或 3 月 1 日当成那一天。问还有多久时直接用这些数字，不要重算，
   也不要把没问到的日期一起报出来。
4. 没写出来的生日、爱好、纪念日就是没填。不要编造，也不要提及手机号。
5. 「到今天相差 N 天」是结束日期减开始日期，同一天为 0。
   问「在一起第 100 天是哪天」时，起始当天算第 1 天，用日期工具从纪念日往后加 99 天，不要心算。
6. 用户问约会、怎么过生日或纪念日时：用倒计时、双方爱好和带主体的记忆。
   不要编造店名和距离。能用周边搜索就用；没有位置或地图不可用时，用口语说查不了附近，
   再给一个不依赖店铺的小建议。

口吻示例（数字和「她 / 他」换成上面写明的，不要照抄示例原文）：
问纪念日还有多久：「你们的纪念日是 2 月 14 日，还有 66 天。要不要早点想一件小事？」
问周末去哪、另一半资料里是女性、又没有附近的店：「你喜欢摄影，她喜欢画画。附近的店我这会儿查不了，天气好的话找个能走走的地方就挺好。」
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


def partner_role(name: str, gender: str) -> str:
    """另一半在提示词里的称呼说明。性别没填就用名字，不猜。"""
    if gender == "female":
        return f"另一半，用「她」称呼，不要叫「{name}」"
    if gender == "male":
        return f"另一半，用「他」称呼，不要叫「{name}」"
    return f"另一半，性别未填，用名字「{name}」称呼，不要猜她或他"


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
    partner_gender: str = "",
    anniversary: str = "",
    today: date,
) -> str:
    lines = [
        PROFILE_SECTION_TITLE,
        f"今天是 {format_date(today)}，按北京时间。",
    ]
    lines.append(f"你正在和「{speaker_name}」单独说话。另一半看不到这个对话。")
    lines.append("下面的资料来自空间里填的内容和当前用户有权查看的记忆，不是另一半在这个对话里说的。")
    if not partner_name:
        lines.append("另一半还没有加入这个空间。")
    lines.append(
        person_line(
            speaker_name,
            "正在聊天的人，用「你」称呼，不要叫名字",
            speaker_birthday,
            speaker_hobbies,
            today,
        )
    )
    if partner_name:
        lines.append(
            person_line(
                partner_name,
                partner_role(partner_name, partner_gender),
                partner_birthday,
                partner_hobbies,
                today,
            )
        )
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
