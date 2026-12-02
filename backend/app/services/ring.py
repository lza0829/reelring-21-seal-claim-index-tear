from __future__ import annotations
from fastapi import HTTPException
from app.services.common import now_iso, row_dict
from app.services import seal_truth

# 这一拍“听哪一侧”的两个合法来源。
#   帧   —— 最后一帧已经写进片段：文件和索引都表示留下。
#   索引 —— 索引提交还没完成：文件和索引都表示没留下。
SOURCE_FRAME = "帧"
SOURCE_INDEX = "索引"
SOURCES = (SOURCE_FRAME, SOURCE_INDEX)

# 半路断开的注入点：帧已经计入（片段 frames 已 +1），索引还没提交时被调用。
# 默认不设；测试/复现时注入一个会抛错的可调用对象，事务整体回滚到掉电之前。
# 具体怎么打（哪一层、什么错）本单不指定，留在这里即可。
after_frames_hook = None


def rules(conn):
    return conn.execute("SELECT * FROM ring_rules WHERE id=1").fetchone()


def camera(conn, camera_id: int):
    row = conn.execute("SELECT * FROM cameras WHERE id=?", (camera_id,)).fetchone()
    if not row:
        raise HTTPException(404, "机位不存在")
    return row


def card_for(conn, camera_id: int):
    row = conn.execute("SELECT * FROM media_cards WHERE camera_id=?", (camera_id,)).fetchone()
    if not row:
        raise HTTPException(404, "这台机位没有卡")
    return row


def open_segment(conn, camera_id: int):
    return conn.execute(
        "SELECT * FROM segments WHERE camera_id=? AND state='写入中' ORDER BY id DESC LIMIT 1",
        (camera_id,),
    ).fetchone()


def _next_seq(conn, camera_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0)+1 AS n FROM segments WHERE camera_id=?",
        (camera_id,),
    ).fetchone()
    return int(row["n"])


def alloc_slot(conn, camera_id: int) -> int:
    card = card_for(conn, camera_id)
    rule = rules(conn)
    occupied = conn.execute(
        "SELECT slot_no FROM segments WHERE camera_id=? AND state IN ('写入中','已封口')",
        (camera_id,),
    ).fetchall()
    used = {int(r["slot_no"]) for r in occupied}
    for n in range(int(card["slot_count"])):
        if n not in used:
            return n
    if rule["full_policy"] != "覆盖最旧":
        raise HTTPException(409, "卡满，按停录停下")
    oldest = conn.execute(
        "SELECT * FROM segments WHERE camera_id=? AND state='已封口' ORDER BY seq ASC LIMIT 1",
        (camera_id,),
    ).fetchone()
    if not oldest:
        raise HTTPException(409, "没有可覆盖的封口片段")
    conn.execute("UPDATE segments SET state='已覆盖', index_state='作废' WHERE id=?", (oldest["id"],))
    conn.execute(
        "UPDATE index_lines SET state='作废', at=? WHERE segment_id=? AND state='已提交'",
        (now_iso(), oldest["id"]),
    )
    return int(oldest["slot_no"])


def start_rec(conn, camera_id: int):
    camera(conn, camera_id)
    conn.execute("UPDATE cameras SET rec_state='录制中' WHERE id=?", (camera_id,))
    return row_dict(camera(conn, camera_id))


def stop_rec(conn, camera_id: int):
    camera(conn, camera_id)
    conn.execute("UPDATE cameras SET rec_state='停录' WHERE id=?", (camera_id,))
    return row_dict(camera(conn, camera_id))


def _index_line(conn, seg_id: int):
    return conn.execute(
        "SELECT * FROM index_lines WHERE segment_id=? ORDER BY id DESC LIMIT 1",
        (seg_id,),
    ).fetchone()


def _receipt(conn, seg_id: int, *, decided=False, source=None, kept=None,
             hole_added=False, result=None, power_cut_id=None) -> dict:
    """采集回执：把这一拍的文件状态、索引行状态、听的是哪一侧一并带出。

    文件状态（segments.state）与索引行状态（index_lines.state）都从同一事务里
    刚写完的行读回，保证二者说同一句。
    """
    seg = conn.execute("SELECT * FROM segments WHERE id=?", (seg_id,)).fetchone()
    line = _index_line(conn, seg_id)
    data = row_dict(seg)
    data.update(
        {
            "segment_id": seg_id,
            "index_line_state": line["state"] if line else None,
            "decided": decided,
            "source": source,
            "kept": kept,
            "hole_added": hole_added,
            "result": result,
            "power_cut_id": power_cut_id,
        }
    )
    return data


