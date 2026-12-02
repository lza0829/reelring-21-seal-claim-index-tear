"""五处要能各自打开：采集写口 / 片段状态旁读 / 索引提交旁读 / 环面投影 / 卡面计数。

任一关掉，只停那一路表面投影，不改变库里真值本身。
"""
from __future__ import annotations

import os
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("REELRING_DB", str(tmp_path / "sw.db"))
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


SURFACES = ["采集写口", "片段状态旁读", "索引提交旁读", "环面投影", "卡面计数"]


def test_五处开关各自独立(client):
    states = client.get("/api/对拍/开关").json()["surfaces"]
    assert set(states) == set(SURFACES)
    for name in SURFACES:
        r = client.post("/api/对拍/开关", json={"name": name, "enabled": False}).json()
        assert r["surfaces"][name] is False
        for other in SURFACES:
            if other != name:
                assert r["surfaces"][other] is True
        client.post("/api/对拍/开关", json={"name": name, "enabled": True})
    assert all(client.get("/api/对拍/开关").json()["surfaces"].values())


def test_关闭采集写口不改变真值(client):
    client.post("/api/机位/1/开录")
    client.post("/api/对拍/开关", json={"name": "采集写口", "enabled": False})
    rec = client.post("/api/采集/送帧", json={"camera_id": 1}).json()
    # 原始回执仍是写入中，不作为成功。
    assert rec["state"] == "写入中"
    # 真值仍可从片段旁读看到。
    segs = client.get("/api/片段").json()
    assert any(s["state"] == "写入中" for s in segs)


def test_关掉卡面计数退回原始计数(client):
    client.post("/api/机位/1/开录")
    for _ in range(4):
        client.post("/api/采集/送帧", json={"camera_id": 1})
    proj = next(c for c in client.get("/api/卡面").json() if c["camera_id"] == 1)
    assert proj["已封齐"] is True
    client.post("/api/对拍/开关", json={"name": "卡面计数", "enabled": False})
    raw = next(c for c in client.get("/api/卡面").json() if c["camera_id"] == 1)
    assert raw["已封齐"] is None
    # 原始计数仍数得出封口数。
    assert raw["sealed"] == proj["sealed"]
