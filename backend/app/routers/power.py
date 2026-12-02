from __future__ import annotations
from fastapi import APIRouter
from pydantic import BaseModel
from app.db import db
from app.services.common import row_dict
from app.services.ring import power_cut
from app.services import seal_facade

router = APIRouter(tags=["掉电"])


class CutIn(BaseModel):
    camera_id: int
    # 「帧」或「索引」：这一拍只听一个来源。留空时，叠在最后一帧上的掉电默认听帧。
    source: str | None = None
    # true 表示掉电与最后一帧送出的同一拍打在这台上。
    last_frame_same_tick: bool = False


def _panel_cuts_list_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT p.*, c.name AS camera_name
               FROM power_cuts p JOIN cameras c ON c.id=p.camera_id
               ORDER BY p.id DESC"""
        ).fetchall()
        return [row_dict(r) for r in rows]


def _panel_cut_impl(body: CutIn):
    with db() as conn:
        return power_cut(
            conn,
            body.camera_id,
            source=body.source,
            last_frame_same_tick=body.last_frame_same_tick,
        )

@router.post("/掉电")
def cut(body: CutIn):
    out = _panel_cut_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return seal_facade.after_action(_sc, out)

@router.get("/掉电")
def list_cuts():
    out = _panel_cuts_list_impl()
    with db() as _sc:
        if isinstance(out, list):
            return [seal_facade.overlay_overview(x, _sc) if isinstance(x, dict) else x for x in out]
        return seal_facade.overlay_overview(out, _sc)