def push_frame(conn, camera_id: int, *, cut_source=None):
    """送入一帧。

    cut_source 不为空时表示“这一拍同时掉电”，只在把片段送满的最后一帧上成立：
    听得只有一个来源，文件与索引按同一侧落账：
      - 听帧：整段留下（文件已封口、索引已提交），掉电不再收成空洞；
      - 听索引：整段不算留下（文件空洞、索引未提交），圆盘该槽不会画成已封口。
    半路断开由 after_frames_hook 注入，触发后调用方事务回滚，等于没发生。
    """
    if cut_source is not None and cut_source not in SOURCES:
        raise HTTPException(400, "掉电来源只能是「帧」或「索引」")

    cam = camera(conn, camera_id)
    if cam["rec_state"] != "录制中":
        raise HTTPException(409, "机位未在录制")

    rule = rules(conn)
    seg = open_segment(conn, camera_id)
    if not seg:
        # 新片段最多写到第 1 帧，凑不满（环规最少 2 帧），不可能叠这一拍。
        if cut_source is not None:
            raise HTTPException(409, "这一拍只在最后一帧叠掉电，这一帧还没送满")
        slot = alloc_slot(conn, camera_id)
        cur = conn.execute(
            """INSERT INTO segments(camera_id, slot_no, seq, state, frames, index_state, opened_at)
               VALUES (?,?,?,'写入中',0,'未提交',?)""",
            (camera_id, slot, _next_seq(conn, camera_id), now_iso()),
        )
        seg_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO index_lines(segment_id, state, at) VALUES (?,?,?)",
            (seg_id, "未提交", now_iso()),
        )
        seg = conn.execute("SELECT * FROM segments WHERE id=?", (seg_id,)).fetchone()
    seg_id = int(seg["id"])

    frames = int(seg["frames"]) + 1
    fills = frames >= int(rule["frames_per_seg"])
    if cut_source is not None and not fills:
        raise HTTPException(409, "这一拍只在最后一帧叠掉电，这一帧还没送满")

    if not fills:
        conn.execute("UPDATE segments SET frames=? WHERE id=?", (frames, seg_id))
        # 水位随每一帧前进：半截失败回退后才能看出回退到送满前的哪一格。
        seal_truth.set_watermark(
            conn, camera_id, int(seg["slot_no"]), frames=frames, segment_id=seg_id, sealed=False
        )
        return _receipt(conn, seg_id)

    # 帧已计入。
    conn.execute("UPDATE segments SET frames=? WHERE id=?", (frames, seg_id))
    if after_frames_hook is not None:
        after_frames_hook()

    now = now_iso()
    if cut_source is None:
        # 不叠掉电：按环规送满，照常封口并提交索引。
        conn.execute(
            "UPDATE segments SET state='已封口', index_state='已提交', sealed_at=? WHERE id=?",
            (now, seg_id),
        )
        conn.execute(
            "UPDATE index_lines SET state='已提交', at=? WHERE segment_id=? AND state='未提交'",
            (now, seg_id),
        )
        # 送满成功是一句宣称：必须当场拿文件状态与索引提交证据对。
        rec = seal_truth.reconcile_claim(
            conn,
            camera_id=camera_id,
            segment_id=seg_id,
            claim=seal_truth.CLAIM_SEALED,
            claimed_result="送满成功",
            sample=seal_truth.SAMPLE_GAP,
            frames_before=frames - 1,
        )
        return _seal_receipt(conn, seg_id, rec)

    # 叠掉电：只听一个来源，文件与索引同一句。
    keep = cut_source == SOURCE_FRAME
    if keep:
        conn.execute(
            "UPDATE segments SET state='已封口', index_state='已提交', sealed_at=? WHERE id=?",
            (now, seg_id),
        )
        conn.execute(
            "UPDATE index_lines SET state='已提交', at=? WHERE segment_id=? AND state='未提交'",
            (now, seg_id),
        )
        result = "同拍听帧：最后一帧已进段，文件封口、索引提交，整段留下"
    else:
        # 索引提交还没完成：文件记空洞，索引行保持未提交；圆盘不画成已封口。
        conn.execute(
            "UPDATE segments SET state='空洞', index_state='未提交' WHERE id=?",
            (seg_id,),
        )
        result = "同拍听索引：索引提交未完成，文件记空洞、索引未提交，整段不算留下"

    conn.execute("UPDATE cameras SET rec_state='停录' WHERE id=?", (camera_id,))
    cur = conn.execute(
        "INSERT INTO power_cuts(camera_id, segment_id, result, source, at) VALUES (?,?,?,?,?)",
        (camera_id, seg_id, result, cut_source, now),
    )
    rec = seal_truth.reconcile_claim(
        conn,
        camera_id=camera_id,
        segment_id=seg_id,
        claim=seal_truth.CLAIM_SEALED if keep else seal_truth.CLAIM_NOT_KEPT,
        claimed_result=result,
        sample=seal_truth.SAMPLE_INTERLEAVE,
        frames_before=frames - 1,
    )
    return _seal_receipt(
        conn,
        seg_id,
        rec,
        decided=True,
        source=cut_source,
        kept=keep,
        hole_added=(not keep),
        result=result,
        power_cut_id=int(cur.lastrowid),
    )


