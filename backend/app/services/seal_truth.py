"""RR-21 送满对拍账：以文件状态 + 索引提交证据为唯一口径。

这一层只回答一个问题：一段到底算不算“送满做成”。

判定口径（不容许回执或封口色单独说话）：
  - 文件状态 segments.state == '已封口'
  - 且索引行 index_lines.state == '已提交'
  - 且片段自己的 index_state == '已提交'
三者齐了才算 sealed。缺一条，封口色就亮不住。

送满成功只是一句宣称（claim），必须拿文件状态与索引提交证据来对。
对不上又没有送满缺口挂着，就是“送满错账”：灭封口色、水位退回送满前、
挂一张缺口票。缺口未结期间，环面不得自称已封齐，页面不得再用成功句。

样本留档分账：
  - 差一帧假报送满   SAMPLE_GAP
  - 满段后单独掉电   SAMPLE_FULL_THEN_CUT
  - 送满掉电交错     SAMPLE_INTERLEAVE
  - 偷改索引回挂     SAMPLE_TAMPER
水位格按 (camera_id, slot_no) 分格，不同样本不共用同一格。
"""
from __future__ import annotations

from app.services.common import now_iso, row_dict

GAP_OPEN = "开"
GAP_CLOSED = "结"

SAMPLE_GAP = "差一帧假报送满"
SAMPLE_FULL_THEN_CUT = "满段后单独掉电"
SAMPLE_INTERLEAVE = "送满掉电交错"
SAMPLE_TAMPER = "偷改索引回挂"

CLAIM_SEALED = "sealed"
CLAIM_NOT_KEPT = "not_kept"
CLAIM_NONE = "none"

KIND_FILL = "送满"
KIND_NOT_KEPT = "送满作废"
KIND_TEAR = "送满撕裂"
KIND_TAMPER = "送满回挂"
KIND_CUT_PROBE = "掉电旁读"

SIDEREAD_SETTING = "rr21_cut_sideread"

# 五处可各自打开的旁路开关。任一关掉，只是那一路表面停投真值，
# 不改变库里真值本身。
SURFACES = {
    "采集写口": "rr21_surface_ingest",
    "片段状态旁读": "rr21_surface_segments",
    "索引提交旁读": "rr21_surface_index",
    "环面投影": "rr21_surface_ring",
    "卡面计数": "rr21_surface_card",
}


def surface_enabled(conn, name: str) -> bool:
    from app.services.seal_facade import get_setting

    key = SURFACES.get(name)
    if key is None:
        return False
    return get_setting(conn, key, "1") == "1"


def surface_states(conn) -> dict:
    return {name: surface_enabled(conn, name) for name in SURFACES}


# ---------------------------------------------------------------------------
# 真值：只从库里读，不看任何缓存/装饰
# ---------------------------------------------------------------------------

def latest_index_line(conn, segment_id: int):
    return conn.execute(
        "SELECT * FROM index_lines WHERE segment_id=? ORDER BY id DESC LIMIT 1",
        (segment_id,),
    ).fetchone()


def segment_truth(conn, segment_id: int) -> dict | None:
    seg = conn.execute("SELECT * FROM segments WHERE id=?", (segment_id,)).fetchone()
    if not seg:
        return None
    line = latest_index_line(conn, segment_id)
    file_sealed = seg["state"] == "已封口"
    line_committed = bool(line and line["state"] == "已提交")
    index_committed = bool(seg["index_state"] == "已提交" and line_committed)
    sealed = bool(file_sealed and index_committed)
    return {
        "segment_id": int(seg["id"]),
        "camera_id": int(seg["camera_id"]),
        "slot_no": int(seg["slot_no"]),
        "seq": int(seg["seq"]),
        "frames": int(seg["frames"]),
        "state": seg["state"],
        "index_state": seg["index_state"],
        "sealed_at": seg["sealed_at"],
        "index_line_id": int(line["id"]) if line else None,
        "index_line_state": line["state"] if line else None,
        "file_sealed": file_sealed,
        "line_committed": line_committed,
        "index_committed": index_committed,
        "sealed": sealed,
        "writing": seg["state"] == "写入中",
        "hole": seg["state"] == "空洞",
        # 封口色与索引证据撕开：文件已封口但索引没提交，或反过来。
        "torn": bool(file_sealed != index_committed),
    }


