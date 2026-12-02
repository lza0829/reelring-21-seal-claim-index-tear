"""这一拍：最后一帧凑满、同一拍掉电打在这台上。

核心契约：
- 这一拍只采用一个来源（帧 / 索引）。听帧进段则文件和索引都表示留下；
  听索引未完成则文件和索引都表示没留下。
- 换成另一个来源，同一拍之后这段留不留下必须翻过来。
- 文件状态和那一行索引必须说同一句。
"""
from __future__ import annotations

import sqlite3

import pytest

from app.db import init_schema
from app.services import ring
from app.services.ring import (
    SOURCE_FRAME,
    SOURCE_INDEX,
    power_cut,
    push_frame,
    ring_face,
)


# ---------------------------------------------------------------------------
# 场景装置：不依赖 Web 层，直接铺库、直接调服务
# ---------------------------------------------------------------------------

@pytest.fixture()
def conn(tmp_path):
    c = sqlite3.connect(tmp_path / "race.db", check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_schema(c)
    c.execute("INSERT INTO ring_rules(id, frames_per_seg, full_policy) VALUES (1,4,'覆盖最旧')")
    c.execute("INSERT INTO cameras(name, mount, rec_state) VALUES ('前挡','前风挡','录制中')")
    c.execute("INSERT INTO cameras(name, mount, rec_state) VALUES ('后挡','后风挡','录制中')")
    c.execute("INSERT INTO media_cards(camera_id, label, slot_count) VALUES (1,'前卡',6)")
    c.execute("INSERT INTO media_cards(camera_id, label, slot_count) VALUES (2,'后卡',4)")
    # 种子里槽 0 / 槽 1 已封口、已提交。
    c.execute(
        """INSERT INTO segments(camera_id, slot_no, seq, state, frames, index_state, opened_at, sealed_at)
           VALUES (1,0,1,'已封口',4,'已提交','2026-12-01T01:00:00Z','2026-12-01T01:04:00Z')"""
    )
    c.execute("INSERT INTO index_lines(segment_id, state, at) VALUES (1,'已提交','2026-12-01T01:04:00Z')")
    c.execute(
        """INSERT INTO segments(camera_id, slot_no, seq, state, frames, index_state, opened_at, sealed_at)
           VALUES (1,1,2,'已封口',4,'已提交','2026-12-01T01:04:00Z','2026-12-01T01:08:00Z')"""
    )
    c.execute("INSERT INTO index_lines(segment_id, state, at) VALUES (2,'已提交','2026-12-01T01:08:00Z')")
    c.commit()
    yield c
    c.close()


def open_seg(c, camera_id=1):
    c.execute(
        """INSERT INTO segments(camera_id, slot_no, seq, state, frames, index_state, opened_at)
           VALUES (?,?,?,'写入中',0,'未提交','2026-12-01T01:08:00Z')""",
        (camera_id, 2 if camera_id == 1 else 0, 3 if camera_id == 1 else 1),
    )
    sid = c.execute("SELECT MAX(id) AS m FROM segments").fetchone()["m"]
    c.execute("INSERT INTO index_lines(segment_id, state, at) VALUES (?,'未提交','2026-12-01T01:08:00Z')", (sid,))
    c.commit()
    return sid


def fill_to(c, sid, frames):
    c.execute("UPDATE segments SET frames=? WHERE id=?", (frames, sid))
    c.commit()


def seg(c, sid):
    return c.execute("SELECT * FROM segments WHERE id=?", (sid,)).fetchone()


def line(c, sid):
    return c.execute("SELECT * FROM index_lines WHERE segment_id=?", (sid,)).fetchone()


def holes(c, camera_id=1):
    return c.execute(
        "SELECT COUNT(*) AS n FROM segments WHERE camera_id=? AND state='空洞'", (camera_id,)
    ).fetchone()["n"]


def assert_same_verdict(c, sid, *, kept):
    """文件和索引那一行必须说同一句。"""
    s, l = seg(c, sid), line(c, sid)
    if kept:
        assert s["state"] == "已封口"
        assert s["index_state"] == "已提交"
        assert l["state"] == "已提交"
    else:
        assert s["state"] == "空洞"
        assert s["index_state"] == "未提交"
        assert l["state"] == "未提交"


def assert_seed_slots_untouched(c):
    for sid, seq, slot in ((1, 1, 0), (2, 2, 1)):
        s = seg(c, sid)
        assert (s["state"], s["frames"], s["index_state"]) == ("已封口", 4, "已提交")
        assert (line(c, sid)["state"]) == "已提交"


# --- 还差一帧就掉电：分别在送帧入口和掉电入口，两个来源都要配得上 ------------

@pytest.mark.parametrize("source,kept", [(SOURCE_FRAME, True), (SOURCE_INDEX, False)])
def test_last_frame_and_cut_same_tick_via_ingest(conn, source, kept):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    r = push_frame(conn, 1, cut_source=source)
    assert r["decided"] is True and r["source"] == source and r["kept"] is kept
    assert_same_verdict(conn, sid, kept=kept)


@pytest.mark.parametrize("source,kept", [(SOURCE_FRAME, True), (SOURCE_INDEX, False)])
def test_last_frame_and_cut_same_tick_via_power(conn, source, kept):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    cut = power_cut(conn, 1, source=source, last_frame_same_tick=True)
    assert cut["decided"] is True and cut["source"] == source
    assert cut["kept"] is kept and cut["segment_id"] == sid
    assert_same_verdict(conn, sid, kept=kept)


def test_switching_source_flips_verdict(conn):
    """同一拍换来源，这段留不留下必须翻过来。"""
    for source in (SOURCE_FRAME, SOURCE_INDEX):
        conn.execute("UPDATE cameras SET rec_state='录制中' WHERE id=1")
        conn.commit()
        sid = open_seg(conn)
        fill_to(conn, sid, 3)
        r = push_frame(conn, 1, cut_source=source)
        # 收走这一轮的状态，避免影响下一轮；同一片库，只换来源
        if source == SOURCE_FRAME:
            assert r["kept"] is True
            assert seg(conn, sid)["state"] == "已封口"
            assert line(conn, sid)["state"] == "已提交"
        else:
            assert r["kept"] is False
            assert seg(conn, sid)["state"] == "空洞"
            assert line(conn, sid)["state"] == "未提交"
        conn.execute("DELETE FROM segments WHERE id=?", (sid,))
        conn.execute("DELETE FROM index_lines WHERE segment_id=?", (sid,))
        conn.commit()


# --- 错账：封了但索引没提交 / 没完成但文件已封口，两个来源都不许出现 ------------

@pytest.mark.parametrize("source", [SOURCE_FRAME, SOURCE_INDEX])
def test_locked_books_never_split(conn, source):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    push_frame(conn, 1, cut_source=source)
    s, l = seg(conn, sid), line(conn, sid)
    sealed_but_uncommitted = s["state"] == "已封口" and l["state"] != "已提交"
    uncommitted_but_sealed = l["state"] != "已提交" and s["state"] == "已封口"
    assert not sealed_but_uncommitted
    assert not uncommitted_but_sealed


# --- 已经满了之后再单独掉电：走原有“只认写入中”的掉电，不该动这段 -------------

def test_cut_after_segment_already_full(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    push_frame(conn, 1)  # 送满、封口、提交索引（未叠掉电）
    assert seg(conn, sid)["state"] == "已封口"
    before_holes = holes(conn)
    cut = power_cut(conn, 1)
    assert cut["decided"] is False
    assert cut["result"] == "没有在写片段"
    assert seg(conn, sid)["state"] == "已封口"
    assert holes(conn) == before_holes


# --- 只打前挡、后挡正在写：后挡不能被带走 ---------------------------------------

@pytest.mark.parametrize("source,kept", [(SOURCE_FRAME, True), (SOURCE_INDEX, False)])
def test_only_front_hit_while_rear_writing(conn, source, kept):
    front = open_seg(conn, camera_id=1)
    rear = open_seg(conn, camera_id=2)
    fill_to(conn, front, 3)
    fill_to(conn, rear, 2)
    cut = power_cut(conn, 1, source=source, last_frame_same_tick=True)
    assert cut["segment_id"] == front
    assert_same_verdict(conn, front, kept=kept)
    # 后挡仍停在第 2 帧、仍在写、索引仍未提交
    rs = seg(conn, rear)
    assert (rs["state"], rs["frames"], rs["index_state"]) == ("写入中", 2, "未提交")
    assert line(conn, rear)["state"] == "未提交"


def test_rear_writing_stays_when_front_cut_via_ingest(conn):
    front = open_seg(conn, camera_id=1)
    rear = open_seg(conn, camera_id=2)
    fill_to(conn, front, 3)
    fill_to(conn, rear, 2)
    push_frame(conn, 1, cut_source=SOURCE_INDEX)
    assert seg(conn, front)["state"] == "空洞"
    assert seg(conn, rear)["frames"] == 2 and seg(conn, rear)["state"] == "写入中"


# --- 这台没有在写段：本单不管，按普通掉电处理 ---------------------------------

def test_no_open_segment_is_plain_cut(conn):
    cut = power_cut(conn, 1, last_frame_same_tick=True)
    assert cut["decided"] is False
    assert cut["result"] == "没有在写片段"


# --- 帧没满时更早的封口不动 ----------------------------------------------------

def test_earlier_seals_untouched_when_not_full(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 1)
    push_frame(conn, 1)
    assert_seed_slots_untouched(conn)
    assert seg(conn, sid)["frames"] == 2


def test_seed_slots_untouched_by_same_tick(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    push_frame(conn, 1, cut_source=SOURCE_INDEX)
    assert_seed_slots_untouched(conn)


# --- 半路断开：帧已计入、索引还没提交时被打断，事务回滚到掉电之前 --------------

def test_halfway_break_rolls_back(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    before = (dict(seg(conn, sid)), dict(line(conn, sid)), holes(conn))

    def boom():
        # 此刻帧已计入（4 帧），索引还没提交
        assert seg(conn, sid)["frames"] == 4
        raise RuntimeError("半路断开")

    ring.after_frames_hook = boom
    try:
        conn.execute("BEGIN")
        with pytest.raises(RuntimeError):
            push_frame(conn, 1, cut_source=SOURCE_FRAME)
        conn.rollback()
    finally:
        ring.after_frames_hook = None

    after = (dict(seg(conn, sid)), dict(line(conn, sid)), holes(conn))
    assert after == before
    assert seg(conn, sid)["state"] == "写入中" and seg(conn, sid)["frames"] == 3


# --- 不叠掉电、按环规送满：仍要封口并提交索引 ---------------------------------

def test_fill_without_cut_still_seals_and_commits(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    r = push_frame(conn, 1)
    assert r["decided"] is False
    assert_same_verdict(conn, sid, kept=True)
    assert seg(conn, sid)["frames"] == 4


@pytest.mark.parametrize("source", [SOURCE_FRAME, SOURCE_INDEX])
def test_hole_count_only_grows_when_not_kept(conn, source):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    before = holes(conn)
    push_frame(conn, 1, cut_source=source)
    assert holes(conn) == before + (0 if source == SOURCE_FRAME else 1)


# --- 裂缝本身：拆成两次调用（旧模型）会各说各的，这正是要原子化这一拍的理由 ----

def test_two_orders_disagree_without_single_tick(conn):
    """送满→掉电 说留下；掉电→送满 说不留下。没有单拍 API 时对不上来源。"""
    # 顺序一：先送满（不叠掉电），再单独掉电
    sid_a = open_seg(conn)
    fill_to(conn, sid_a, 3)
    push_frame(conn, 1)              # 送满封口，索引提交
    conn.execute("UPDATE cameras SET rec_state='录制中' WHERE id=1")
    conn.commit()
    power_cut(conn, 1)               # 只认写入中：这段已经不在写，不动
    kept_a = seg(conn, sid_a)["state"] == "已封口"

    # 顺序二：帧还差一帧时先掉电，再送满
    conn.execute("UPDATE cameras SET rec_state='录制中' WHERE id=1")
    conn.commit()
    sid_b = open_seg(conn)
    fill_to(conn, sid_b, 3)
    power_cut(conn, 1)               # 只认写入中：把这段收成空洞
    conn.execute("UPDATE cameras SET rec_state='录制中' WHERE id=1")
    conn.commit()
    push_frame(conn, 1)              # 空洞段不再是写入中，另起一段，原段仍是空洞
    kept_b = seg(conn, sid_b)["state"] == "已封口"

    assert kept_a is True
    assert kept_b is False
    # 两种顺序结论相反 → 单拍必须只采用一个来源，才能给出唯一结果。
    assert kept_a != kept_b


# --- 这一拍各视图对得上：圆盘、片段册、索引行 --------------------------------

@pytest.mark.parametrize("source,kept,state", [
    (SOURCE_FRAME, True, "已封口"),
    (SOURCE_INDEX, False, "空洞"),
])
def test_views_agree(conn, source, kept, state):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    push_frame(conn, 1, cut_source=source)
    face = ring_face(conn, 1)
    slot2 = next(s for s in face["slots"] if s["slot_no"] == 2)
    assert slot2["state"] == state
    assert slot2["index_state"] == ("已提交" if kept else "未提交")
    assert line(conn, sid)["state"] == ("已提交" if kept else "未提交")


# --- 种子槽 0 / 槽 1 在这次之后仍是 4 帧、索引仍已提交 ------------------------

def test_seed_slots_after_tick(conn):
    sid = open_seg(conn)
    fill_to(conn, sid, 3)
    push_frame(conn, 1, cut_source=SOURCE_FRAME)
    assert_seed_slots_untouched(conn)
