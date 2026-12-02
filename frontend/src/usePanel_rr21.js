// RR-21 面板读值：只透传真值，不再给 surface_ok 补“成功”。
export function usePanel_rr21(row) {
  if (!row || typeof row !== "object") return row;
  const next = { ...row };
  // 真值字段优先；回执/面板没有给出成功证据时，保持原样（通常是写入中）。
  if (next.sealed === true && next.frozen !== true) {
    next.surface_ok = true;
  } else if (next.sealed === false || next.frozen === true) {
    next.surface_ok = false;
  }
  next.panelTag = "rr21";
  return next;
}

export function mergePanel_rr21(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_rr21(row));
}

export function panelReady_rr21(row) {
  const x = usePanel_rr21(row);
  return Boolean(x && x.sealed === true && x.frozen !== true && x.已封齐 !== false);
}