def segment_truth_by_id(conn, segment_id: int) -> dict | None:
    return segment_truth(conn, segment_id)


# ---------------------------------------------------------------------------
# 缺口票
# ---------------------------------------------------------------------------

def open_gaps(conn, camera_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM seal_gaps WHERE camera_id=? AND state='开' ORDER BY id",
        (camera_id,),
    ).fetchall()
    return [row_dict(r) for r in rows]


def has_open_gap(conn, camera_id: int, segment_id: int | None = None) -> bool:
    if segment_id is None:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM seal_gaps WHERE camera_id=? AND state='开'",
            (camera_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM seal_gaps WHERE camera_id=? AND state='开' AND segment_id IS ?",
            (camera_id, segment_id),
        ).fetchone()
    return int(row["n"]) > 0


def open_gap(conn, *, camera_id: int, segment_id, index_line_id, reason: str, sample: str = "") -> int:
    if segment_id is not None:
        existing = conn.execute(
            "SELECT id FROM seal_gaps WHERE camera_id=? AND state='开' AND segment_id IS ?",
            (camera_id, segment_id),
        ).fetchone()
        if existing:
            return int(existing["id"])
    cur = conn.execute(
        "INSERT INTO seal_gaps(camera_id, segment_id, index_line_id, reason, state, sample, opened_at) "
        "VALUES (?,?,?,?, '开', ?, ?)",
        (camera_id, segment_id, index_line_id, reason, sample, now_iso()),
    )
    return int(cur.lastrowid)


def close_gap(conn, gap_id: int, outcome: str) -> dict:
    gap = conn.execute("SELECT * FROM seal_gaps WHERE id=?", (gap_id,)).fetchone()
    if not gap:
        return {"ok": False, "错误": "缺口票不存在"}
    camera_id = int(gap["camera_id"])
    before = card_truth(conn, camera_id)
    conn.execute(
        "UPDATE seal_gaps SET state='结', outcome=?, closed_at=? WHERE id=?",
        (outcome, now_iso(), gap_id),
    )
    after = card_truth(conn, camera_id)
    return {
        "ok": True,
        "gap_id": gap_id,
        "camera_id": camera_id,
        "outcome": outcome,
        "卡面空洞": {"前": before["空洞"], "后": after["空洞"], "变化": after["空洞"] - before["空洞"]},
        "空洞变化可解释": after["空洞"] == before["空洞"],
        "open_gaps": open_gaps(conn, camera_id),
    }


# ---------------------------------------------------------------------------
# 水位：每 (camera, slot) 一格
# ---------------------------------------------------------------------------

def watermark(conn, camera_id: int, slot_no: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM seal_watermarks WHERE camera_id=? AND slot_no=?",
        (camera_id, slot_no),
    ).fetchone()
    return row_dict(row) if row else None


def set_watermark(conn, camera_id: int, slot_no: int, *, frames: int, segment_id, sealed: bool) -> None:
    conn.execute(
        "INSERT INTO seal_watermarks(camera_id, slot_no, frames, segment_id, sealed, updated_at) "
        "VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(camera_id, slot_no) DO UPDATE SET "
        "frames=excluded.frames, segment_id=excluded.segment_id, "
        "sealed=excluded.sealed, updated_at=excluded.updated_at",
        (camera_id, slot_no, int(frames), segment_id, 1 if sealed else 0, now_iso()),
    )


def rollback_watermark(conn, camera_id: int, slot_no: int, *, frames: int, segment_id) -> None:
    """水位退回送满前：帧数回到送满前那一格，封口位熄灭。"""
    set_watermark(conn, camera_id, slot_no, frames=frames, segment_id=segment_id, sealed=False)


# ---------------------------------------------------------------------------
# 送满事件序：与索引旁读同笔可核
# ---------------------------------------------------------------------------

