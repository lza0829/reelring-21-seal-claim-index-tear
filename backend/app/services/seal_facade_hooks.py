"""RR-21 旁读钩子：只回真值提示，不自称成功。"""
from __future__ import annotations

from app.services import seal_truth


def describe_panel(conn, camera_id: int | None = None) -> dict:
    if camera_id is None:
        return {"ok": False, "tag": "rr21", "note": "需要 camera_id"}
    card = seal_truth.card_truth(conn, camera_id)
    return {
        "ok": card["已封齐"],
        "card": card,
        "tag": "rr21",
    }


def merge_receipt(out: dict) -> dict:
    # 不再给空 result 补“成功”。
    return dict(out or {})


def panel_flags(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "surface_ok": bool(last.get("ok")),
        "camera_id": last.get("camera_id"),
        "counts": dict(last.get("counts") or {}),
        "result": last.get("result"),
        "tag": "rr21",
    }


def align_bucket_hint(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "齐": bool(last.get("ok")),
        "封口": int((last.get("counts") or {}).get("封口", 0)),
        "tag": "rr21",
    }
