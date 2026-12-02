import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Power() {
  const [cams, setCams] = useState([]);
  const [cid, setCid] = useState(1);
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  // 「帧」或「索引」：这一拍听哪一侧。空表示这是单独掉电（只认写入中）。
  const [source, setSource] = useState("");
  // 这一拍是否正好是最后一帧送出、掉电打在这台上。
  const [sameTick, setSameTick] = useState(false);
  // 这一拍之后一起刷新的各视图，保证同一次刷新里一起变。
  const [after, setAfter] = useState(null);

  const load = () => api("/掉电").then(setRows).catch((e) => setErr(e.message));
  useEffect(() => {
    api("/机位").then((list) => {
      setCams(list);
      if (list[0]) setCid(list[0].id);
    }).catch((e) => setErr(e.message));
    load();
  }, []);

  const loadAfter = async (cameraId) => {
    const [face, segs, lines, cards] = await Promise.all([
      api(`/环面?camera_id=${cameraId}`),
      api("/片段"),
      api("/索引"),
      api("/卡面"),
    ]);
    setAfter({ face, segs, lines, cards });
  };

  const cut = async () => {
    setErr("");
    try {
      await api("/掉电", {
        method: "POST",
        body: JSON.stringify({
          camera_id: cid,
          source: source || null,
          last_frame_same_tick: sameTick,
        }),
      });
      await Promise.all([load(), loadAfter(cid)]);
    } catch (e) {
      setErr(e.message);
    }
  };

  return (
    <section className="sheet">
      <h2>掉电</h2>
      <div className="form-line">
        <select value={cid} onChange={(e) => setCid(Number(e.target.value))}>
          {cams.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        <label>
          <input
            type="checkbox"
            checked={sameTick}
            onChange={(e) => setSameTick(e.target.checked)}
          />
          与最后一帧同一拍
        </label>
        <select value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">只听写入中</option>
          <option value="帧">听帧</option>
          <option value="索引">听索引</option>
        </select>
        <button onClick={cut}>模拟掉电</button>
      </div>
      {err && <p className="err">{err}</p>}
      <table>
        <thead>
          <tr><th>机位</th><th>片段</th><th>结果</th><th>听</th><th>时间</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.camera_name}</td>
              <td className="mono">{r.segment_id ?? "—"}</td>
              <td>{r.result}</td>
              <td>{r.source ?? "—"}</td>
              <td className="mono">{r.at}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {after && (
        <div className="after-tick">
          <h3>这一拍之后（同一次刷新）</h3>
          <div className="tick-row">
            {after.face.slots.map((s) => (
              <span key={s.slot_no} className={`tag slot-${s.state}`}>
                槽 {s.slot_no} · {s.state}
              </span>
            ))}
          </div>
          {(() => {
            // 这一拍落在哪一段：取刚记下的那条掉电的 segment_id
            const hit = rows.find((r) => r.segment_id && r.camera_id === cid);
            if (!hit) return null;
            const s = after.segs.find((x) => x.id === hit.segment_id);
            const l = after.lines.find((x) => x.segment_id === hit.segment_id);
            if (!s) return null;
            const holes = after.cards.find((c) => c.camera_id === cid)?.holes;
            return (
              <table>
                <thead>
                  <tr><th>圆盘该槽</th><th>片段册文件</th><th>索引页那一行</th><th>卡面空洞数</th></tr>
                </thead>
                <tbody>
                  <tr>
                    <td>
                      <span className={`tag slot-${s.state}`}>
                        槽 {s.slot_no} · {s.state}
                      </span>
                    </td>
                    <td><span className={`tag tag-${s.state}`}>{s.state}</span></td>
                    <td>{l ? <span className={`tag tag-${l.state}`}>{l.state}</span> : "—"}</td>
                    <td className="mono">{holes ?? "—"}</td>
                  </tr>
                </tbody>
              </table>
            );
          })()}
        </div>
      )}
    </section>
  );
}
