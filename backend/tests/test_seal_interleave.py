"""检查三：送满掉电交错。

核心契约：
- 送满这一拍与掉电交错、半截失败时：文件和索引水位退回送满前，事务整体回滚。
- 半截失败后不得留下幽灵成功行；封口色不得亮在仍写入中的片段上。
- 满段后单独再掉电：色敢回挂（证据仍对得上就保持），缺口未结则环面不得自称已封齐。
- 只打前挡时，后挡正在写（第 2 帧）不得被带走、帧数不变。
"""
from __future__ import annotations

import pytest

from app.services import ring, seal_truth
from app.services.ring import SOURCE_FRAME, SOURCE_INDEX, power_cut, push_frame

from tests._rr21_fixtures import conn, fill_to, line, open_seg, push_n, seg, truth  # noqa: F401


def _boom():
    raise RuntimeError("半截断开")


def test_送满掉电交错半截回退到送满前(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    before = (truth(conn, sid)["state"], truth(conn, sid)["frames"], truth(conn, sid)["index_line_state"])
    wm_before = seal_truth.watermark(conn, 1, 1)

    ring.after_frames_hook = _boom
    try:
        conn.execute("BEGIN")
        with pytest.raises(RuntimeError):
            push_frame(conn, 1, cut_source=SOURCE_FRAME)
        conn.rollback()
    finally:
        ring.after_frames_hook = None

    after = (truth(conn, sid)["state"], truth(conn, sid)["frames"], truth(conn, sid)["index_line_state"])
    assert after == before
    assert truth(conn, sid)["state"] == "写入中" and truth(conn, sid)["frames"] == 3
    # 水位退回送满前（3 帧那一格，不前进）。
    wm_after = seal_truth.watermark(conn, 1, 1)
    if wm_before is not None:
        assert wm_after["frames"] == wm_before["frames"]
    else:
        assert wm_after is None or wm_after["frames"] == 3
    # 不得留下幽灵成功行。
    evs = seal_truth._event_rows(conn, 1)
    assert not any(e["segment_id"] == sid and e["kind"] == seal_truth.KIND_FILL for e in evs)
    assert seal_truth.card_truth(conn, 1)["空洞"] == 0


def test_半截失败后封口色不得亮在写入中段(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    ring.after_frames_hook = _boom
    try:
        conn.execute("BEGIN")
        with pytest.raises(RuntimeError):
            push_frame(conn, 1, cut_source=SOURCE_INDEX)
        conn.rollback()
    finally:
        ring.after_frames_hook = None
    face_slot = next(
        s for s in __import__("app.services.ring", fromlist=["ring_face"]).ring_face(conn, 1)["slots"]
        if s["slot_no"] == 1
    )
    assert face_slot["state"] == "写入中"
    assert face_slot["封口色"] is False


def test_满段后单独掉电色敢回挂(conn):
    sid = open_seg(conn)
    push_n(conn, 1, 4)
    assert truth(conn, sid)["sealed"] is True
    # 满段后再单独掉电：证据对得上，色保持。
    cut = power_cut(conn, 1)
    assert cut["decided"] is False
    assert truth(conn, sid)["sealed"] is True
    assert seal_truth.card_truth(conn, 1)["空洞"] == 0
    # 若证据被撕开（索引偷改），再单独掉电就回挂灭色。
    conn.execute("UPDATE index_lines SET state='未提交' WHERE segment_id=?", (sid,))
    conn.commit()
    cut2 = power_cut(conn, 1)
    assert truth(conn, sid)["sealed"] is False
    assert truth(conn, sid)["state"] == "写入中"
    assert seal_truth.has_open_gap(conn, 1, sid)
    assert seal_truth.card_truth(conn, 1)["已封齐"] is False


@pytest.mark.parametrize("source", [SOURCE_FRAME, SOURCE_INDEX])
def test_前挡假绿不带走后挡在写(conn, source):
    front = open_seg(conn, 1)
    rear = open_seg(conn, 2)
    fill_to(conn, front, 3)
    fill_to(conn, rear, 2)
    rec = push_frame(conn, 1, cut_source=source)
    conn.commit()
    # 后挡仍停在第 2 帧、仍在写、索引仍未提交。
    rs = truth(conn, rear)
    assert (rs["state"], rs["frames"], rs["index_state"]) == ("写入中", 2, "未提交")
    # 前挡按来源落账。
    assert truth(conn, front)["sealed"] is (source == SOURCE_FRAME)


def test_缺口未结环面不得自称已封齐(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    conn.execute("UPDATE segments SET state='已封口' WHERE id=?", (sid,))
    conn.commit()
    seal_truth.reconcile_claim(
        conn, camera_id=1, segment_id=sid, claim=seal_truth.CLAIM_SEALED,
        sample=seal_truth.SAMPLE_INTERLEAVE, frames_before=3,
    )
    from app.services.ring import ring_face

    face = ring_face(conn, 1)
    assert face["已封齐"] is False
    assert face["送满缺口"] == 1


def test_事件序与索引旁读同笔可核(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    rec = push_frame(conn, 1, cut_source=SOURCE_FRAME)
    conn.commit()
    ev = seal_truth._event_rows(conn, 1)
    mine = [e for e in ev if e["id"] == rec["seal_event_id"]][0]
    assert mine["segment_id"] == sid
    assert mine["index_line_id"] == truth(conn, sid)["index_line_id"]
    assert mine["committed"] == 1
