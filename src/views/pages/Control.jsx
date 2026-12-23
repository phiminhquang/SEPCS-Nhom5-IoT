import { cameraLabel, isTripped, reasonLabel, tripLabel } from "../services/safety";
import React, { useState } from "react";
import ControlTemplate from "../original/ControlTemplate";
import { useDeviceState } from "../hooks/useDeviceState";
import { api } from "../services/api";

const SLOT_IDS = ["A01", "A02", "A03", "A04"];
const FAN_LABELS = { 0: "Tắt", 80: "Cảnh báo", 100: "Mạnh" };
const SAFE_WAIT_MS = 15000; // Firmware SAFE_STABLE_MS: on dinh an toan 15s moi cho xac nhan

// Trang thai Nguon sac tong (relay D22) suy ra tu telemetry ESP32
function relayView(online, p, a) {
  if (!online || !p) return { key: "offline", tone: "off", label: "—" };
  if (p.latched === true || p.state === "TRIPPED")
    return { key: "trip", tone: "red", label: "Dừng khẩn cấp" };
  if (p.state === "STOPPED")
    return { key: "stopped", tone: "yellow", label: "Đã dừng, chờ bật lại" };
  if (a?.relayMode === "OFF")
    return { key: "manual-off", tone: "grey", label: "Đã tắt tay" };
  if (a?.relay === "ON")
    return { key: "on", tone: "green", label: a?.relayMode === "ON" ? "Đang cấp điện (bật tay)" : "Đang cấp điện" };
  const slots = Array.isArray(p.slots) ? p.slots : [];
  const locked = slots.filter((s) => s.locked || s.tempFault).length;
  if (p.state === "FAULT" && slots.length === 4 && locked === 4)
    return { key: "fault", tone: "orange", label: "Khóa do lỗi cảm biến" };
  return { key: "idle", tone: "grey", label: "Chờ xe" };
}

// Nut tron xoay: dua khoi dieu khien ve trang thai mac dinh truoc khi thao tac tay
function ResetButton({ label, onClick, disabled, title }) {
  return (
    <button
      type="button"
      className="ctrl-reset"
      aria-label={label}
      title={title || label}
      disabled={disabled}
      onClick={onClick}
    >
      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
        <path
          d="M19.5 9A8 8 0 0 0 5.2 7.2M4.5 15a8 8 0 0 0 14.3 1.8"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.4"
          strokeLinecap="round"
        />
        <path d="M3.2 3.6 4.6 8.8 9.6 7.2Z" fill="currentColor" />
        <path d="M20.8 20.4 19.4 15.2 14.4 16.8Z" fill="currentColor" />
      </svg>
    </button>
  );
}

