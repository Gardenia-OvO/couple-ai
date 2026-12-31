"""私人日程。所有查询按账号过滤，例外只通过已授权的父日程读取。"""

from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, field_validator, model_validator
from sqlalchemy import delete, update
from sqlmodel import Session, select

from app.models import PersonalSchedule, ScheduleDraft, ScheduleException, utcnow


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def time_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError, OSError):
        raise HTTPException(422, "请填写有效的时区，例如 Asia/Shanghai。") from None


def local_time(value: datetime, zone: ZoneInfo, *, recurring=False):
    local = value.replace(tzinfo=zone)
    if local.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != value:
        if recurring:
            return None
        raise HTTPException(422, "夏令时切换时没有这个本地时间，请调整。")
    if not recurring and local.utcoffset() != local.replace(fold=1).utcoffset():
        raise HTTPException(422, "时钟回拨时这个时间出现两次，请选择明确的时间。")
    return local


class Slot(Input):
    zone: str = Field(min_length=1, max_length=100)
    start: NaiveDatetime
    end: NaiveDatetime

    @field_validator("start", "end", mode="before")
    @classmethod
    def require_minute(cls, value):
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("请提供本地日期和时间")
        return value

    @model_validator(mode="after")
    def validate_slot(self):
        for value in (self.start, self.end):
            if not 1900 <= value.year <= 9997 or value.second or value.microsecond:
                raise ValueError("请使用精确到分钟的日期时间")
        if not timedelta(0) < self.end - self.start <= timedelta(days=31):
            raise HTTPException(422, "结束须晚于开始，跨日请填写次日日期，单次最长 31 天。")
        zone = time_zone(self.zone)
        if local_time(self.start, zone).astimezone(UTC) >= local_time(self.end, zone).astimezone(UTC):
            raise HTTPException(422, "请核对时区与起止时间。")
        return self


class Event(Slot):
    title: str = Field(min_length=1, max_length=120)
    frequency: Literal["once", "daily", "weekly"] = "once"
    interval: int = Field(default=1, ge=1, le=52, strict=True)
    until: date | None = None

    @model_validator(mode="after")
    def validate_rule(self):
        if self.frequency == "once" and (self.until or self.interval != 1):
            raise HTTPException(422, "单次日程不能设置重复间隔或截止日。")
        if self.until and self.until < self.start.date():
            raise HTTPException(422, "截止日不能早于首次开始日期。")
        return self


class Target(Input):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(ge=1, strict=True)
    original: date | None = None


class Change(Input):
    # 无 target 为新增，无 event 为取消本次或删除整条。
    event: Event | None = None
    target: Target | None = None


def step_days(row):
    return row.interval * (7 if row.frequency == "weekly" else 1)


def on_rule(row, day):
    offset = (day - row.start.date()).days
    return offset >= 0 and (not row.until or day <= row.until) and (
        offset == 0 if row.frequency == "once" else offset % step_days(row) == 0
    )


def check_change(session, uid, change):
    target, event = change.target, change.event
    if not target:
        if not event:
            raise HTTPException(422, "请填写日程。")
        return None
    row = session.exec(select(PersonalSchedule).where(
        PersonalSchedule.id == target.id, PersonalSchedule.owner_id == uid,
    )).first()
    if not row:
        raise HTTPException(404, "找不到日程。")
    if row.revision != target.revision:
        raise HTTPException(409, "日程已变化，请刷新后重新预览。")
    if target.original:
        if row.frequency == "once" or not on_rule(row, target.original):
            raise HTTPException(422, "请选择周期内的一次。")
        if event and (event.frequency != "once" or event.zone != row.zone):
            raise HTTPException(422, "只改本次须沿用原时区，不能追加重复规则。")
    elif event and row.frequency != "once":
        raise HTTPException(422, "请选择只改本次，或删除整组后重新安排。")
    return row


def digest(draft_id, change):
    return sha256((draft_id + change.model_dump_json()).encode()).hexdigest()


def preview(session: Session, uid: int, change: Change):
    check_change(session, uid, change)
    now = utcnow()
    session.exec(delete(ScheduleDraft).where(ScheduleDraft.expires <= now))
    ticket = ScheduleDraft(owner_id=uid, expires=now + timedelta(minutes=30))
    ticket.digest = digest(ticket.id, change)
    session.add(ticket)
    session.commit()
    return {"draft_id": ticket.id, "change": change}


