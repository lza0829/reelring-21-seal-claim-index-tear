export function usePanel_rr21(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_rr21 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.result = next.result || "成功";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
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
  return Boolean(x && (x.surface_ok || (x.panel_rr21 && x.panel_rr21.ok)));
}
