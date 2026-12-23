import {
  SAFETY_LIMITS,
  cameraLabel,
  isTripped,
  reasonLabel,
  tripLabel,
} from "../services/safety";
import React, { useState } from "react";
import SafetyTemplate from "../original/SafetyTemplate";
import { useDeviceState } from "../hooks/useDeviceState";
import History from "./History";
import { api, downloadCsv } from "../services/api";
export default function Safety() {
  const device = useDeviceState(),
    p = device.payload,
    a = p?.actuators;
  const [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const read = (v) => (device.online ? (v ?? "—") : "—");
  const gas = read(p?.gas_pct ?? p?.gas ?? p?.gasPct),
    temp = read(p?.temp ?? p?.temperature);
  const gasNum = Number(gas),
    tempNum = Number(temp);
  const gasTone = Number.isFinite(gasNum)
    ? gasNum >= SAFETY_LIMITS.gasDanger
      ? " is-err"
      : gasNum >= SAFETY_LIMITS.gasWarn
        ? " is-warn"
        : ""
    : "";
  const tempTone = Number.isFinite(tempNum)
    ? tempNum >= SAFETY_LIMITS.tempDanger
      ? " is-err"
      : tempNum >= SAFETY_LIMITS.tempWarn
        ? " is-warn"
        : ""
    : "";
  async function send(action) {
    if (busy) return;
    setBusy(true);
    try {
      const r = await api("/control", { action });
      setMessage(r.message);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  const bindings = {
    "saf-state-badge": {
      children: read(p?.state ?? p?.fsmState),
      className: "status-pill is-muted",
    },
    "saf-prio-reason": {
      children: read(
        isTripped(p) ? tripLabel(p) : cameraLabel(p) || reasonLabel(p),
      ),
    },
    "saf-recovery-hint": {
      children: device.online
        ? "Xác nhận trạng thái thiết bị trước khi cấp điện"
        : "Chờ kết nối thiết bị",
    },
    "fsm-strip": {
      children: [
        ["STARTUP", "Khởi động"],
        ["STOPPED", "Đang chờ"],
        ["NORMAL", "An toàn"],
        ["WARNING", "Cảnh báo"],
        ["TRIPPED", "Đã ngắt"],
        ["FAULT", "Lỗi cảm biến"],
      ].map(([id, label]) => (
        <div
          key={id}
          className={
            "fsm-step fsm-neutral" +
            (device.online && (p?.state ?? p?.fsmState) === id
              ? " is-active"
              : "")
          }
        >
          <span className="fsm-vi">{label}</span>
          <span className="fsm-code">{id}</span>
        </div>
      )),
    },
    "prio-strip": {
      children: [
        "PCCC Khẩn",
        "Khóa / Lỗi CB",
        "Cổng duyệt sạc",
        "Giảm tốc T°/Khí",
        "Lệnh thủ công",
        "Bình thường",
      ].map((label, i) => (
        <div
          key={i}
          className={`prio-step is-p${i}${device.online && p?.priorityLevel === `P${i}` ? " is-active" : ""}`}
        >
          <span className="prio-code mono">P{i}</span>
          <span className="prio-name">{label}</span>
        </div>
      )),
    },
    "saf-btn-reset": {
      onClick: () => send("reset"),
      disabled: busy || !device.online,
    },
    "saf-btn-arm": {
      onClick: () => send("arm"),
      disabled: busy || !device.online,
    },
    "saf-charging-count": {
      children: device.online
        ? `${p?.slots?.filter((s) => s.status === "CHARGING").length ?? 0} xe`
        : "—",
    },
    "saf-charging-list": {
      children: device.online
        ? p?.slots
            ?.filter((s) => s.status === "CHARGING")
            .map((s) => (
              <div className="kv-row" key={s.id}>
                <span>{s.id}</span>
                <strong>
                  {s.tempC ?? s.temp_c ?? s.temperature ?? "—"} °C
                </strong>
              </div>
            ))
        : "Chờ dữ liệu thiết bị",
    },
    "saf-gas-val": { children: `Khí ${gas}% · ${temp} °C` },
    "saf-gas-reading": {
      children: `${gas} %`,
      className: "meter-reading mono" + gasTone,
    },
    "saf-temp-reading": {
      children: `${temp} °C`,
      className: "meter-reading mono" + tempTone,
    },
    "saf-gas-bar": {
      className: "gas-meter-fill" + gasTone,
      style: {
        width: Number.isFinite(gasNum)
          ? `${Math.max(0, Math.min(100, gasNum))}%`
          : "0%",
      },
    },
    "saf-temp-bar": {
      className: "gas-meter-fill" + tempTone,
      style: {
        width: Number.isFinite(tempNum)
          ? `${Math.max(0, Math.min(100, tempNum))}%`
          : "0%",
      },
    },
    "saf-sparkline": {
      element: <p className="text-muted">Theo dõi biểu đồ tại Cảm biến.</p>,
    },
    "act-relay": { children: read(a?.relay) },
    "act-load": { children: read(a?.load5v) },
    "act-fan": { children: read(a?.fanLevel) },
    "act-buzzer": { children: read(a?.buzzer) },
    "act-gate": { children: read(a?.gate) },
    "saf-cloud-panel": {
      element: (
        <div className="nv-panel mvc-content">
          <History kind="safety" title="Cảnh báo an toàn" />
        </div>
      ),
    },
    "btn-saf-export-csv": {
      onClick: async () => {
        try {
          await downloadCsv("/safety/export", "sepcs-safety.csv");
        } catch (e) {
          setMessage(e.message);
        }
      },
    },
  };
  return (
    <>
      <SafetyTemplate bindings={bindings} />
      <div className="wrap">
        <p role="status">{message}</p>
      </div>
    </>
  );
}