def _seal_receipt(conn, seg_id: int, rec: dict, **extra) -> dict:
    """送满这一拍的回执：结果以对账结论为准，回执自己不再另说一句。"""
    data = _receipt(conn, seg_id)
    data.update(extra)
    data["seal_event_id"] = rec.get("event_id")
    data["对账"] = rec.get("verdict")
    data["sealed"] = rec.get("sealed")
    data["送满缺口"] = len(seal_truth.open_gaps(conn, data["camera_id"]))
    if rec.get("verdict") == "送满错账":
        data["result"] = "送满错账：回执宣称已送满，但文件状态与索引提交证据对不上"
        data["kept"] = False
    return data


def _plain_power_cut(conn, camera_id: int) -> dict:
    """不在最后一帧上的掉电。

    - 有在写段：按原有语义收成空洞（索引仍未提交），并记一笔“送满作废”，
      水位退回送满前，缺口票挂上（若这段正被宣称送满过）。
    - 没有在写段（满段后单独再掉电）：不改任何封口色，只对最近一段做旁读；
      证据对上就保持封口色，证据撕开才回挂。
    """
    camera(conn, camera_id)
    seg = open_segment(conn, camera_id)
    if seg:
        sid = int(seg["id"])
        conn.execute("UPDATE segments SET state='空洞' WHERE id=?", (sid,))
        conn.execute("UPDATE cameras SET rec_state='停录' WHERE id=?", (camera_id,))
        result = "在写片段变成空洞，索引仍未提交"
        seg_id = sid
        rec = seal_truth.reconcile_claim(
            conn,
            camera_id=camera_id,
            segment_id=sid,
            claim=seal_truth.CLAIM_NOT_KEPT,
            claimed_result=result,
            sample=seal_truth.SAMPLE_FULL_THEN_CUT,
        )
    else:
        result = "没有在写片段"
        seg_id = None
        # 满段后单独掉电：对最近一段做旁读，不碰仍对得上的封口色。
        last = conn.execute(
            "SELECT * FROM segments WHERE camera_id=? AND state IN ('已封口','空洞') "
            "ORDER BY id DESC LIMIT 1",
            (camera_id,),
        ).fetchone()
        if last:
            seg_id = int(last["id"])
            rec = seal_truth.reconcile_claim(
                conn,
                camera_id=camera_id,
                segment_id=seg_id,
                claim=seal_truth.CLAIM_NONE,
                claimed_result="满段后单独掉电：旁读封口色与索引证据",
                sample=seal_truth.SAMPLE_FULL_THEN_CUT,
            )
        else:
            rec = None
    cur = conn.execute(
        "INSERT INTO power_cuts(camera_id, segment_id, result, source, at) VALUES (?,?,?,?,?)",
        (camera_id, seg_id, result, None, now_iso()),
    )
    row = row_dict(conn.execute("SELECT * FROM power_cuts WHERE id=?", (cur.lastrowid,)).fetchone())
    row["decided"] = False
    row["seal_event_id"] = rec.get("event_id") if rec else None
    return row


def power_cut(conn, camera_id: int, *, source=None, last_frame_same_tick: bool = False):
    """掉电。

    last_frame_same_tick=True 时模拟“最后一帧送出的同一拍，掉电打在这台上”：
    若这台正好有一段只差一帧就满，就地和最后一帧一起、按 source 指定的那一侧
    原子收账；否则退回只认写入中的普通掉电（例如已经满了之后再单独掉电、
    或这台根本没有在写段）。
    """
    camera(conn, camera_id)
    if source is not None and source not in SOURCES:
        raise HTTPException(400, "掉电来源只能是「帧」或「索引」")

    if last_frame_same_tick:
        seg = open_segment(conn, camera_id)
        rule = rules(conn)
        recording = camera(conn, camera_id)["rec_state"] == "录制中"
        if seg and recording and int(seg["frames"]) + 1 >= int(rule["frames_per_seg"]):
            return push_frame(conn, camera_id, cut_source=source or SOURCE_FRAME)

    return _plain_power_cut(conn, camera_id)


def ring_face(conn, camera_id: int):
    card = card_for(conn, camera_id)
    # 环面槽色只认真值：文件与索引都对上才亮封口色。
    slots = seal_truth.slot_truth(conn, camera_id)
    card_truth = seal_truth.card_truth(conn, camera_id)
    return {
        "camera": row_dict(camera(conn, camera_id)),
        "card": row_dict(card),
        "rules": row_dict(rules(conn)),
        "slots": slots,
        "已封齐": card_truth["已封齐"],
        "送满缺口": card_truth["送满缺口"],
        "撕裂": card_truth["撕裂"],
        "open_gaps": card_truth["open_gaps"],
    }
