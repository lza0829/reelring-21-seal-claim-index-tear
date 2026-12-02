import React, { useEffect, useState } from "react";
import { api } from "../api";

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

  // 回执自称是否成立，只认证据：文件 + 索引行 + 缺口。
  const claimOk = last && last.sealed === true && last.frozen !== true;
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
        <div className="receipt-card">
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
          <table>
            <thead>
              <tr><th>采集回执</th><th>片段册文件状态</th><th>索引同行</th><th>卡面空洞</th></tr>
            </thead>
            <tbody>
              <tr>
                <td>{claimOk ? "送满成功" : (last.frozen ? "冻结：送满未完成" : last.result)}</td>
                <td><span className={`tag tag-${last.state}`}>{last.state}</span></td>
                <td><span className={`tag tag-${last.index_line_state}`}>{last.index_line_state}</span></td>
                <td className="mono">{last.送满缺口 ?? 0}</td>
              </tr>
            </tbody>
          </table>
          {!claimOk && last.result && <p className="receipt-result">{last.result}</p>}
          {last.frozen && (
            <p className="err">封口色还亮着或缺口未结：已冻住“已送满”这句话，送满未完成项见对拍页。</p>
          )}
          {last.cut_sideread && <p className="err">掉电旁读打开：采集回执不得单独自称已封齐。</p>}
        </div>
      )}
    </section>
  );
}