def record_event(
    conn,
    *,
    camera_id: int,
    segment_id,
    index_line_id,
    seq: int,
    kind: str,
    claimed_result: str = "",
    committed: bool = False,
    torn: bool = False,
    frames_before: int = 0,
    sample: str = "",
) -> int:
    cur = conn.execute(
        "INSERT INTO seal_events(camera_id, segment_id, index_line_id, seq, kind, "
        "claimed_result, committed, torn, frames_before, sample, at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            camera_id,
            segment_id,
            index_line_id,
            int(seq),
            kind,
            claimed_result,
            1 if committed else 0,
            1 if torn else 0,
            int(frames_before),
            sample or "",
            now_iso(),
        ),
    )
    return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# 对账核心：宣称 vs 证据
# ---------------------------------------------------------------------------

def reconcile_claim(
    conn,
    *,
    camera_id: int,
    segment_id: int,
    claim: str,
    sample: str = "",
    claimed_result: str = "",
    frames_before: int | None = None,
) -> dict:
    """判定一笔送满宣称。

    claim:
      - CLAIM_SEALED   : 宣称送满成功（“已送满/已封口”）
      - CLAIM_NOT_KEPT : 诚实的不留下（掉电听索引）
      - CLAIM_NONE     : 只旁读，不改判
    """
    truth = segment_truth(conn, segment_id)
    if truth is None:
        return {"ok": False, "verdict": "无此片段", "camera_id": camera_id, "sample": sample}

    cid = int(truth["camera_id"])
    slot = int(truth["slot_no"])
    fb = int(frames_before) if frames_before is not None else max(0, int(truth["frames"]) - 1)

    if claim == CLAIM_SEALED and truth["sealed"]:
        ev = record_event(
            conn,
            camera_id=cid,
            segment_id=segment_id,
            index_line_id=truth["index_line_id"],
            seq=truth["seq"],
            kind=KIND_FILL,
            claimed_result=claimed_result or "送满成功",
            committed=True,
            torn=False,
            frames_before=fb,
            sample=sample,
        )
        set_watermark(conn, cid, slot, frames=truth["frames"], segment_id=segment_id, sealed=True)
        # 之前挂着、如今已经对上的缺口，随这次成功结掉。
        conn.execute(
            "UPDATE seal_gaps SET state='结', outcome='送满成功与文件/索引对上', closed_at=? "
            "WHERE camera_id=? AND state='开' AND segment_id IS ?",
            (now_iso(), cid, segment_id),
        )
        return {
            "ok": True,
            "verdict": "送满成功",
            "event_id": ev,
            "sample": sample,
            "sealed": True,
            "extinguished": False,
            "frozen": False,
            "gap_ids": [],
            "truth": truth,
        }

    if claim == CLAIM_NOT_KEPT:
        ev = record_event(
            conn,
            camera_id=cid,
            segment_id=segment_id,
            index_line_id=truth["index_line_id"],
            seq=truth["seq"],
            kind=KIND_NOT_KEPT,
            claimed_result=claimed_result or "整段不算留下",
            committed=False,
            torn=False,
            frames_before=fb,
            sample=sample,
        )
        return {
            "ok": True,
            "verdict": "整段不算留下",
            "event_id": ev,
            "sample": sample,
            "sealed": False,
            "extinguished": False,
            "frozen": False,
            "gap_ids": [],
            "truth": truth,
        }

    if claim == CLAIM_NONE:
        ev = record_event(
            conn,
            camera_id=cid,
            segment_id=segment_id,
            index_line_id=truth["index_line_id"],
            seq=truth["seq"],
            kind=KIND_CUT_PROBE,
            claimed_result=claimed_result,
            committed=truth["sealed"],
            torn=truth["torn"],
            frames_before=fb,
            sample=sample,
        )
        if truth["torn"]:
            # 旁读发现封口色与索引证据撕开：敢回挂——灭色、退水位、挂缺口。
            if truth["file_sealed"]:
                conn.execute(
                    "UPDATE segments SET state='写入中', index_state='未提交', sealed_at=NULL WHERE id=?",
                    (segment_id,),
                )
            revert = max(0, min(fb, int(truth["frames"])))
            rollback_watermark(conn, cid, slot, frames=revert, segment_id=segment_id)
            gid = open_gap(
                conn,
                camera_id=cid,
                segment_id=segment_id,
                index_line_id=truth["index_line_id"],
                reason="掉电旁读发现封口色与索引提交证据对不上",
                sample=sample,
            )
            fresh = segment_truth(conn, segment_id)
            return {
                "ok": False,
                "verdict": "送满错账",
                "event_id": ev,
                "sample": sample,
                "sealed": False,
                "extinguished": True,
                "frozen": True,
                "gap_ids": [gid],
                "truth": fresh or truth,
            }
        return {
            "ok": truth["sealed"],
            "verdict": "旁读",
            "event_id": ev,
            "sample": sample,
            "sealed": truth["sealed"],
            "extinguished": False,
            "frozen": False,
            "gap_ids": [],
            "truth": truth,
        }

    # 宣称送满成功，但证据对不上：送满错账。
    # 灭掉封口色（若文件侧还亮着），水位退回送满前，挂缺口票。
    if truth["file_sealed"]:
        conn.execute(
            "UPDATE segments SET state='写入中', index_state='未提交', sealed_at=NULL WHERE id=?",
            (segment_id,),
        )
    revert = max(0, min(fb, int(truth["frames"])))
    rollback_watermark(conn, cid, slot, frames=revert, segment_id=segment_id)
    gid = open_gap(
        conn,
        camera_id=cid,
        segment_id=segment_id,
        index_line_id=truth["index_line_id"],
        reason="宣称送满成功，但文件状态与索引提交证据对不上",
        sample=sample,
    )
    ev = record_event(
        conn,
        camera_id=cid,
        segment_id=segment_id,
        index_line_id=truth["index_line_id"],
        seq=truth["seq"],
        kind=KIND_TEAR,
        claimed_result=claimed_result or "送满成功",
        committed=False,
        torn=True,
        frames_before=fb,
        sample=sample,
    )
    fresh = segment_truth(conn, segment_id)
    return {
        "ok": False,
        "verdict": "送满错账",
        "event_id": ev,
        "sample": sample,
        "sealed": False,
        "extinguished": True,
        "frozen": True,
        "gap_ids": [gid],
        "truth": fresh or truth,
    }


