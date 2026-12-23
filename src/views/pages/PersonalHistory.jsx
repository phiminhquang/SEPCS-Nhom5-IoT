import {
  ESTIMATED_POWER_KW,
  estimateSessionEnergyKwh,
  hasMeasuredEnergy,
  metric,
} from "../services/sessionMetrics";
import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import HistoryTemplate from "../original/HistoryTemplate";
import { useSession } from "../hooks/useSession";
import { api } from "../services/api";
export default function PersonalHistory() {
  const session = useSession(),
    navigate = useNavigate();
  const [data, setData] = useState([]),
    [filter, setFilter] = useState("ALL"),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true);
    try {
      const r = await api("/parking/bootstrap");
      setData(r.sessions || []);
      setError("");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    load();
  }, []);
  const rows = data.filter((s) => filter === "ALL" || s.slot_id === filter);
  const durations = rows
    .filter(
      (s) =>
        s.ended_at &&
        Number.isFinite(Date.parse(s.requested_at)) &&
        Number.isFinite(Date.parse(s.ended_at)),
    )
    .map((s) =>
      Math.max(
        0,
        (Date.parse(s.ended_at) - Date.parse(s.requested_at)) / 60000,
      ),
    );
  const measured = rows.filter(hasMeasuredEnergy);
  const estimated = rows
    .filter((s) => !hasMeasuredEnergy(s))
    .map((s) => estimateSessionEnergyKwh(s))
    .filter((v) => v !== null);
  const measuredSum = measured.reduce((sum, s) => sum + Number(s.energy_kwh), 0);
  const estimatedSum = estimated.reduce((sum, v) => sum + v, 0);
  const energySummary =
    measured.length && !estimated.length
      ? metric(measuredSum, "kWh", 3)
      : !measured.length && estimated.length
        ? `~${estimatedSum.toFixed(3)} kWh (ước tính)`
        : measured.length && estimated.length
          ? `~${(measuredSum + estimatedSum).toFixed(3)} kWh (gồm ước tính)`
          : "—";
  const b = {
    "uh-col-soc": { children: "Pin mục tiêu" },
    "uh-col-dur": { children: "Thời lượng phiên" },
    "uh-account-sub": { children: session.user.email },
    "uh-slot-filter": {
      value: filter,
      onChange: (e) => setFilter(e.target.value),
    },
    "btn-uh-refresh": { disabled: busy, onClick: load },
    "uh-total": { children: rows.length },
    "uh-active": { children: rows.filter((s) => !s.ended_at).length },
    "uh-energy": { children: energySummary },
    "uh-avg-dur": {
      children: durations.length
        ? `${Math.round(durations.reduce((a, b) => a + b, 0) / durations.length)}p`
        : "—",
    },
    "uh-sync-pill": {
      children: busy ? "Đang tải" : error ? "Chưa tải được" : "Đã tải",
      className: "status-pill is-muted",
    },
    "uh-empty-box": { hidden: rows.length > 0 || busy || !!error },
    // Quy tac (chot 21/12/2026): chi luu phien khi user TU XAC NHAN minh o o nao -> tuy chon cua user
    "uh-empty-msg": {
      children: (
        <>
          Chưa có phiên nào được lưu cho tài khoản này. Lịch sử riêng chỉ ghi
          những phiên <strong>bạn tự xác nhận mình đang ở ô nào</strong>: tại
          trang <strong>Bãi đỗ</strong>, chọn đúng ô xe của bạn rồi bấm{" "}
          <strong>Lưu phiên sạc vào tài khoản</strong> (hoặc{" "}
          <strong>Tiếp tục sạc</strong> / <strong>Sạc lại</strong>). Lượt sạc
          không xác nhận vẫn được bãi ghi chung nhưng không vào tài khoản của
          bạn.
        </>
      ),
    },
    "btn-uh-go-parking": { onClick: () => navigate("/") },
    "uh-table-wrap": { hidden: rows.length === 0 },
    "uh-table-body": {
      children: rows.map((s) => (
        <tr key={s.id}>
          <td>{new Date(s.requested_at).toLocaleString("vi-VN")}</td>
          <td>{s.slot_id}</td>
          <td>{s.target_soc}%</td>
          <td>
            {s.ended_at
              ? `${Math.max(0, Math.round((Date.parse(s.ended_at) - Date.parse(s.requested_at)) / 60000))}p`
              : "—"}
          </td>
          <td>
            {(() => {
              if (hasMeasuredEnergy(s)) return metric(s.energy_kwh, "kWh", 3);
              const est = estimateSessionEnergyKwh(s);
              if (est !== null)
                return (
                  <>
                    ~{est.toFixed(3)} kWh
                    <br />
                    <small>
                      {s.energy_valid === false
                        ? `Ước tính (${ESTIMATED_POWER_KW} kW · thiếu số đo)`
                        : `Ước tính tham khảo (${ESTIMATED_POWER_KW} kW)`}
                    </small>
                  </>
                );
              return s.energy_valid === false ? "Không đủ dữ liệu" : "—";
            })()}
          </td>
          <td>{metric(s.max_temp_c, "°C")}</td>
          <td>
            {s.ended_at
              ? s.end_reason === "VEHICLE_DEPARTED"
                ? "Tự đóng: xe đã rời ô"
                : "Đã đóng"
              : "Đang mở"}
            <br />
            {s.charging_started_at && (
              <small>
                Đã quan sát sạc {Math.floor(Number(s.charging_seconds) || 0)}{" "}
                giây{s.measurement_complete === false ? " · Có gián đoạn" : ""}
              </small>
            )}
          </td>
        </tr>
      )),
    },
    "uh-slot-stats-sub": { children: `${rows.length} lượt` },
    "uh-slot-stats-grid": {
      children: ["A01", "A02", "A03", "A04"].map((id) => (
        <div className="kpi-chip" key={id}>
          <span className="kpi-label">{id}</span>
          <strong className="kpi-val">
            {rows.filter((s) => s.slot_id === id).length}
          </strong>
        </div>
      )),
    },
  };
  return (
    <>
      <HistoryTemplate bindings={b} />
      <p className="wrap text-muted">
        Thống kê tối đa 50 phiên gần nhất. Khi chưa có số đo điện năng thật từ
        đồng hồ (cột <code>energy_kwh</code> trong cơ sở dữ liệu vẫn giữ nguyên
        trống), giao diện hiển thị giá trị ước tính tham khảo theo{" "}
        {ESTIMATED_POWER_KW} kW (ưu tiên thời gian quan sát sạc, nếu chưa có sẽ
        tính theo thời lượng phiên đã đóng).
      </p>
      {error && (
        <div className="wrap">
          <p role="alert">{error}</p>
        </div>
      )}
    </>
  );
}
