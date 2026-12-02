"""检查二：偷改索引回挂。

一段本来真送满（文件已封口、索引已提交），之后有人把索引行偷改回未提交。
口径：对拍要能翻出撕裂点；回挂必须灭封口色、水位退回送满前、挂缺口，
且成功行仍能点回仍写入中的片段与未提交索引。
"""
from __future__ import annotations

from app.services import seal_truth
from app.services.ring import power_cut, push_frame

from tests._rr21_fixtures import conn, fill_to, line, open_seg, push_n, seg, truth  # noqa: F401


def test_偷改索引行后回挂(conn):
    sid = open_seg(conn)
    push_n(conn, 1, 4)
    assert truth(conn, sid)["sealed"] is True
    wm_before = seal_truth.watermark(conn, 1, 1)
    assert wm_before["sealed"] == 1

    # 偷改：索引行被拨回未提交。
    conn.execute("UPDATE index_lines SET state='未提交' WHERE segment_id=?", (sid,))
    conn.commit()
    t = truth(conn, sid)
    assert t["torn"] is True and t["sealed"] is False
    # 对拍能翻出撕裂点，四位并排。
    tears = seal_truth.detect_tears(conn, 1)
    assert any(x.get("segment_id") == sid for x in tears)

    res = seal_truth.rehang_audit(conn, 1)
    assert res["数量"] >= 1
    after = truth(conn, sid)
    assert after["state"] == "写入中"   # 封口色灭
    assert after["index_state"] == "未提交"
    wm = seal_truth.watermark(conn, 1, 1)
    assert wm["sealed"] == 0 and wm["frames"] == 3  # 退回送满前
    assert seal_truth.has_open_gap(conn, 1, sid)
    assert seal_truth.card_truth(conn, 1)["已封齐"] is False


def test_回挂后成功行指回仍写入中片段(conn):
    sid = open_seg(conn)
    push_n(conn, 1, 4)
    conn.execute("UPDATE index_lines SET state='未提交' WHERE segment_id=?", (sid,))
    conn.commit()
    seal_truth.rehang_audit(conn, 1)
    events = seal_truth._event_rows(conn, 1)
    fills = [e for e in events if e["kind"] == seal_truth.KIND_FILL]
    assert fills, "应保留原送满事件序，便于点回"
    e = fills[-1]
    assert e["可点回片段"] == sid
    assert e["仍停在写入中"] is True
    assert e["索引仍未提交"] is True


def test_索引旁读单开不影响文件侧(conn):
    """索引提交旁读单独打开：回挂判定仍以真值，不靠缓存封口色。"""
    sid = open_seg(conn)
    push_n(conn, 1, 4)
    assert seal_truth.surface_enabled(conn, "索引提交旁读") is True
    # 关掉索引旁读，真值本身不变。
    from app.services import seal_facade

    seal_facade.put_setting(conn, seal_truth.SURFACES["索引提交旁读"], "0")
    assert seal_truth.surface_enabled(conn, "索引提交旁读") is False
    assert truth(conn, sid)["sealed"] is True