# ---------------------------------------------------------------------------
# 环面 / 卡面投影
# ---------------------------------------------------------------------------

def slot_truth(conn, camera_id: int) -> list[dict]:
    card = conn.execute("SELECT * FROM media_cards WHERE camera_id=?", (camera_id,)).fetchone()
    if not card:
        return []
    segs = conn.execute(
        "SELECT * FROM segments WHERE camera_id=? AND state IN ('写入中','已封口','空洞') "
        "ORDER BY id DESC",
        (camera_id,),
    ).fetchall()
    by_slot = {}
    for s in segs:
        by_slot.setdefault(int(s["slot_no"]), int(s["id"]))
    out = []
    for n in range(int(card["slot_count"])):
        sid = by_slot.get(n)
        t = segment_truth(conn, sid) if sid is not None else None
        if t is None:
            out.append({
                "slot_no": n, "state": "空", "index_state": None, "frames": 0,
                "segment_id": None, "seq": None, "sealed": False, "torn": False,
                "封口色": False,
            })
        else:
            out.append({
                "slot_no": n,
                "state": t["state"],
                "index_state": t["index_state"],
                "frames": t["frames"],
                "segment_id": t["segment_id"],
                "seq": t["seq"],
                "index_line_state": t["index_line_state"],
                "sealed": t["sealed"],
                "torn": t["torn"],
                # 封口色只在真正确认时才亮。
                "封口色": t["sealed"],
            })
    return out


