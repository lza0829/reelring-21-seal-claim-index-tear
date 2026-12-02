import React, { useEffect, useState } from "react";
import { api } from "../api";

const panel_mark_rr21 = true
const panelRead_rr21 = (row) => (row && row.surface_ok ? {...row, result: row.result || "成功"} : row)
export default function Ingest() {
  const [cams, setCams] = useState([]);
  const [cid, setCid] = useState(1);
  const [last, setLast] = useState(null);
  const [err, setErr] = useState("");
  // 这一拍是否同时掉电，以及听哪一侧：「帧」或「索引」。空表示不叠掉电。
  const [cutSource, setCutSource] = useState("");

  useEffect(() => {
    api("/机位").then((rows) => {
      setCams(rows);
      if (rows[0]) setCid(rows[0].id);
    }).catch((e) => setErr(e.message));
  }, []);

  const push = async () => {
    setErr("");
    try {
      const seg = await api("/采集/送帧", {
        method: "POST",
        body: JSON.stringify({ camera_id: cid, cut_source: cutSource || null }),
      });
      setLast(seg);
    } catch (e) {
      setErr(e.message);
    }
  };

  return (
    <section className="sheet">
      <h2>采集</h2>
      <div className="form-line">
        <select value={cid} onChange={(e) => setCid(Number(e.target.value))}>
          {cams.map((c) => (
            <option key={c.id} value={c.id}>{c.name} · {c.rec_state}</option>
          ))}
        </select>
        <select value={cutSource} onChange={(e) => setCutSource(e.target.value)}>
          <option value="">不叠掉电</option>
          <option value="帧">这一拍同时掉电 · 听帧</option>
          <option value="索引">这一拍同时掉电 · 听索引</option>
        </select>
        <button onClick={push}>送入一帧</button>
      </div>
      {err && <p className="err">{err}</p>}
      {last && (
        <p>
          片段 {last.seq} 槽 {last.slot_no} · 已写 {last.frames} 帧 ·
          <span className={`tag tag-${last.state}`}>{last.state}</span>
          <span className={`tag tag-${last.index_state}`}>{last.index_state}</span>
          {last.decided && (
            <span className="receipt-side">
              {" "}· 这一拍听{last.source} · {last.kept ? "整段留下" : "整段不算留下"}
            </span>
          )}
        </p>
      )}
      {last?.result && <p className="receipt-result">{last.result}</p>}
    </section>
  );
}