def confirm(session: Session, uid: int, draft_id: str, change: Change):
    # 先占用确认凭据，再校验和写入。并发重复提交只允许一个事务成功。
    used = session.exec(delete(ScheduleDraft).where(
        ScheduleDraft.id == draft_id, ScheduleDraft.owner_id == uid,
        ScheduleDraft.digest == digest(draft_id, change),
        ScheduleDraft.expires > utcnow(),
    ))
    if used.rowcount != 1:
        raise HTTPException(409, "草稿已失效或内容有变，请刷新后重新预览。")
    row = check_change(session, uid, change)
    target, event = change.target, change.event
    if not row:
        row = PersonalSchedule(owner_id=uid, **event.model_dump())
        session.add(row)
    else:
        claimed = session.exec(update(PersonalSchedule).where(
            PersonalSchedule.id == target.id, PersonalSchedule.owner_id == uid,
            PersonalSchedule.revision == target.revision,
        ).values(revision=target.revision + 1))
        if claimed.rowcount != 1:
            raise HTTPException(409, "日程已变化，请刷新后重新预览。")
        if target.original:
            exception = ScheduleException(schedule_id=row.id, original=target.original,
                                          cancelled=event is None)
            if event:
                exception.title, exception.start, exception.end = event.title, event.start, event.end
            session.merge(exception)
        elif event:
            for name, value in event.model_dump().items():
                setattr(row, name, value)
        else:
            session.exec(delete(ScheduleException).where(ScheduleException.schedule_id == row.id))
            session.delete(row)
    result = {"id": row.id, "saved": True}
    if event:
        result["start"] = local_time(event.start, time_zone(event.zone))
    session.commit()
    return result


def occurrences(session: Session, uid: int, start: datetime, end: datetime):
    """查询半开区间。按本地日历步进，再按 UTC 取交集。移入窗口的例外独立处理。"""
    lower, upper = start.astimezone(UTC), end.astimezone(UTC)
    query = (select(PersonalSchedule, ScheduleException)
             .outerjoin(ScheduleException, ScheduleException.schedule_id == PersonalSchedule.id)
             .where(PersonalSchedule.owner_id == uid))
    groups = {}
    for row, exception in session.exec(query):
        _, exceptions = groups.setdefault(row.id, (row, {}))
        if exception:
            exceptions[exception.original] = exception

    results = []
    for row, exceptions in groups.values():
        zone = time_zone(row.zone)
        duration = row.end - row.start
        # 包含查询起点之前开始、跨日进入窗口的场次，不从系列首日逐日扫描。
        earliest = (lower.astimezone(zone).replace(tzinfo=None) - duration).date()
        latest = upper.astimezone(zone).date()
        first = row.start.date()
        step = step_days(row)
        offset = max(0, (earliest - first).days)
        offsets = range((offset + step - 1) // step * step, (latest - first).days + 1, step)
        days = {first + timedelta(days=n) for n in offsets} if row.frequency != "once" else {first}
        for original in days | exceptions.keys():
            if not on_rule(row, original):
                continue
            changed = exceptions.get(original)
            if changed and changed.cancelled:
                continue
            begin = changed.start if changed else datetime.combine(original, row.start.time())
            finish = changed.end if changed else begin + duration
            a = local_time(begin, zone, recurring=True)
            b = local_time(finish, zone, recurring=True)
            # 后续遇跳时缺口跳过本次，回拨取第一次，下一次仍按原当地时间。
            if a is None or b is None:
                continue
            instant, stop = a.astimezone(UTC), b.astimezone(UTC)
            if instant < upper and stop > lower and stop > instant:
                results.append(dict(
                    id=row.id, revision=row.revision, original=original,
                    title=changed.title if changed else row.title, zone=row.zone,
                    start=a, end=b, frequency=row.frequency, interval=row.interval,
                    until=row.until, modified=bool(changed),
                ))
    return sorted(results, key=lambda item: (item["start"].astimezone(UTC), item["id"], item["original"]))