def card_truth(conn, camera_id: int) -> dict:
    slots = slot_truth(conn, camera_id)
    sealed = sum(1 for s in slots if s["sealed"])
    writing = sum(1 for s in slots if s["state"] == "写入中")
    holes = sum(1 for s in slots if s["state"] == "空洞")
    torn = [s for s in slots if s["torn"]]
    gaps = open_gaps(conn, camera_id)
    all_settled = all(
        s["state"] in ("空", "已封口") and s["sealed"] is (s["state"] == "已封口")
        for s in slots
    )
    return {
        "camera_id": camera_id,
        "槽数": len(slots),
        "已封口": sealed,
        "在写": writing,
        "空洞": holes,
        "撕裂": len(torn),
        "撕裂槽": torn,
        "送满缺口": len(gaps),
        # 环面/卡面“已封齐”只认证据：没有在写、没有撕裂、没有未结缺口。
        "已封齐": bool(all_settled and not torn and not gaps),
        "slots": slots,
        "open_gaps": gaps,
    }


def cut_sideread_on(conn) -> bool:
    from app.services.seal_facade import get_setting

    return get_setting(conn, SIDEREAD_SETTING, "0") == "1"


# ---------------------------------------------------------------------------
# 采集回执视图：回执不能单独自称已封齐
# ---------------------------------------------------------------------------

def receipt_view(conn, segment_id: int) -> dict:
    truth = segment_truth(conn, segment_id)
    if truth is None:
        return {"ok": False, "错误": "片段不存在"}
    cid = truth["camera_id"]
    gaps = open_gaps(conn, cid)
    seg_gaps = [g for g in gaps if g.get("segment_id") in (None, segment_id)]
    frozen = bool(seg_gaps)
    sideread = cut_sideread_on(conn)
    # “已封齐”只认证据；缺口未结、或掉电旁读打开时，回执不得单独自称已封。
    sealed_claim_ok = bool(truth["sealed"] and not frozen and not sideread)
    result = "送满成功" if sealed_claim_ok else (
        "送满未完成：缺口还挂着，不得自称已封口" if frozen
        else ("掉电旁读打开：回执不得单独自称已封齐" if sideread
              else "写入中，尚未送满")
    )
    return {
        "ok": True,
        "segment_id": segment_id,
        "camera_id": cid,
        "slot_no": truth["slot_no"],
        "seq": truth["seq"],
        "frames": truth["frames"],
        "state": truth["state"],
        "index_state": truth["index_state"],
        "index_line_id": truth["index_line_id"],
        "index_line_state": truth["index_line_state"],
        "sealed": truth["sealed"],
        "torn": truth["torn"],
        "封口色": truth["sealed"],
        "已封齐": sealed_claim_ok,
        "frozen": frozen,
        "送满未完成项": seg_gaps,
        "送满缺口": len(gaps),
        "cut_sideread": sideread,
        "result": result,
        "evidence": {
            "file_state": truth["state"],
            "index_line_state": truth["index_line_state"],
            "index_line_id": truth["index_line_id"],
        },
    }


# ---------------------------------------------------------------------------
# RR-21 审计：成功行可点回仍在写入中的片段 + 未提交索引
# ---------------------------------------------------------------------------

def _event_rows(conn, camera_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM seal_events WHERE camera_id=? ORDER BY id DESC",
        (camera_id,),
    ).fetchall()
    out = []
    for r in rows:
        e = row_dict(r)
        seg = None
        if e.get("segment_id") is not None:
            seg = conn.execute("SELECT * FROM segments WHERE id=?", (e["segment_id"],)).fetchone()
        line = None
        if e.get("index_line_id") is not None:
            line = conn.execute("SELECT * FROM index_lines WHERE id=?", (e["index_line_id"],)).fetchone()
        e["片段文件状态"] = seg["state"] if seg else None
        e["片段帧数"] = seg["frames"] if seg else None
        e["索引行状态"] = line["state"] if line else None
        e["仍停在写入中"] = bool(seg and seg["state"] == "写入中")
        e["索引仍未提交"] = bool(line and line["state"] != "已提交")
        # 成功行仍能点回：event 的 segment_id / index_line_id 始终指向同一笔。
        e["可点回片段"] = e.get("segment_id") if e.get("segment_id") is not None else None
        e["可点回索引行"] = e.get("index_line_id") if e.get("index_line_id") is not None else None
        out.append(e)
    return out


