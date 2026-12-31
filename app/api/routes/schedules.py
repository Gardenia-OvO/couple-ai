"""私人日程没有空间或代查参数。约饭检查不创建记录，不写回双方聊天。"""

from datetime import datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, StrictBool
from sqlmodel import Session

from app.api.deps import current_user_id
from app.db import get_session
from app.services import schedule_service as calendar
from app.services.schedule_assistant import parse_instruction
from app.services.schedule_service import Change, Input, Slot, local_time, time_zone


def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/schedules", tags=["私人日程"], dependencies=[Depends(private_response)])


class Query(Input):
    zone: str = Field(min_length=1, max_length=100)
    day: str = Field(pattern=r"^\d{4}-\d\d-\d\d$")
    days: int = Field(default=7, ge=1, le=93, strict=True)


class Instruction(Input):
    text: str = Field(min_length=1, max_length=500)
    zone: str = Field(min_length=1, max_length=100)
    dining: StrictBool = False


class Confirmation(Input):
    draft_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    change: Change
    confirmed: StrictBool


@router.post("/occurrences")
def occurrences(data: Query, session: Session = Depends(get_session), uid: int = Depends(current_user_id)):
    zone = time_zone(data.zone)
    try:
        day = datetime.strptime(data.day, "%Y-%m-%d").date()
        if not 1900 <= day.year <= 9997:
            raise ValueError
    except ValueError:
        raise HTTPException(422, "请核对查询日期。") from None
    return calendar.occurrences(session, uid, datetime.combine(day, time.min, zone),
                                datetime.combine(day + timedelta(days=data.days), time.min, zone))


@router.post("/drafts")
def draft(change: Change, session: Session = Depends(get_session), uid: int = Depends(current_user_id)):
    return calendar.preview(session, uid, change)


@router.post("/confirm")
def confirm(data: Confirmation, session: Session = Depends(get_session), uid: int = Depends(current_user_id)):
    if not data.confirmed:
        raise HTTPException(400, "请先确认日程草稿。")
    return calendar.confirm(session, uid, data.draft_id, data.change)


@router.post("/dining-check")
def dining_check(data: Slot, session: Session = Depends(get_session), uid: int = Depends(current_user_id)):
    zone = time_zone(data.zone)
    matches = calendar.occurrences(session, uid, local_time(data.start, zone), local_time(data.end, zone))
    return {"conflicts": [{k: row[k] for k in ("title", "zone", "start", "end")} for row in matches]}


@router.post("/assistant")
def assistant(data: Instruction, session: Session = Depends(get_session), uid: int = Depends(current_user_id)):
    parsed = parse_instruction(data.text, data.zone, dining=data.dining)
    if isinstance(parsed, str):
        return {"question": parsed}
    if data.dining:
        return {"slot": parsed, **dining_check(parsed, session, uid)}
    return calendar.preview(session, uid, Change(event=parsed))
