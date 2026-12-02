import React, { useEffect, useState } from "react";
import { api } from "../api";

// RR-21 对拍页：环面槽色、片段册、索引行、卡面空洞并排，
// 翻出封口与索引撕裂点，并能点回仍停在写入中的片段。
export default function Audit() {
  const [cams, setCams] = useState([]);
  const [cid, setCid] = useState(1);
  const [audit, setAudit] = useState(null);
  const [err, setErr] = useState("");

  const load = (cameraId) =>
    api(`/对拍?camera_id=${cameraId}`).then(setAudit).catch((e) => setErr(e.message));

  useEffect(() => {
    api("/机位").then((list) => {
      setCams(list);
      if (list[0]) {
        setCid(list[0].id);
        load(list[0].id);
      }
    }).catch((e) => setErr(e.message));
  }, []);

  const switchCam = (id) => { setCid(id); load(id); };
  const rehang = async () => {
    setErr("");
    try {
      const r = await api(`/对拍/索引回挂?camera_id=${cid}`, { method: "POST" });
      setAudit(r.audit);
    } catch (e) { setErr(e.message); }
  };
  const closeGap = async (gid) => {
    setErr("");
    try {
      await api(`/对拍/缺口/${gid}/结`, { method: "POST", body: JSON.stringify({ outcome: "人工结票" }) });
      load(cid);
    } catch (e) { setErr(e.message); }
  };

  const card = audit?.card;
  return (
    <section className="sheet">
      <h2>对拍 RR-21</h2>
      <div className="form-line">
        <select value={cid} onChange={(e) => switchCam(Number(e.target.value))}>
          {cams.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        <button className="ghost" onClick={rehang}>偷改索引后回挂</button>
        {card && (
          <span>
            已封口 {card.已封口} · 在写 {card.在写} · 空洞 {card.空洞} ·
            送满缺口 {card.送满缺口} · {card.已封齐 ? "已封齐" : "未封齐"}
          </span>
        )}
      </div>
      {err && <p className="err">{err}</p>}

      {audit && (
        <>
          <h3>撕裂点</h3>
          <table>
            <thead>
              <tr><th>片段</th><th>环面槽色</th><th>片段册</th><th>索引行</th><th>卡面空洞</th><th>撕裂点</th></tr>
            </thead>
            <tbody>
              {audit.tears.length === 0 && <tr><td colSpan={6}>无撕裂</td></tr>}
              {audit.tears.map((t, i) => (
                <tr key={i}>
                  <td className="mono">{t.segment_id ?? "—"}</td>
                  <td><span className={`tag tag-${t.环面槽色}`}>{t.环面槽色}</span></td>
                  <td><span className={`tag tag-${t.片段册}`}>{t.片段册}</span></td>
                  <td><span className={`tag tag-${t.索引行}`}>{t.索引行}</span></td>
                  <td className="mono">{t.卡面空洞 ? "是" : "否"}</td>
                  <td>{t.撕裂点}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h3>送满事件序（可点回同一笔片段 / 索引行）</h3>
          <table>
            <thead>
              <tr><th>事件</th><th>片段</th><th>索引行</th><th>类型</th><th>宣称</th><th>仍停在写入中</th><th>索引仍未提交</th></tr>
            </thead>
            <tbody>
              {audit.events.map((e) => (
                <tr key={e.id}>
                  <td className="mono">{e.id}</td>
                  <td className="mono">{e.可点回片段 ?? "—"}</td>
                  <td className="mono">{e.可点回索引行 ?? "—"}</td>
                  <td>{e.kind}</td>
                  <td>{e.claimed_result}</td>
                  <td>{e.仍停在写入中 ? "是" : "否"}</td>
                  <td>{e.索引仍未提交 ? "是" : "否"}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h3>送满缺口票</h3>
          <table>
            <thead>
              <tr><th>票号</th><th>片段</th><th>原因</th><th>样本</th><th></th></tr>
            </thead>
            <tbody>
              {audit.open_gaps.length === 0 && <tr><td colSpan={5}>无未结缺口</td></tr>}
              {audit.open_gaps.map((g) => (
                <tr key={g.id}>
                  <td className="mono">{g.id}</td>
                  <td className="mono">{g.segment_id ?? "—"}</td>
                  <td>{g.reason}</td>
                  <td>{g.sample}</td>
                  <td><button className="ghost" onClick={() => closeGap(g.id)}>结票</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
