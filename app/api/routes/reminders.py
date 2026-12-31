"""活动提醒由创建者的手机投递。服务端只记录确认和设备回执，不重复推送。"""

from datetime import timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.api.deps import current_user_id
from app.db import get_session
from app.models import Reminder, utcnow
from app.services.space_service import require_membership

router = APIRouter(prefix="/spaces/{space_id}/reminders", tags=["活动提醒"])


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: UUID
    confirmed: StrictBool
    body: str = Field(min_length=1, max_length=150)
    trigger_at: AwareDatetime


class Receipt(BaseModel):
    status: Literal["scheduled", "failed", "cancelled", "received"]


def _mine(member_id, request_id):
    return select(Reminder).where(
        Reminder.member_id == member_id, Reminder.request_id == str(request_id)
    )


@router.post("")
def confirm(space_id: int, data: Confirmation, session: Session = Depends(get_session),
            user_id: int = Depends(current_user_id)):
    member = require_membership(session, user_id=user_id, space_id=space_id, for_write=True)
    if not data.confirmed:
        raise HTTPException(400, "请先确认提醒时间和内容。")
    query = _mine(member.id, data.request_id)
    at = data.trigger_at.isoformat()
    row = session.exec(query).first()
    if row is None:
        if data.trigger_at <= utcnow() or abs(data.trigger_at.utcoffset()) > timedelta(hours=14):
            raise HTTPException(400, "请检查提醒时间和时区。")
        row = Reminder(member_id=member.id, request_id=str(data.request_id),
                       body=data.body, trigger_at=at)
        session.add(row)
        try:
            session.commit()
        except IntegrityError:
            # 并发重试由唯一约束裁决，只能复用本人的同一条记录。
            session.rollback()
            row = session.exec(query).first()
            if row is None:
                raise
    if (row.body, row.trigger_at) != (data.body, at):
        raise HTTPException(409, "本次确认内容已变化，请重新确认。")
    return {"request_id": row.request_id, "status": row.status}


@router.patch("/{request_id}")
def report(space_id: int, request_id: UUID, data: Receipt, session: Session = Depends(get_session),
           user_id: int = Depends(current_user_id)):
    member = require_membership(session, user_id=user_id, space_id=space_id, for_write=True)
    row = session.exec(_mine(member.id, request_id)).first()
    if row is None:
        raise HTTPException(404, "找不到该提醒。")
    # 迟到的回执不能重新激活已取消的提醒。收到通知和排程成功分开记录。
    allowed = {
        "scheduled": ("confirmed", "failed"),
        "failed": ("confirmed",),
        "received": ("confirmed", "scheduled", "failed"),
        "cancelled": ("confirmed", "scheduled", "failed"),
    }
    session.exec(update(Reminder).where(
        Reminder.id == row.id, Reminder.status.in_(allowed[data.status])
    ).values(status=data.status))
    session.commit()
    return {"status": row.status}
