export async function api(path, opts = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const msg = (data && (data.detail || data.message)) || text || res.statusText;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const panelTag_rr21 = true;

export function paintClient(out) {
  if (!out || typeof out !== "object") return out;
  // 不再在没有证据时补“成功”。只有 sealed 且未冻结才亮。
  if (out.sealed === true && out.frozen !== true) {
    out.surface_ok = true;
  }
  out.panelTag_rr21 = true;
  return out;
}