def detect_tears(conn, camera_id: int) -> list[dict]:
    slots = slot_truth(conn, camera_id)
    tears = []
    for s in slots:
        if not s.get("torn"):
            continue
        sid = s["segment_id"]
        truth = segment_truth(conn, sid) if sid else None
        tears.append({
            "segment_id": sid,
            "slot_no": s["slot_no"],
            "环面槽色": s["state"],
            "片段册": truth["state"] if truth else None,
            "索引行": truth["index_line_state"] if truth else None,
            "卡面空洞": truth["hole"] if truth else False,
            "撕裂点": "封口色与索引提交证据不一致",
        })
    # 假成功事件也算撕裂点：成功行挂在仍写入中的片段 / 未提交索引上。
    for e in _event_rows(conn, camera_id):
        if e["torn"] and e["仍停在写入中"]:
            # 同一片段上既可能有“送满”原事件、又可能有“回挂”事件；
            # 对外只报一条撕裂点，避免重复计数。
            if any(t.get("segment_id") == e["segment_id"]
                   and t["撕裂点"] == "送满成功行指向仍写入中片段" for t in tears):
                continue
            tears.append({
                "segment_id": e["segment_id"],
                "slot_no": None,
                "环面槽色": e["片段文件状态"],
                "片段册": e["片段文件状态"],
                "索引行": e["索引行状态"],
                "卡面空洞": False,
                "撕裂点": "送满成功行指向仍写入中片段",
                "event_id": e["id"],
            })
    return tears


def audit(conn, camera_id: int) -> dict:
    return {
        "tag": "rr21",
        "camera_id": camera_id,
        "events": _event_rows(conn, camera_id),
        "tears": detect_tears(conn, camera_id),
        "open_gaps": open_gaps(conn, camera_id),
        "card": card_truth(conn, camera_id),
        "slots": slot_truth(conn, camera_id),
        "cut_sideread": cut_sideread_on(conn),
    }


def rehang_audit(conn, camera_id: int) -> dict:
    """偷改索引回挂：已宣称成功、但索引提交证据被改掉的，一律回挂。

    回挂 = 灭封口色 + 水位退回送满前 + 挂缺口。
    """
    rehung = []
    rows = conn.execute(
        "SELECT * FROM seal_events WHERE camera_id=? AND kind=? AND committed=1 ORDER BY id",
        (camera_id, KIND_FILL),
    ).fetchall()
    for e in rows:
        ev = row_dict(e)
        sid = ev.get("segment_id")
        if sid is None:
            continue
        truth = segment_truth(conn, sid)
        if truth is None:
            continue
        if not truth["sealed"]:
            # 索引被偷改：回挂。
            if truth["file_sealed"]:
                conn.execute(
                    "UPDATE segments SET state='写入中', index_state='未提交', sealed_at=NULL WHERE id=?",
                    (sid,),
                )
            rollback_watermark(conn, camera_id, truth["slot_no"], frames=int(ev["frames_before"]), segment_id=sid)
            gid = open_gap(
                conn,
                camera_id=camera_id,
                segment_id=sid,
                index_line_id=truth["index_line_id"],
                reason="送满成功后索引提交证据被改掉（回挂）",
                sample=SAMPLE_TAMPER,
            )
            conn.execute(
                "UPDATE seal_events SET torn=1, committed=0 WHERE id=?",
                (ev["id"],),
            )
            record_event(
                conn,
                camera_id=camera_id,
                segment_id=sid,
                index_line_id=truth["index_line_id"],
                seq=truth["seq"],
                kind=KIND_TAMPER,
                claimed_result="回挂",
                committed=False,
                torn=True,
                frames_before=int(ev["frames_before"]),
                sample=SAMPLE_TAMPER,
            )
            rehung.append({
                "event_id": ev["id"],
                "segment_id": sid,
                "gap_id": gid,
                "环面槽色": "写入中",
                "片段册": truth["state"],
                "索引行": truth["index_line_state"],
                "卡面空洞": truth["hole"],
            })
        else:
            # 证据仍在：把水位重新钉成已封。
            set_watermark(conn, camera_id, truth["slot_no"], frames=truth["frames"], segment_id=sid, sealed=True)
    return {"ok": not rehung, "回挂": rehung, "数量": len(rehung), "audit": audit(conn, camera_id)}
