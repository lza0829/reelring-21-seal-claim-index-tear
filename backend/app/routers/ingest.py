from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.ring import push_frame
from app.services import seal_facade_ledger
from app.services import seal_truth

router = APIRouter(tags=["采集"])


class PushIn(BaseModel):
    camera_id: int
    # 这一拍同时掉电时，听哪一侧：「帧」或「索引」。留空表示不叠掉电。
    cut_source: str | None = None


@router.post("/采集/送帧")
def push(body: PushIn):
    try:
        with db() as conn:
            out = push_frame(conn, body.camera_id, cut_source=body.cut_source)
            if not seal_truth.surface_enabled(conn, "采集写口"):
                return out
            return seal_facade_ledger.mirror_receipt(conn, out)
    except HTTPException as e:
        if e.status_code == 409 and "卡满" in str(e.detail):
            with db() as conn:
                conn.execute("UPDATE cameras SET rec_state='停录' WHERE id=?", (body.camera_id,))
        raise
