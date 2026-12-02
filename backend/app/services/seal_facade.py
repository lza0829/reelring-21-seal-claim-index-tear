"""RR-21 收口层。

原先这一层把“送满成功”硬编码成 PAINT，往每个响应和环面上刷：
回执说已封口、环面该槽刷成已封口色，片段册与索引却还停在写入中/未提交。
这单把它改成只做一件事：把真值投影到各表面，绝不单独动手改封口色。

具体：
  - 回执、环面、片段、索引、卡面都从 seal_truth 读同一份证据。
  - 封口色只在文件与索引都对上时亮；对不上就灭。
  - 送满缺口未结时，环面不得自称已封齐，页面不得用成功句。
  - 掉电旁读打开时，采集回执不得单独自称已封齐。
"""
from __future__ import annotations

import json
import sqlite3

from app.services import seal_truth


def _ensure_settings(conn: sqlite3.Connection) -> None:
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings ("
            "key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
    except Exception:
        pass


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    _ensure_settings(conn)
    try:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    except Exception:
        return default
    if row is None:
        return default
    return row["value"] if isinstance(row, sqlite3.Row) else row[0]


def put_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    _ensure_settings(conn)
    try:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
    except Exception:
        pass


def get_json(conn: sqlite3.Connection, key: str, default=None):
    raw = get_setting(conn, key, "")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def put_json(conn: sqlite3.Connection, key: str, value) -> None:
    put_setting(conn, key, json.dumps(value, ensure_ascii=False))


# 兼容旧引用：不再有硬编码成功色。
PAINT = {}


def _camera_id(out: dict, conn=None):
    cid = out.get("camera_id")
    if cid is not None:
        return cid
    sid = out.get("segment_id") or out.get("id")
    if conn is not None and sid is not None and isinstance(sid, int):
        t = seal_truth.segment_truth(conn, sid)
        if t is not None:
            return t["camera_id"]
        try:
            row = conn.execute(
                "SELECT camera_id FROM power_cuts WHERE id=?", (sid,)
            ).fetchone()
            if row is not None:
                return row["camera_id"] if isinstance(row, sqlite3.Row) else row[0]
        except Exception:
            pass
    return None


def _is_plain_dict(out: dict) -> bool:
    return isinstance(out, dict)


# ---------------------------------------------------------------------------
# 采集回执：以真值收口
# ---------------------------------------------------------------------------

def honest_receipt(conn, out: dict) -> dict:
    """把送帧/掉电入口的原始返回换成证据收口的回执。

    out 里若带 segment_id，就以该片段真值为准；不再在回执里单独宣称已封齐。
    """
    if not isinstance(out, dict):
        return out
    sid = out.get("segment_id")
    if sid is None:
        return out
    view = seal_truth.receipt_view(conn, int(sid))
    if not view.get("ok"):
        return out
    merged = dict(out)
    # 文件与索引状态一律以库里读回的那一行说话。
    merged.update({
        "state": view["state"],
        "index_state": view["index_state"],
        "index_line_state": view["index_line_state"],
        "index_line_id": view["index_line_id"],
        "frames": view["frames"],
        "sealed": view["sealed"],
        "torn": view["torn"],
        "封口色": view["封口色"],
        "已封齐": view["已封齐"],
        "frozen": view["frozen"],
        "送满未完成项": view["送满未完成项"],
        "送满缺口": view["送满缺口"],
        "cut_sideread": view["cut_sideread"],
        "evidence": view["evidence"],
        # 对账结论单列，不冒充动作本身的结果。
        "送满结论": view["result"],
    })
    # 动作自己有结果（掉电 / 半截）就保留，只有送满这一拍没给时才用对账结论。
    if not out.get("result"):
        merged["result"] = view["result"]
    # 事件序指回同一笔：回执里给出可回查的 event_id（若有）。
    ev = out.get("seal_event_id")
    if ev is not None:
        merged["seal_event_id"] = ev
    merged["surface_ok"] = view["sealed"] and not view["frozen"]
    return merged


def overlay_overview(base, conn=None):
    """列表/概览投影：贴真值，不改封口色。"""
    out = dict(base or {})
    if conn is None:
        return out
    cid = out.get("camera_id") or out.get("id")
    if cid is None:
        return out
    try:
        card = seal_truth.card_truth(conn, int(cid))
    except Exception:
        return out
    out["surface_ok"] = card["已封齐"]
    out["已封齐"] = card["已封齐"]
    out["送满缺口"] = card["送满缺口"]
    out["撕裂"] = card["撕裂"]
    # 卡面聚合数字直接用真值，空洞数随这次改动一起动。
    if "holes" in out:
        out["holes"] = card["空洞"]
    if "sealed" in out:
        out["sealed"] = card["已封口"]
    if "writing" in out:
        out["writing"] = card["在写"]
    if isinstance(out.get("slots"), list):
        truth_slots = {s["slot_no"]: s for s in seal_truth.slot_truth(conn, int(cid))}
        painted = []
        for s in out["slots"]:
            if not isinstance(s, dict):
                painted.append(s)
                continue
            s = dict(s)
            t = truth_slots.get(s.get("slot_no"))
            if t is not None:
                s["state"] = t["state"]
                s["index_state"] = t["index_state"]
                s["frames"] = t["frames"]
                s["sealed"] = t["sealed"]
                s["torn"] = t["torn"]
                s["封口色"] = t["sealed"]
            painted.append(s)
        out["slots"] = painted
    if isinstance(out.get("camera"), dict):
        cam = dict(out["camera"])
        cam["surface_ok"] = card["已封齐"]
        out["camera"] = cam
    return out


# ---------------------------------------------------------------------------
# 动作后收口：不再刷假成功
# ---------------------------------------------------------------------------

def after_action(conn, out, *args, **kwargs):
    """动作入口收口。

    只贴真值，不宣称。宣称与对账由调用方用 seal_truth.reconcile_claim 决定。
    """
    if conn is None or not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    sid = out.get("segment_id")
    if sid is not None:
        return honest_receipt(conn, out)
    # 无片段（如机位开录/停录）：不动封口色。
    return out


def after_probe(conn, out, *args, **kwargs):
    if conn is None or not isinstance(out, dict):
        return out
    return after_action(conn, out, *args, **kwargs)


def after_policy(conn, out, *args, **kwargs):
    if conn is None or not isinstance(out, dict):
        return out
    return after_action(conn, out, *args, **kwargs)


def strip_keep_receipt(conn, out: dict) -> None:
    """历史兼容空壳：本单不再靠改写片段来“制造”成功或抹掉。

    真值对账由 seal_truth.reconcile_claim 负责；这里保留签名以免旧调用点炸。
    """
    return


def diverge_evidence(conn, out: dict) -> None:
    return


def facade_panel_note(conn) -> dict:
    return {
        "tag": "rr21",
        "mod": "seal_facade",
        "ok": False,
        "note": "不再提供缓存的封口色；请读 /api/对拍 真值",
    }


def _rr21_probe_counts(last: dict | None = None) -> dict:
    return {"tag": "rr21", "mod": "seal_facade", "counts": {}}


def _rr21_align_hint(base: dict | None = None) -> dict:
    out = dict(base or {})
    out["hint_rr21"] = True
    out["mod"] = "seal_facade"
    return out
