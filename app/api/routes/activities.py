"""双人活动。发邀请不算确认，改约时上一份约定保留至新版双方确认。"""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlmodel import Session, select

from app.api.deps import current_user_id
from app.db import get_session
from app.models import SharedActivity, SpaceMember, utcnow
from app.services.space_service import require_membership

router = APIRouter(prefix="/spaces/{space_id}/activities", tags=["双人活动"])


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    proposed_at: AwareDatetime
    place: str = Field(min_length=1, max_length=80)


class Invitation(Proposal):
    scene: Literal["dining", "cinema", "hike", "cafe", "anniversary", "walk"]
    inviter_style: Literal["cap", "flower"]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1, strict=True)
    action: Literal["confirm", "revise", "withdraw", "decline", "cancel"]
    proposal: Proposal | None = None


def _partner(session, uid, sid, *, write):
    require_membership(session, user_id=uid, space_id=sid, for_write=write)
    query = select(SpaceMember.user_id).where(
        SpaceMember.space_id == sid, SpaceMember.user_id != uid
    )
    others = session.exec(query.with_for_update() if write else query).all()
    if len(others) != 1:
        if not write:
            return None
        raise HTTPException(409, "需要两人加入同一空间才能使用邀请。")
    return others[0]


def _when(data):
    start = data.proposed_at.astimezone(UTC)
    if start <= utcnow() or start.second or start.microsecond or start.year > 9997:
        raise HTTPException(422, "请选择未来的日期和时间，精确到分钟。")
    return start


def _output(row):
    return row.model_dump()


@router.get("")
def activities(space_id: int, response: Response, session: Session = Depends(get_session),
               uid: int = Depends(current_user_id)):
    response.headers["Cache-Control"] = "no-store"
    partner = _partner(session, uid, space_id, write=False)
    if not partner:
        return []
    rows = session.exec(select(SharedActivity).where(
        SharedActivity.space_id == space_id,
        SharedActivity.inviter_id.in_([uid, partner]),
        SharedActivity.guest_id.in_([uid, partner]),
        SharedActivity.status != "closed",
    ).order_by(SharedActivity.updated_at.desc(), SharedActivity.id)).all()
    return [_output(row) for row in rows]


def _save(session, row, response):
    response.headers["Cache-Control"] = "no-store"
    row.updated_at = utcnow()
    session.add(row)
    session.flush()
    result = _output(row)
    session.commit()
    return result


@router.post("", status_code=201)
def invite(space_id: int, data: Invitation, response: Response,
           session: Session = Depends(get_session), uid: int = Depends(current_user_id)):
    partner = _partner(session, uid, space_id, write=True)
    row = SharedActivity(space_id=space_id, inviter_id=uid, guest_id=partner,
                         proposer_id=uid, scene=data.scene, inviter_style=data.inviter_style,
                         proposed_at=_when(data), place=data.place)
    return _save(session, row, response)


@router.post("/{activity_id}")
def respond(space_id: int, activity_id: str, data: Decision, response: Response,
            session: Session = Depends(get_session), uid: int = Depends(current_user_id)):
    partner = _partner(session, uid, space_id, write=True)
    row = session.exec(select(SharedActivity).where(
        SharedActivity.space_id == space_id, SharedActivity.id == activity_id
    ).with_for_update()).first()
    if not row or {row.inviter_id, row.guest_id} != {uid, partner}:
        raise HTTPException(404, "活动不存在。")
    if data.revision != row.revision or row.status == "closed":
        raise HTTPException(409, "活动已更新，请核对最新内容。")
    action = data.action
    if action == "revise":
        if not data.proposal:
            raise HTTPException(422, "请提供新的时间和地点。")
        start = _when(data.proposal)
        if (start, data.proposal.place) == (row.proposed_at, row.place):
            raise HTTPException(422, "请修改时间或地点。")
        row.proposed_at, row.place = start, data.proposal.place
        row.proposer_id, row.confirmed_by, row.status = uid, None, "pending"
    elif action == "cancel" and row.agreed_at:
        row.status = "closed"
    elif row.status != "pending":
        raise HTTPException(409, "这份约定已生效。")
    elif action == "confirm":
        if row.proposed_at <= utcnow():
            raise HTTPException(409, "约定时间已过，请改约。")
        if row.confirmed_by == uid:
            raise HTTPException(409, "你已经确认，请等待对方回应。")
        if row.confirmed_by is None:
            row.confirmed_by = uid
        else:
            row.agreed_at, row.agreed_place = row.proposed_at, row.place
            row.status, row.confirmed_by = "agreed", None
    elif (action == "withdraw" and row.proposer_id == uid) or (
        action == "decline" and row.proposer_id != uid
    ):
        row.confirmed_by = None
        if row.agreed_at:
            row.proposed_at, row.place = row.agreed_at, row.agreed_place
            row.status = "agreed"
        else:
            row.status = "closed"
    else:
        raise HTTPException(409, "请核对当前活动状态。")
    row.revision += 1
    return _save(session, row, response)
