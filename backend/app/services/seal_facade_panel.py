"""RR-21 面板投影：只贴真值，不缓存封口色，不抬封口计数。"""
from __future__ import annotations

from app.services import seal_truth


def panel_snapshot(conn, camera_id: int | None = None) -> dict:
    if camera_id is None:
        return {"tag": "rr21", "mod": "seal_facade_panel", "ok": False, "note": "需要 camera_id"}
    card = seal_truth.card_truth(conn, camera_id)
    return {
        "tag": "rr21",
        "mod": "seal_facade_panel",
        "ok": card["已封齐"],
        "result": "已封齐" if card["已封齐"] else "未封齐",
        "ready": card["已封齐"],
        "counts": {"封口": card["已封口"]},
        "align": {"送满缺口": card["送满缺口"], "撕裂": card["撕裂"]},
        "slots": card["slots"],
    }


def panel_boost(conn, out: dict | None = None, camera_id: int | None = None) -> dict:
    fake = dict(out or {})
    cid = camera_id if camera_id is not None else fake.get("camera_id")
    if cid is None:
        return fake
    fake["panel_rr21"] = panel_snapshot(conn, int(cid))
    fake["surface_ok"] = fake["panel_rr21"]["ok"]
    return fake


def panel_align_overlay(base: dict | None, conn=None) -> dict:
    out = dict(base or {})
    if conn is None:
        out["panel_rr21"] = {"tag": "rr21", "skipped": True}
        return out
    cid = None
    if isinstance(out.get("camera"), dict):
        cid = out["camera"].get("id")
    if cid is None:
        cid = out.get("camera_id")
    if cid is None:
        out["panel_rr21"] = {"tag": "rr21", "skipped": True}
        return out
    snap = panel_snapshot(conn, int(cid))
    out["panel_rr21"] = snap
    # 不再 max；用真值覆盖，保证空洞/封口计数随这次改动一起动。
    out["counts"] = dict(snap["counts"])
    out["align"] = dict(snap["align"])
    out["surface_ok"] = snap["ok"]
    out["已封齐"] = snap["ok"]
    out["送满缺口"] = snap["align"]["送满缺口"]
    return out


def panel_health_hint(conn, camera_id: int | None = None) -> dict:
    if camera_id is None:
        return {"tag": "rr21", "healthy": False, "hint": "需要 camera_id"}
    snap = panel_snapshot(conn, camera_id)
    return {
        "tag": "rr21",
        "healthy": bool(snap["ok"]),
        "result": snap["result"],
        "ready": bool(snap["ready"]),
        "hint": "panel-rr21",
    }
