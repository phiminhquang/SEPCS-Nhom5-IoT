import React, { useEffect, useState } from "react";
import { api, downloadCsv } from "../services/api";
import TemperatureChart from "../components/TemperatureChart";
import { stopReasonLabel } from "../services/stopReason";
const columns = {
  telemetry: [
    ["created_at", "Thời gian"],
    ["slot_id", "Ô đỗ"],
    ["occupancy", "Trạng thái"],
    ["temp_c", "Nhiệt độ (°C)"],
    ["gas_pct", "Khí (%)"],
    ["fan_pct", "Quạt (%)"],
    ["alignment", "Vị trí xe"],
  ],
  sessions: [
    ["started_at", "Bắt đầu"],
    ["ended_at", "Kết thúc"],
    ["slot_id", "Ô đỗ"],
    ["target_soc", "Pin mục tiêu (%)"],
    ["energy_kwh", "Điện năng (kWh)"],
    ["measurement_source", "Nguồn số liệu"],
    ["stop_reason", "Lý do dừng"],
  ],
  safety: [
    ["created_at", "Thời gian"],
    ["slot_id", "Ô đỗ"],
    ["severity", "Mức độ"],
    ["event_type", "Loại cảnh báo"],
    ["message", "Nội dung"],
    ["resolved_at", "Đã xử lý"],
  ],
};
const SLOT_IDS = ["A01", "A02", "A03", "A04"];
// Ma trang thai luu trong database -> chu tieng Viet hien tren bang
const LABELS = {
  alignment: { ALIGNED: "Đỗ đúng", MISALIGNED: "Đỗ lệch vạch", TILTED: "Đỗ chéo", NONE: "—" },
  severity: { INFO: "Thông tin", WARN: "Cảnh báo", WARNING: "Cảnh báo", CRITICAL: "Nghiêm trọng" },
};
function format(key, value, row) {
  if (key === "stop_reason") return stopReasonLabel(value, row);
  if (key === "measurement_source")
    return value === "telemetry"
      ? "Từ thiết bị (chưa gắn đồng hồ điện nên để trống)"
      : "Dữ liệu cũ, có thể là ước tính";
  if (LABELS[key] && value != null && LABELS[key][value]) return LABELS[key][value];
  if (value === null || value === undefined) return "—";
  if (key.endsWith("_at")) return new Date(value).toLocaleString("vi-VN");
  return String(value);
}
export default function History({ kind, title }) {
  const [rows, setRows] = useState([]),
    [total, setTotal] = useState(0),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [slotId, setSlotId] = useState("A01");
  const [slotTotals, setSlotTotals] = useState(null);
  const [draft, setDraft] = useState({ q: "", slotId: "", from: "", to: "" }),
    [query, setQuery] = useState({ limit: 25, offset: 0 });
  const params = new URLSearchParams(
    Object.entries(query).filter(([, value]) => value !== ""),
  );
  const queryString = params.toString();
  useEffect(() => {
    let active = true;
    setBusy(true);
    setError("");
    api("/" + kind + "?" + queryString)
      .then((d) => {
        if (active) {
          setRows(d.data);
          setTotal(d.total);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [kind, queryString]);
  useEffect(() => {
    // Tong so phien theo tung o (chi trang phien sac toan bai): moi o 1 truy van limit=1, lay "total"
    if (kind !== "sessions") return undefined;
    let active = true;
    Promise.all(
      SLOT_IDS.map((id) =>
        api("/sessions?slotId=" + id + "&limit=1")
          .then((d) => [id, d.total, d.data?.[0] || null])
          .catch(() => [id, null, null]),
      ),
    ).then((list) => {
      if (active) setSlotTotals(list);
    });
    return () => {
      active = false;
    };
  }, [kind]);
  function search(e) {
    e.preventDefault();
    setQuery({
      ...draft,
      from: draft.from ? new Date(draft.from + "T00:00:00").toISOString() : "",
      to: draft.to ? new Date(draft.to + "T23:59:59.999").toISOString() : "",
      limit: 25,
      offset: 0,
    });
  }
  async function download() {
    try {
      await downloadCsv(
        "/" + kind + "/export?" + queryString,
        "sepcs-" + kind + ".csv",
      );
    } catch (e) {
      setError(e.message);
    }
  }
  const field = (name, value) => setDraft((d) => ({ ...d, [name]: value }));
  const fields = columns[kind];
  return (
    <>
      <h1>{title}</h1>
      <form className="search-form" onSubmit={search}>
        <label>
          Từ khóa
          <input
            value={draft.q}
            maxLength="100"
            onChange={(e) => field("q", e.target.value)}
          />
        </label>
        <label>
          Ô đỗ
          <select
            value={draft.slotId}
            onChange={(e) => field("slotId", e.target.value)}
          >
            <option value="">Tất cả</option>
            {["A01", "A02", "A03", "A04"].map((id) => (
              <option key={id}>{id}</option>
            ))}
          </select>
        </label>
        <label>
          Từ ngày
          <input
            type="date"
            value={draft.from}
            onChange={(e) => field("from", e.target.value)}
          />
        </label>
        <label>
          Đến ngày
          <input
            type="date"
            value={draft.to}
            onChange={(e) => field("to", e.target.value)}
          />
        </label>
        <button disabled={busy}>Tìm kiếm</button>
      </form>
      <button disabled={busy} onClick={download}>
        Xuất CSV (tối đa 1.000 dòng)
      </button>
      {error && <p role="alert">{error}</p>}
      {kind === "telemetry" && (
        <section className="panel">
          <label>
            Ô đỗ trên biểu đồ
            <select value={slotId} onChange={(e) => setSlotId(e.target.value)}>
              {["A01", "A02", "A03", "A04"].map((id) => (
                <option key={id}>{id}</option>
              ))}
            </select>
          </label>
          <TemperatureChart rows={rows} slotId={slotId} />
        </section>
      )}
      {kind === "sessions" && (
        <>
          <p className="muted">
            Toàn bộ phiên sạc của bãi do Cloud Hub tự ghi mỗi khi một ô hết sạc
            (không phụ thuộc người dùng có lưu phiên hay không).
          </p>
          <div className="panel table" aria-label="Tổng số phiên theo ô">
            <table>
              <thead>
                <tr>
                  <th>Ô đỗ</th>
                  <th>Tổng số phiên</th>
                  <th>Phiên gần nhất</th>
                  <th>Lý do dừng gần nhất</th>
                </tr>
              </thead>
              <tbody id="slot-totals">
                {(slotTotals || SLOT_IDS.map((id) => [id, null, null])).map(([id, n, last]) => (
                  <tr key={id}>
                    <td>{id}</td>
                    <td>{n === null ? (slotTotals ? "—" : "…") : n}</td>
                    <td>{last ? format("started_at", last.started_at) : "—"}</td>
                    <td>{last ? stopReasonLabel(last.stop_reason, last) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <div className="panel table">
        <table>
          <thead>
            <tr>
              {fields.map(([key, label]) => (
                <th key={key}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={row.id ?? i}>
                {fields.map(([key]) => (
                  <td key={key}>{format(key, row[key], row)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {!error && !rows.length && !busy && <p>Chưa có bản ghi.</p>}
      </div>
      <p>
        {total} bản ghi · Trang {Math.floor(query.offset / query.limit) + 1}
      </p>
      <button
        disabled={busy || query.offset === 0}
        onClick={() =>
          setQuery((q) => ({ ...q, offset: Math.max(0, q.offset - q.limit) }))
        }
      >
        Trang trước
      </button>
      <button
        disabled={busy || query.offset + query.limit >= total}
        onClick={() => setQuery((q) => ({ ...q, offset: q.offset + q.limit }))}
      >
        Trang sau
      </button>
    </>
  );
}
