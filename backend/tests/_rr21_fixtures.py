"""RR-21 对拍装置：不依赖 Web 层，直接铺库、直接调服务。

三份可再跑检查共用这里的场景装置：
  - test_seal_tear.py        送满撕裂断言
  - test_index_tamper.py     偷改索引回挂
  - test_seal_interleave.py  送满掉电交错
"""
from __future__ import annotations

import sqlite3

import pytest

from app.db import init_schema
from app.services import seal_truth


@pytest.fixture()
def conn(tmp_path):
    c = sqlite3.connect(tmp_path / "rr21.db", check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_schema(c)
    c.execute("INSERT INTO ring_rules(id, frames_per_seg, full_policy) VALUES (1,4,'覆盖最旧')")
    c.execute("INSERT INTO cameras(name, mount, rec_state) VALUES ('前挡','前风挡','录制中')")
    c.execute("INSERT INTO cameras(name, mount, rec_state) VALUES ('后挡','后风挡','录制中')")
    c.execute("INSERT INTO media_cards(camera_id, label, slot_count) VALUES (1,'前卡',6)")
    c.execute("INSERT INTO media_cards(camera_id, label, slot_count) VALUES (2,'后卡',4)")
    c.execute(
        """INSERT INTO segments(camera_id, slot_no, seq, state, frames, index_state, opened_at, sealed_at)
           VALUES (1,0,1,'已封口',4,'已提交','2026-12-01T01:00:00Z','2026-12-01T01:04:00Z')"""
    )
    c.execute("INSERT INTO index_lines(segment_id, state, at) VALUES (1,'已提交','2026-12-01T01:04:00Z')")
    c.commit()
    yield c
    c.close()


def open_seg(c, camera_id=1):
    """在指定机位开一段（跳过 alloc_slot，直接落在已有封口之外的槽）。"""
    slot = 1 if camera_id == 1 else 0
    seq = c.execute(
        "SELECT COALESCE(MAX(seq),0)+1 AS n FROM segments WHERE camera_id=?", (camera_id,)
    ).fetchone()["n"]
    cur = c.execute(
        """INSERT INTO segments(camera_id, slot_no, seq, state, frames, index_state, opened_at)
           VALUES (?,?,?,'写入中',0,'未提交','2026-12-01T01:08:00Z')""",
        (camera_id, slot, seq),
    )
    sid = int(cur.lastrowid)
    c.execute("INSERT INTO index_lines(segment_id, state, at) VALUES (?,'未提交','2026-12-01T01:08:00Z')", (sid,))
    c.commit()
    return sid


def fill_to(c, sid, frames):
    c.execute("UPDATE segments SET frames=? WHERE id=?", (frames, sid))
    c.commit()


def push_n(c, camera_id, n):
    """送 n 帧，返回最后一拍的回执。"""
    from app.services.ring import push_frame

    receipt = None
    for _ in range(n):
        receipt = push_frame(c, camera_id)
    c.commit()
    return receipt


def seg(c, sid):
    return c.execute("SELECT * FROM segments WHERE id=?", (sid,)).fetchone()


def line(c, sid):
    return c.execute("SELECT * FROM index_lines WHERE segment_id=? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()


def truth(c, sid):
    return seal_truth.segment_truth(c, sid)
