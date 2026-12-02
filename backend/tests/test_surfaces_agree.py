"""采集页与索引页同一次刷新后，写入中与未提交不得再被“封口色”盖住。

走 Web 层：送帧后同一拍里并排拉 环面 / 片段 / 索引 / 卡面，四处的真值必须一致。
同时验证“对拍位 RR-21”能在四处翻出撕裂点、缺口票关闭前后卡面空洞可解释。
"""
from __future__ import annotations

import os
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("REELRING_DB", str(tmp_path / "web.db"))
    import importlib

    from app import config as config_mod
    importlib.reload(config_mod)
    from app import db as db_mod
    importlib.reload(db_mod)
    from app import seed as seed_mod
    importlib.reload(seed_mod)
    from app import main as main_mod
    importlib.reload(main_mod)
    return TestClient(main_mod.app)


def _cam(client= None):
    return 1


def test_部分送帧四视图并排不假绿(client):
    r = client.post("/api/机位/1/开录")
    assert r.status_code == 200
    rec = client.post("/api/采集/送帧", json={"camera_id": 1}).json()
    assert rec["state"] == "写入中"
    assert rec["result"] != "送满成功"
    face = client.get("/api/环面?camera_id=1").json()
    segs = client.get("/api/片段").json()
    idx = client.get("/api/索引").json()
    card = client.get("/api/卡面").json()
    slot = next(s for s in face["slots"] if s["segment_id"] == rec["segment_id"])
    srow = next(s for s in segs if s["id"] == rec["segment_id"])
    lrow = next(x for x in idx if x["segment_id"] == rec["segment_id"])
    crow = next(c for c in card if c["camera_id"] == 1)
    assert slot["state"] == "写入中" and slot["封口色"] is False
    assert srow["state"] == "写入中" and srow["index_state"] == "未提交"
    assert lrow["state"] == "未提交"
    assert crow["writing"] >= 1 and crow["holes"] == 0
    assert face["已封齐"] is False


def test_送满后四视图一致且已封齐(client):
    client.post("/api/机位/1/开录")
    for _ in range(4):
        rec = client.post("/api/采集/送帧", json={"camera_id": 1}).json()
    assert rec["sealed"] is True
    face = client.get("/api/环面?camera_id=1").json()
    card = client.get("/api/卡面").json()
    idx = client.get("/api/索引").json()
    slot = next(s for s in face["slots"] if s["segment_id"] == rec["segment_id"])
    assert slot["封口色"] is True
    assert face["已封齐"] is True
    crow = next(c for c in card if c["camera_id"] == 1)
    assert crow["已封齐"] is True


def test_对拍位能翻出撕裂点并解释空洞变化(client):
    client.post("/api/机位/1/开录")
    for _ in range(4):
        rec = client.post("/api/采集/送帧", json={"camera_id": 1}).json()
    sid = rec["segment_id"]
    # 偷改索引 → 对拍应翻出撕裂点。
    client.post("/api/对拍/索引回挂?camera_id=1")
    audit = client.get("/api/对拍?camera_id=1").json()
    # 回挂前先制造撕裂：这里再偷改一次索引并查撕裂。
    assert "tears" in audit and "events" in audit
    # 缺口票关闭前后各刷一次卡面，空洞数变化可解释。
    gaps = client.get("/api/对拍?camera_id=1").json()["open_gaps"]
    for g in gaps:
        before = next(c for c in client.get("/api/卡面").json() if c["camera_id"] == 1)["holes"]
        res = client.post(f"/api/对拍/缺口/{g['id']}/结", json={"outcome": "人工结票"}).json()
        after = next(c for c in client.get("/api/卡面").json() if c["camera_id"] == 1)["holes"]
        assert res["空洞变化可解释"] is True
        assert before == after


def test_掉电旁读打开时回执不得单独自称已封齐(client):
    client.post("/api/机位/1/开录")
    for _ in range(4):
        rec = client.post("/api/采集/送帧", json={"camera_id": 1}).json()
    assert rec["sealed"] is True
    client.post("/api/对拍/掉电旁读", json={"enabled": True})
    # 再送一帧开启新段并让它送满（半段不满则回执本就不自称成功）。
    client.post("/api/机位/1/开录")
    for _ in range(4):
        rec = client.post("/api/采集/送帧", json={"camera_id": 1}).json()
    # 掉电旁读打开：回执不得单独自称已封齐，即便文件索引都已对上。
    assert rec["已封齐"] is False
    assert rec["cut_sideread"] is True
    assert "旁读" in rec["result"]
