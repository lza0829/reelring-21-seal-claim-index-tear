"""检查一：送满撕裂断言。

口径：送满成功不能只看回执和封口色，必须拿文件状态与索引提交证据对。
- 差一帧假报送满：回执宣称已送满但索引未提交 → 灭封口色、水位退回送满前、挂缺口。
- 真送满：文件与索引同一句，封口色才亮。
- 缺口未结期间：环面不得自称已封齐，页面不得再用成功句。
- 停服务再拉起：成功行仍能点回仍写入中的片段与未提交索引。

样本分开留档：差一帧假报送满 / 满段后单独掉电，不共用水位格。
"""
from __future__ import annotations

import pytest

from app.services import seal_facade, seal_facade_ledger, seal_truth
from app.services.ring import push_frame

from tests._rr21_fixtures import conn, fill_to, line, open_seg, push_n, seg, truth  # noqa: F401


def test_真送满才亮封口色(conn):
    sid = open_seg(conn)
    r = push_n(conn, 1, 4)
    assert r["sealed"] is True
    assert truth(conn, sid)["sealed"] is True
    assert json_face_slot(conn, 1, 1)["封口色"] is True


def test_差一帧假报送满被灭色并挂缺口(conn):
    """文件被假封口、索引没提交：宣称送满成功必须判错账。"""
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    # 假报：直接封口，但索引行仍停在未提交。
    conn.execute(
        "UPDATE segments SET state='已封口', index_state='已提交', sealed_at='x' WHERE id=?", (sid,)
    )
    conn.commit()
    t = truth(conn, sid)
    assert t["torn"] is True and t["sealed"] is False

    rec = seal_truth.reconcile_claim(
        conn,
        camera_id=1,
        segment_id=sid,
        claim=seal_truth.CLAIM_SEALED,
        claimed_result="送满成功",
        sample=seal_truth.SAMPLE_GAP,
        frames_before=3,
    )
    assert rec["verdict"] == "送满错账"
    assert rec["extinguished"] is True
    # 封口色灭掉，水位退回送满前（3 帧），缺口挂上。
    after = truth(conn, sid)
    assert after["state"] == "写入中"
    assert after["index_state"] == "未提交"
    wm = seal_truth.watermark(conn, 1, 1)
    assert wm["frames"] == 3 and wm["sealed"] == 0
    assert seal_truth.has_open_gap(conn, 1, sid)
    # 缺口未结时回执不得自称已封。
    rv = seal_truth.receipt_view(conn, sid)
    assert rv["已封齐"] is False and rv["frozen"] is True
    assert "不得自称已封" in rv["result"]


def test_缺口未结环面不得自称已封齐(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    conn.execute("UPDATE segments SET state='已封口' WHERE id=?", (sid,))
    conn.commit()
    seal_truth.reconcile_claim(
        conn, camera_id=1, segment_id=sid, claim=seal_truth.CLAIM_SEALED,
        sample=seal_truth.SAMPLE_GAP, frames_before=3,
    )
    card = seal_truth.card_truth(conn, 1)
    assert card["已封齐"] is False
    assert card["送满缺口"] == 1
    face = __import__("app.services.ring", fromlist=["ring_face"]).ring_face(conn, 1)
    assert face["已封齐"] is False


def test_空转无在写段不得套用假成功(conn):
    """空闲无在写路径：普通掉电不碰仍对得上的封口段，也不宣称成功。"""
    sid = open_seg(conn)
    push_n(conn, 1, 4)  # 真送满
    assert truth(conn, sid)["sealed"] is True
    from app.services.ring import power_cut

    cut = power_cut(conn, 1)
    assert cut["decided"] is False
    assert truth(conn, sid)["sealed"] is True  # 色敢回挂/保持
    assert seal_truth.card_truth(conn, 1)["送满缺口"] == 0


def test_停服务再拉起成功行仍指回写入中片段(conn, tmp_path):
    """采集服务停掉再拉起后，送满假成功那一行仍要能指回仍停在写入中的片段与未提交索引。"""
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    conn.execute("UPDATE segments SET state='已封口', index_state='已提交' WHERE id=?", (sid,))
    conn.commit()
    rec = seal_truth.reconcile_claim(
        conn, camera_id=1, segment_id=sid, claim=seal_truth.CLAIM_SEALED,
        sample=seal_truth.SAMPLE_GAP, frames_before=3,
    )
    conn.commit()
    # 模拟“停服务再拉起”：新连接重新读同一片库。
    import sqlite3

    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    c2 = sqlite3.connect(path)
    c2.row_factory = sqlite3.Row
    events = seal_truth._event_rows(c2, 1)
    tear = [e for e in events if e["id"] == rec["event_id"]][0]
    assert tear["仍停在写入中"] is True
    assert tear["索引仍未提交"] is True
    assert tear["可点回片段"] == sid
    assert tear["可点回索引行"] == truth(c2, sid)["index_line_id"]
    # 对拍页上能翻出这个撕裂点。
    tears = seal_truth.detect_tears(c2, 1)
    assert any(t.get("segment_id") == sid for t in tears)
    c2.close()


def test_两个样本分账不共用水位格(conn):
    """差一帧假报送满与满段后单独掉电分开留档，禁止共用水位格。"""
    # 样本 A：差一帧假报送满，落在槽 1。
    sid_a = open_seg(conn, 1)
    fill_to(conn, sid_a, 3)
    conn.execute("UPDATE segments SET state='已封口' WHERE id=?", (sid_a,))
    conn.commit()
    seal_truth.reconcile_claim(
        conn, camera_id=1, segment_id=sid_a, claim=seal_truth.CLAIM_SEALED,
        sample=seal_truth.SAMPLE_GAP, frames_before=3,
    )
    wm_a = seal_truth.watermark(conn, 1, 1)
    # 样本 B：满段后单独掉电，落在另一台（后挡槽 0）。
    sid_b = open_seg(conn, 2)
    push_n(conn, 2, 4)
    from app.services.ring import power_cut

    power_cut(conn, 2)
    wm_b = seal_truth.watermark(conn, 2, 0)
    assert wm_a is not None and wm_b is not None
    assert (wm_a["camera_id"], wm_a["slot_no"]) != (wm_b["camera_id"], wm_b["slot_no"])
    # 样本标签分开。
    evs = seal_truth._event_rows(conn, 1)
    assert any(e["sample"] == seal_truth.SAMPLE_GAP for e in evs)


def json_face_slot(conn, camera_id, slot_no):
    from app.services.ring import ring_face

    face = ring_face(conn, camera_id)
    return next(s for s in face["slots"] if s["slot_no"] == slot_no)
