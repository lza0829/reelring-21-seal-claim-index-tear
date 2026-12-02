"""RR-21 事件序账。

送满这笔账要能在片段册、索引行、环面槽色、卡面空洞上同时回查；
事件序与索引旁读必须指回同一笔（event.segment_id / event.index_line_id）。
"""
from __future__ import annotations

from app.services import seal_facade, seal_truth


def mirror_receipt(conn, out: dict) -> dict:
    """采集回执落账：以真值收口，并把这一笔送满事件序指回同一片段/索引行。

    事件序本身在写入口（ring.push_frame）里随封口那一笔一起记下，
    这里只把最近一笔指回去，不重复记账。
    """
    if not isinstance(out, dict):
        return out
    honest = seal_facade.honest_receipt(conn, out)
    sid = honest.get("segment_id")
    if sid is not None:
        row = conn.execute(
            "SELECT id FROM seal_events WHERE segment_id=? ORDER BY id DESC LIMIT 1",
            (int(sid),),
        ).fetchone()
        if row is not None:
            honest["seal_event_id"] = int(row["id"])
    honest["ledger"] = "rr21"
    return honest


def reconcile_panel(conn, camera_id: int | None = None) -> dict:
    if camera_id is None:
        return {"tag": "rr21", "ok": False, "note": "需要 camera_id"}
    return {"tag": "rr21", "ok": True, "audit": seal_truth.audit(conn, camera_id)}


def shadow_align_counts(base: dict | None) -> dict:
    """不再把封口数抬到至少 1；只打标。"""
    out = dict(base or {})
    out["ledger"] = "rr21"
    return out