export default function Control() {
  const device = useDeviceState(),
    p = device.payload,
    a = p?.actuators;
  const [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const online = device.online;

  // Gui lan luot nhieu lenh (dung cho nut ve mac dinh)
  async function sendAll(bodies, doneText) {
    if (busy || !bodies.length) return;
    setBusy(true);
    let last = "";
    try {
      for (const body of bodies) {
        const result = await api("/control", body);
        last = result.message + " Mã lệnh " + result.commandId;
      }
      setMessage(doneText ? `${doneText} ${last}` : last);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  const send = (body) => sendAll([body]);
  const button = (body) => ({
    disabled: busy || !online,
    onClick: () => send(body),
  });
  const read = (v) => (online ? (v ?? "—") : "—");

  // Trang thai mac dinh: barie tu dong theo Camera, quat tu dong theo nhiet/khi, coi tat, relay van hanh binh thuong
  const rv = relayView(online, p, a);
  const relayStopped = rv.key === "stopped";
  const relayTripped = rv.key === "trip";
  const gateDefault = [{ gateMode: "AUTO" }];
  // Nut ↺ luon gui lenh mac dinh (ke ca khi giao dien tuong da o mac dinh) de ep thiet bi ve dung trang thai
  const fanDefault = [{ fanLevel: -1 }];
  const relayDefault = [
    ...(relayStopped ? [{ action: "arm" }] : []),
    { relayMode: "AUTO" },
  ];
  const relaySel = (v) => online && (a?.relayMode || "AUTO") === v;
  const buzzerDefault = [{ buzzer: "OFF" }];
  const pillarsDefault = SLOT_IDS.filter((id) => {
    const s = p?.slots?.find((x) => x.id === id);
    return s && s.status !== "CHARGING" && s.chargeFull !== true;
  }).map((id) => ({ slotId: id, pillarState: "CHARGING" }));

  const reset = (label, bodies, opts = {}) => (
    <ResetButton
      label={label}
      title={opts.title}
      disabled={busy || !online || opts.disabled}
      onClick={() => sendAll(bodies, "Đã đưa về mặc định.")}
    />
  );
  const title = (text, resetEl) => (
    <>
      <span>{text}</span>
      {resetEl}
    </>
  );

  const fanSel = (v) =>
    online && a?.fanMode === "MANUAL" && Number(a?.fanSet) === v;
  const fanRunLabel = () => {
    if (!(online && a?.fanLevel != null)) return "—";
    const run = FAN_LABELS[a.fanLevel] ?? "Đang chạy";
    if (a?.fanMode === "MANUAL" && Number(a?.fanSet) !== Number(a.fanLevel))
      return `${run} · an toàn ưu tiên`;
    return run;
  };

  // Nut theo tinh huong: binh thuong chi co Dung khan cap; su co -> 2 buoc Xac nhan an toan -> Cap dien lai
  function relayActions() {
    const stopBtn = (extra = "") => (
      <button
        type="button"
        className={`btn btn-danger btn-sm relay-estop ${extra}`}
        {...button({ action: "emergency" })}
      >
        Dừng khẩn cấp
      </button>
    );
    if (rv.key !== "trip" && rv.key !== "stopped")
      return (
        <div className="ctrl-actions relay-actions">
          <div className="relay-mode-row">
            {[["ON", "Bật"], ["OFF", "Tắt"], ["AUTO", "Tự động"]].map(([v, t]) => (
              <button
                key={v}
                type="button"
                className={`btn btn-sm ${relaySel(v) ? "btn-nv" : "btn-outline"}`}
                aria-pressed={relaySel(v)}
                {...button({ relayMode: v })}
              >
                {t}
              </button>
            ))}
          </div>
          {stopBtn("is-full")}
        </div>
      );
    const waitMs = Math.max(0, Number(p?.reset_wait_ms) || 0);
    const safe = p?.safe_for_reset === true || (p?.safe_for_reset === undefined && waitMs === 0);
    const pct = Math.round(100 * (1 - Math.min(waitMs, SAFE_WAIT_MS) / SAFE_WAIT_MS));
    const cause = rv.key === "trip" ? tripLabel(p).replace(/^PCCC · /, "") : "";
    return (
      <div className="relay-steps">
        {rv.key === "trip" && (
          <div className="relay-wait">
            <div className="relay-wait-text">
              <span>{cause ? `Nguyên nhân: ${cause}` : "Đã dừng khẩn cấp"}</span>
              <span className="mono">
                {safe ? "Đã an toàn" : `Chờ an toàn: còn ${Math.ceil(waitMs / 1000)} s`}
              </span>
            </div>
            <div className="relay-wait-bar" aria-hidden="true">
              <span style={{ width: `${safe ? 100 : pct}%` }} />
            </div>
          </div>
        )}
        <div className="ctrl-actions relay-step-row">
          <button
            type="button"
            className={`btn btn-sm relay-step ${rv.key === "trip" ? (safe ? "btn-nv" : "btn-outline") : "btn-outline is-done"}`}
            disabled={busy || !online || rv.key !== "trip" || !safe}
            onClick={() => send({ action: "reset" })}
          >
            {rv.key === "stopped" ? "✓ Đã xác nhận an toàn" : "① Xác nhận an toàn"}
          </button>
          <button
            type="button"
            className={`btn btn-sm relay-step ${rv.key === "stopped" ? "btn-nv" : "btn-outline"}`}
            disabled={busy || !online || rv.key !== "stopped"}
            onClick={() => send({ action: "arm" })}
          >
            ② Cấp điện lại
          </button>
        </div>
        {rv.key === "stopped" && stopBtn("is-full is-ghost")}
      </div>
    );
  }

  const bindings = {
    "fan-auto": { element: null },
    ...Object.fromEntries(
      [0, 80, 100].map((v) => [
        `fan-${v}`,
        {
          ...button({ fanLevel: v }),
          className: `btn btn-sm ${fanSel(v) ? "btn-nv" : "btn-outline"}`,
          "aria-pressed": fanSel(v),
          children: FAN_LABELS[v],
        },
      ]),
    ),
    "ctl-mode-pill": {
      children: online ? "Thiết bị trực tuyến" : "Chưa trực tuyến",
      className: "status-pill is-muted",
    },
    "ctl-prio-badge": { children: read(p?.priorityLevel) },
    "ctl-prio-title": {
      children: read(
        isTripped(p) ? tripLabel(p) : cameraLabel(p) || reasonLabel(p),
      ),
    },
    "ctl-prio-reason": { children: "Theo trạng thái thực tế từ thiết bị" },
    "ctl-global-title": {
      className: "ctrl-title-reset",
      children: title(
        "Điều khiển tổng",
        reset(
          "Đưa barie, relay, quạt và còi về mặc định",
          [...gateDefault, ...relayDefault, ...fanDefault, ...buzzerDefault],
        ),
      ),
    },
    "ctl-gate-title": {
      className: "ctrl-title-reset",
      children: title(
        "Barie cổng · D13",
        reset("Đưa barie về tự động theo Camera", gateDefault),
      ),
    },
    "ctl-relay-title": {
      className: "ctrl-title-reset",
      children: title(
        "Nguồn sạc tổng · D22",
        reset("Đưa nguồn sạc tổng về Tự động", relayDefault, {
          disabled: relayTripped,
          title: relayTripped
            ? "Đang dừng khẩn cấp: bấm ① Xác nhận an toàn rồi ② Cấp điện lại"
            : relayStopped
              ? "Cấp điện lại và về Tự động"
              : "Đưa nguồn sạc tổng về Tự động",
        }),
      ),
    },
    "ctl-fan-title": {
      className: "ctrl-title-reset",
      children: title(
        "Quạt hút · D4",
        reset("Đưa quạt về mặc định (tự theo nhiệt độ và khí)", fanDefault, {
          title: "Đưa quạt về Tự động (theo nhiệt độ và khí)",
        }),
      ),
    },
    "ctl-pillars-title": {
      className: "ctrl-title-reset",
      children: title(
        "Điều khiển từng trụ",
        reset("Cho phép sạc lại tất cả các trụ", pillarsDefault, {
          disabled: pillarsDefault.length === 0,
        }),
      ),
    },
    "ctl-gate-val": { children: read(a?.gate) },
    "ctl-relay-val": {
      className: `ctrl-state relay-state is-${rv.tone}`,
      children: (
        <>
          <span className="relay-dot" aria-hidden="true" />
          {rv.label}
        </>
      ),
    },
    "ctl-relay-actions": { element: relayActions() },
    "ctl-fan-val": { children: fanRunLabel() },
    "ctl-buzzer-title": {
      className: "ctrl-title-reset",
      children: title("Còi báo · D33", reset("Tắt còi, về mặc định", buzzerDefault)),
    },
    "ctl-buzzer-val": { children: read(a?.buzzer) },
    "btn-gate-open": button({ gate: "OPEN" }),
    "btn-gate-close": button({ gate: "CLOSED" }),
    "btn-buzzer-toggle": {
      ...button({ buzzer: a?.buzzer === "ON" ? "OFF" : "ON" }),
      children: a?.buzzer === "ON" ? "Tắt còi" : "Bật còi",
    },
    "ctl-pillars-summary": {
      children: online
        ? `${p?.slots?.filter((s) => s.status === "CHARGING").length ?? 0}/4 trụ đang sạc`
        : "Chờ dữ liệu thiết bị",
    },
    "ctl-pillars-grid": {
      children: SLOT_IDS.map((id) => (
        <div className="nv-panel ctrl-card" key={id}>
          <div className="ctrl-head">
            <h3>{id}</h3>
            <span className="ctrl-state mono">
              {read(p?.slots?.find((s) => s.id === id)?.status)}
            </span>
          </div>
          <div className="ctrl-actions">
            <button
              className="btn btn-nv btn-sm"
              {...button({ slotId: id, pillarState: "CHARGING" })}
            >
              Sạc
            </button>
            <button
              className="btn btn-outline btn-sm"
              {...button({ slotId: id, pillarState: "STOP" })}
            >
              Dừng sạc
            </button>
          </div>
        </div>
      )),
    },
    "ctl-note": {
      children:
        "Lệnh được gửi qua MQTT. Chờ telemetry để xác nhận kết quả thực tế.",
    },
  };
  return (
    <>
      <ControlTemplate bindings={bindings} />
      <div className="wrap">
        <p role="status">{message}</p>
        {device.error && <p role="alert">{device.error}</p>}
      </div>
    </>
  );
}
