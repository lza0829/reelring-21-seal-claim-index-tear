from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import row_dict
from app.services.ring import ring_face
from app.services import seal_facade
from app.services import seal_facade_ledger
from app.services import seal_facade_panel
from app.services import seal_truth

router = APIRouter(tags=["环面"])


def _panel_face_impl(camera_id: int = 1):
    with db() as conn:
        return ring_face(conn, camera_id)


def _panel_segs_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT s.*, c.name AS camera_name
               FROM segments s JOIN cameras c ON c.id=s.camera_id
               ORDER BY s.id DESC"""
        ).fetchall()
        return [row_dict(r) for r in rows]


def _panel_idx_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT i.*, s.seq, s.slot_no, s.state AS seg_state, s.frames, c.name AS camera_name
               FROM index_lines i
               JOIN segments s ON s.id=i.segment_id
               JOIN cameras c ON c.id=s.camera_id
               ORDER BY i.id DESC"""
        ).fetchall()
        return [row_dict(r) for r in rows]


def _segment_overlay(conn, rows: list[dict]) -> list[dict]:
    """片段册：贴文件状态旁读的真值（写入口的段仍是写入中/未提交）。"""
    if not seal_truth.surface_enabled(conn, "片段状态旁读"):
        return rows
    out = []
    for r in rows:
        sid = r.get("id")
        t = seal_truth.segment_truth(conn, sid) if sid is not None else None
        if t is None:
            out.append(r)
            continue
        rr = dict(r)
        rr.update({
            "state": t["state"],
            "index_state": t["index_state"],
            "frames": t["frames"],
            "sealed": t["sealed"],
            "torn": t["torn"],
            "封口色": t["sealed"],
        })
        out.append(rr)
    return out


def _index_overlay(conn, rows: list[dict]) -> list[dict]:
    if not seal_truth.surface_enabled(conn, "索引提交旁读"):
        return rows
    out = []
    for r in rows:
        sid = r.get("segment_id")
        t = seal_truth.segment_truth(conn, sid) if sid is not None else None
        if t is None:
            out.append(r)
            continue
        rr = dict(r)
        rr.update({
            "state": t["index_line_state"],
            "index_line_state": t["index_line_state"],
            "seg_state": t["state"],
            "sealed": t["sealed"],
            "torn": t["torn"],
        })
        out.append(rr)
    return out


@router.get("/环面")
def face(camera_id: int = 1):
    out = _panel_face_impl(camera_id)
    with db() as _sc:
        if seal_truth.surface_enabled(_sc, "环面投影"):
            out = seal_facade.overlay_overview(out, _sc)
            out = seal_facade_panel.panel_align_overlay(out, _sc)
        return out


@router.get("/片段")
def segments():
    out = _panel_segs_impl()
    with db() as _sc:
        return _segment_overlay(_sc, out)


@router.get("/索引")
def index_lines():
    out = _panel_idx_impl()
    with db() as _sc:
        return _index_overlay(_sc, out)
