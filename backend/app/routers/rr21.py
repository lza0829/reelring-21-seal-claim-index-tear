"""RR-21 对拍入口。

对拍位 RR-21 要能在 环面槽色 / 片段册 / 索引行 / 卡面空洞 上翻出封口与索引撕裂点。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import db
from app.services import seal_facade
from app.services import seal_truth

router = APIRouter(tags=["对拍"])


class GapCloseIn(BaseModel):
    outcome: str = "人工结票"


class SurfaceSwitchIn(BaseModel):
    name: str
    enabled: bool


class SidereadIn(BaseModel):
    enabled: bool


@router.get("/对拍")
def audit(camera_id: int = 1):
    """RR-21 审计：事件序、撕裂点、缺口票、卡面真值一次给齐。"""
    with db() as conn:
        return seal_truth.audit(conn, camera_id)


@router.get("/对拍/事件")
def audit_events(camera_id: int = 1):
    """送满事件序；每条都能点回同一笔片段与索引行。"""
    with db() as conn:
        return {
            "tag": "rr21",
            "camera_id": camera_id,
            "events": seal_truth._event_rows(conn, camera_id),
        }


@router.get("/对拍/撕裂")
def audit_tears(camera_id: int = 1):
    """封口与索引撕裂点：环面槽色、片段册、索引行、卡面空洞四位并排。"""
    with db() as conn:
        return {
            "tag": "rr21",
            "camera_id": camera_id,
            "tears": seal_truth.detect_tears(conn, camera_id),
        }


@router.post("/对拍/索引回挂")
def rehang(camera_id: int = 1):
    """偷改索引之后回挂：灭封口色、水位退回送满前、挂缺口。"""
    with db() as conn:
        return seal_truth.rehang_audit(conn, camera_id)


@router.post("/对拍/缺口/{gap_id}/结")
def close_gap(gap_id: int, body: GapCloseIn):
    with db() as conn:
        return seal_truth.close_gap(conn, gap_id, body.outcome)


@router.get("/对拍/开关")
def get_switches():
    with db() as conn:
        return {
            "tag": "rr21",
            "surfaces": seal_truth.surface_states(conn),
            "cut_sideread": seal_truth.cut_sideread_on(conn),
        }


@router.post("/对拍/开关")
def set_switch(body: SurfaceSwitchIn):
    if body.name not in seal_truth.SURFACES:
        raise HTTPException(400, f"可开关项只有：{list(seal_truth.SURFACES)}")
    with db() as conn:
        seal_facade.put_setting(conn, seal_truth.SURFACES[body.name], "1" if body.enabled else "0")
        return {"tag": "rr21", "surfaces": seal_truth.surface_states(conn)}


@router.post("/对拍/掉电旁读")
def set_sideread(body: SidereadIn):
    with db() as conn:
        seal_facade.put_setting(conn, seal_truth.SIDEREAD_SETTING, "1" if body.enabled else "0")
        return {"tag": "rr21", "cut_sideread": seal_truth.cut_sideread_on(conn)}
