from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_dict
from app.services import seal_truth

router = APIRouter(tags=["卡面"])


def _panel_cards_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT m.*, c.name AS camera_name, c.rec_state
               FROM media_cards m JOIN cameras c ON c.id=m.camera_id
               ORDER BY m.id"""
        ).fetchall()
        project = seal_truth.surface_enabled(conn, "卡面计数")
        out = []
        for r in rows:
            base = row_dict(r)
            if project:
                card = seal_truth.card_truth(conn, int(base["camera_id"]))
                base.update({
                    "sealed": card["已封口"],
                    "writing": card["在写"],
                    # 空洞数用真值，随这次送满/回挂一起动。
                    "holes": card["空洞"],
                    "撕裂": card["撕裂"],
                    "送满缺口": card["送满缺口"],
                    "已封齐": card["已封齐"],
                })
            else:
                # 关掉卡面计数旁路：退回按文件状态直接数，不含真值投影。
                base.update(_raw_card_counts(conn, int(base["camera_id"])))
            out.append(base)
        return out


def _raw_card_counts(conn, camera_id: int) -> dict:
    row = conn.execute(
        """SELECT
             SUM(CASE WHEN state='已封口' THEN 1 ELSE 0 END) AS sealed,
             SUM(CASE WHEN state='写入中' THEN 1 ELSE 0 END) AS writing,
             SUM(CASE WHEN state='空洞' THEN 1 ELSE 0 END) AS holes
           FROM segments WHERE camera_id=?""",
        (camera_id,),
    ).fetchone()
    return {
        "sealed": int(row["sealed"] or 0),
        "writing": int(row["writing"] or 0),
        "holes": int(row["holes"] or 0),
        "撕裂": None,
        "送满缺口": None,
        "已封齐": None,
    }


class RuleIn(BaseModel):
    frames_per_seg: int
    full_policy: str


def _panel_rules_get_impl():
    with db() as conn:
        return row_dict(conn.execute("SELECT * FROM ring_rules WHERE id=1").fetchone())


def _panel_rules_save_impl(body: RuleIn):
    if body.frames_per_seg < 2 or body.frames_per_seg > 30:
        raise HTTPException(400, "每段帧数要在 2 到 30")
    if body.full_policy not in ("覆盖最旧", "停录"):
        raise HTTPException(400, "卡满策略只能是覆盖最旧或停录")
    with db() as conn:
        conn.execute(
            "UPDATE ring_rules SET frames_per_seg=?, full_policy=? WHERE id=1",
            (body.frames_per_seg, body.full_policy),
        )
        return row_dict(conn.execute("SELECT * FROM ring_rules WHERE id=1").fetchone())


@router.get("/卡面")
def cards():
    return _panel_cards_impl()


@router.post("/环规")
def save_rules(body: RuleIn):
    return _panel_rules_save_impl(body)


@router.get("/环规")
def get_rules():
    return _panel_rules_get_impl()
