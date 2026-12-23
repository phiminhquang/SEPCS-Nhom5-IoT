import React, { useEffect, useRef, useState } from "react";
import { cameraState, stationSafety } from "../services/safety";
import { Link, useLocation } from "react-router-dom";
import ParkingTemplate from "../original/ParkingTemplate";
import { buildEvCarSvg } from "../original/car";
import { api } from "../services/api";
import {
  clearAlignAlert,
  reportAlignmentReject,
  setAlignAlertImage,
  useLiveAlerts,
} from "../services/liveAlerts";
const labels = {
  EMPTY: "Trống",
  PARKED: "Đang đỗ · Chờ cắm dây",
  CHARGING: "Đang tự động sạc",
  CONFIRMING: "Đang nhận xe",
  FAULT: "Khóa PCCC",
};
const ids = ["A01", "A02", "A03", "A04"];
const SELECTED_SLOT_KEY = "sepcs-selected-slot";
function shortSlotCode(id) {
  return String(id || "").replace(/^A0(\d)$/, "A$1");
}
function formatShortSlotList(list) {
  const shorts = list.map(shortSlotCode);
  if (shorts.length <= 1) return shorts[0] || "";
  if (shorts.length === 2) return `${shorts[0]}, ${shorts[1]}`;
  return shorts.join(",");
}
function isSlotMisaligned(s) {
  if (!s || s.status === "CHARGING") return false;
  return Boolean(
    s.alignBlocked === true || ["MISALIGNED", "TILTED"].includes(s.alignment),
  );
}
function chargeCurveReferencePts(targetSoc = 100) {
  const cap = [80, 90, 100].includes(Number(targetSoc)) ? Number(targetSoc) : 100;
  // Soft-start 0 -> 100% PWM (0 -> 3.3V) trong 10s (~0 -> 6% SoC), giu dinh den 70%, giam dan ve cap
  const rampEndSoc = 6;
  const pts = [
    { soc: 0, p: 0 },
    { soc: 1.5, p: 25 },
    { soc: 3, p: 50 },
    { soc: 4.5, p: 75 },
    { soc: rampEndSoc, p: 100 },
    { soc: 70, p: 100 },
  ];
  const span = Math.max(1, cap - 70);
  for (let s = 72; s < cap; s += 2) {
    const t = (s - 70) / span;
    pts.push({ soc: s, p: Math.max(15, 100 - 85 * t) });
  }
  pts.push({ soc: cap, p: 15 });
  pts.push({ soc: cap, p: 0 });
  if (cap < 100) pts.push({ soc: 100, p: 0 });
  return pts;
}
// Du doan theo dung duong cong sac cua ESP32 (computeChargeCurvePwm): ramp 10s, dinh toi 70% SoC,
// > 70% giam tuyen tinh 100 -> 15%, mat/che Camera tran 50%, SoC tang 1.15%/s o 100% PWM.
// Uu tien so ESP32 tu tinh (etaTaperSec / etaFullSec) neu co.
export function predictChargeEta(slot, derate, targetSoc = 100) {
  const cap = [80, 90, 100].includes(Number(slot?.targetSoc))
    ? Number(slot.targetSoc)
    : targetSoc;
  let soc = Number(slot?.soc);
  if (!Number.isFinite(soc)) return null;
  const peak = derate ? 50 : 100;
  const pwr = Number(slot?.chargePower);
  let ramp = Number.isFinite(pwr) && soc <= 70 && pwr < peak ? pwr : 100;
  let taper = null,
    taperSoc = soc,
    full = null;
  for (let t = 0; t < 3600; t++) {
    if (soc >= cap) {
      full = t;
      if (taper === null) [taper, taperSoc] = [t, soc];
      break;
    }
    let curve = 100;
    if (soc > 70 && cap > 70) curve = 100 - 85 * Math.min(1, Math.max(0, (soc - 70) / (cap - 70)));
    let out = Math.round(Math.max(0, Math.min(100, ramp, curve)));
    if (derate && out > 50) out = 50;
    if (taper === null && ramp >= 100 && out < peak) [taper, taperSoc] = [t, soc];
    soc = Math.min(cap, soc + (out / 100) * 1.15);
    ramp = Math.min(100, ramp + 10);
  }
  if (Number.isFinite(Number(slot?.etaTaperSec))) taper = Number(slot.etaTaperSec);
  if (Number.isFinite(Number(slot?.etaFullSec))) full = Number(slot.etaFullSec);
  return { taper, taperSoc: Math.round(taperSoc), full, cap };
}
const fmtSec = (s) =>
  s === null || s >= 0xffff ? "—" : s >= 60 ? `${Math.floor(s / 60)} ph ${s % 60}s` : `${s}s`;
function chargePhaseText(slot, live, targetSoc = 100, camLost = false) {
  if (!live || !slot) return "Chờ dữ liệu thiết bị";
  const cap = [80, 90, 100].includes(Number(slot.targetSoc))
    ? Number(slot.targetSoc)
    : targetSoc;
  if (slot.chargeFull || (Number.isFinite(slot.soc) && slot.soc >= cap))
    return `Đã sạc đầy ${cap}% · Xe rời ô ≥ 5 giây để bắt đầu phiên mới`;
  if (slot.status === "CHARGING") {
    if (camLost) {
      const eta = predictChargeEta(slot, true, targetSoc);
      return eta
        ? `Sạc giảm tải do mất Camera · giảm công suất sau ~${fmtSec(eta.taper)} · đầy mốc ${eta.cap}% sau ~${fmtSec(eta.full)}`
        : "Sạc giảm tải do mất Camera";
    }
    const soc = Number.isFinite(slot.soc) ? slot.soc : null;
    const pwr = Number.isFinite(slot.chargePower) ? slot.chargePower : 100;
    if (soc !== null && soc <= 7 && pwr < 98)
      return `Đang tăng công suất · ${soc}% pin`;
    if (soc !== null && soc <= 70)
      return `Đang sạc tối đa · ${soc}% / ${cap}%`;
    if (soc !== null && soc > 70)
      return `Đang giảm dần công suất · ${soc}% / ${cap}%`;
    return "Đang tự động sạc";
  }
  if (isSlotMisaligned(slot)) return "Tạm ngắt · Xe đỗ chưa đúng vị trí";
  return `Cắm dây sạc để tự động sạc (mốc ${cap}%)`;
}
function PowerCurveChart({
  samples,
  currentSoc,
  currentPower,
  isCharging,
  targetSoc = 100,
}) {
  const cap = [80, 90, 100].includes(Number(targetSoc)) ? Number(targetSoc) : 100;
  const refPts = chargeCurveReferencePts(cap);
  const W = 440,
    H = 92,
    padL = 8,
    padR = 8,
    padT = 10,
    padB = 18;
  const plotW = W - padL - padR,
    plotH = H - padT - padB;
  const xOf = (soc) => padL + (Math.max(0, Math.min(100, soc)) / 100) * plotW;
  const yOf = (pwr) => padT + (1 - Math.max(0, Math.min(100, pwr)) / 100) * plotH;
  const refPath = refPts
    .map(
      (pt, i) => `${i === 0 ? "M" : "L"}${xOf(pt.soc).toFixed(1)},${yOf(pt.p).toFixed(1)}`,
    )
    .join(" ");
  const socPts = samples
    .filter((s) => Number.isFinite(s.soc) && Number.isFinite(s.power))
    .map((s) => ({ soc: s.soc, power: s.power }));
  const hasCur = Number.isFinite(currentSoc) && Number.isFinite(currentPower);
  const livePts =
    socPts.length >= 2
      ? socPts
      : hasCur
        ? [
            ...refPts
              .filter((pt) => pt.soc < currentSoc)
              .map((pt) => ({ soc: pt.soc, power: pt.p })),
            { soc: currentSoc, power: currentPower },
          ]
        : [];
  const liveLine = livePts
    .map((pt, i) => `${i === 0 ? "M" : "L"}${xOf(pt.soc).toFixed(1)},${yOf(pt.power).toFixed(1)}`)
    .join(" ");
  const liveArea =
    livePts.length >= 2
      ? `${liveLine} L${xOf(livePts[livePts.length - 1].soc).toFixed(1)},${yOf(0).toFixed(1)} L${xOf(livePts[0].soc).toFixed(1)},${yOf(0).toFixed(1)} Z`
      : "";
  const x70 = xOf(70);
  const xCap = xOf(cap);
  return (
    <svg
      className="mini-sparkline"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`Biểu đồ công suất sạc, ngừng tại mốc ${cap}%`}
    >
      <defs>
        <linearGradient id="sepcsPwrFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="var(--nv-green)" stopOpacity="0.32" />
          <stop offset="100%" stopColor="var(--nv-green)" stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <line x1={padL} y1={yOf(50)} x2={W - padR} y2={yOf(50)} stroke="currentColor" strokeOpacity="0.12" strokeDasharray="3 4" />
      <line x1={padL} y1={yOf(0)} x2={W - padR} y2={yOf(0)} stroke="currentColor" strokeOpacity="0.18" />
      <line x1={x70} y1={padT} x2={x70} y2={yOf(0)} stroke="#f59e0b" strokeOpacity="0.55" strokeDasharray="3 3" />
      {cap < 100 && (
        <line x1={xCap} y1={padT} x2={xCap} y2={yOf(0)} stroke="#38bdf8" strokeOpacity="0.65" strokeDasharray="2 3" />
      )}
      <path d={refPath} fill="none" stroke="currentColor" strokeOpacity="0.22" strokeWidth="1.4" strokeDasharray="4 4" />
      {liveArea && <path d={liveArea} fill="url(#sepcsPwrFill)" />}
      {liveLine && (
        <path
          d={liveLine}
          fill="none"
          stroke={isCharging ? "var(--nv-green)" : "#64748b"}
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      )}
      {hasCur && (
        <circle
          cx={xOf(currentSoc)}
          cy={yOf(currentPower)}
          r="4"
          fill={isCharging ? "var(--nv-green)" : "#94a3b8"}
          stroke="#0b1120"
          strokeWidth="1.5"
        />
      )}
      <text x={padL} y={H - 4} fontSize="9.5" fill="currentColor" fillOpacity="0.55">0%</text>
      <text x={x70 - 24} y={H - 4} fontSize="9.5" fill="#f59e0b" fillOpacity="0.9">70% giảm</text>
      <text x={Math.min(W - padR - 28, xCap - 14)} y={H - 4} fontSize="9.5" fill={cap < 100 ? "#38bdf8" : "currentColor"} fillOpacity={cap < 100 ? "0.95" : "0.55"}>{cap}%</text>
    </svg>
  );
}
function readStoredSlot(initial) {
  if (ids.includes(initial)) return initial;
  try {
    const saved = sessionStorage.getItem(SELECTED_SLOT_KEY);
    return ids.includes(saved) ? saved : null;
  } catch {
    return null;
  }
}
function Spark({ samples, field, label }) {
  const values = samples.map((s) => s[field]).filter(Number.isFinite);
  if (values.length < 2)
    return (
      <div className="mini-sparkline spark-empty" role="img" aria-label={label}>
        Chờ dữ liệu biểu đồ
      </div>
    );
  const min = Math.min(...values) - 1,
    max = Math.max(...values) + 1;
  return (
    <svg
      className="mini-sparkline"
      viewBox="0 0 440 84"
      role="img"
      aria-label={label}
    >
      <polyline
        fill="none"
        stroke="var(--nv-green)"
        strokeWidth="2"
        points={values
          .map(
            (v, i) =>
              `${(i / (values.length - 1)) * 440},${80 - ((v - min) / (max - min)) * 76}`,
          )
          .join(" ")}
      />
    </svg>
  );
}
export default function StationParking({
  device = { online: false, payload: null },
  data,
  act,
  guestAct,
  confirmedSlot = null,
  onClearConfirmed = null,
  initialSelected = null,
  actionsReady = true,
  busy = null,
  targetSoc = 100,
  setTargetSoc,
  onApplyTargetSoc = null,
  error = "",
  notice = "",
}) {
  const location = useLocation();
  const alerts = useLiveAlerts();
  const fromQrMisaligned = new URLSearchParams(location.search).has("m");
  const [selected, setSelected] = useState(() =>
      fromQrMisaligned ? null : readStoredSlot(initialSelected),
    ),
    [samples, setSamples] = useState([]),
    [pickedMisaligned, setPickedMisaligned] = useState(null),
    [misalignBusy, setMisalignBusy] = useState(false);
  const previous = useRef(null),
    userDismissed = useRef(false),
    retryTimer = useRef(null);
  const p = device.payload,
    slots = p?.slots || [];
  const live = device.online;
  const selectSlot = (nextId) => {
    setSelected(nextId);
    try {
      if (nextId) sessionStorage.setItem(SELECTED_SLOT_KEY, nextId);
      else sessionStorage.removeItem(SELECTED_SLOT_KEY);
    } catch {}
  };
  const misalignedIds = live
    ? ids.filter((id) => isSlotMisaligned(slots.find((x) => x.id === id)))
    : [];
  const misalignedKey = misalignedIds.join(",");
  useEffect(() => {
    if (pickedMisaligned && !misalignedIds.includes(pickedMisaligned)) {
      setPickedMisaligned(null);
    }
  }, [pickedMisaligned, misalignedKey]);
  useEffect(() => {
    return () => {
      if (retryTimer.current) clearTimeout(retryTimer.current);
    };
  }, []);
  async function handlePickMisaligned(id) {
    if (retryTimer.current) {
      clearTimeout(retryTimer.current);
      retryTimer.current = null;
    }
    setPickedMisaligned(id);
    selectSlot(id);
    setMisalignBusy(true);
    const hw = slots.find((x) => x.id === id);
    const fallbackAlign = hw?.alignment === "TILTED" ? "TILTED" : "MISALIGNED";
    const fallbackReason = `Ô ${id} đang ${fallbackAlign === "TILTED" ? "đỗ chéo" : "đỗ lệch vạch"}. Vui lòng di chuyển xe đỗ thẳng đúng lại vị trí giữa vạch sơn — hệ thống sẽ tự động cấp sạc ngay khi đỗ đúng.`;
    try {
      const res = await api("/parking/misaligned-report", { slotId: id });
      const a = res?.alert || {};
      const img = a.imageDataUrl || "";
      reportAlignmentReject(
        id,
        a.alignment || fallbackAlign,
        a.reason || fallbackReason,
        img,
      );
      if (!img) {
        retryTimer.current = setTimeout(() => {
          api("/parking/misaligned-report", { slotId: id })
            .then((r2) => {
              if (r2?.alert?.imageDataUrl)
                setAlignAlertImage(id, r2.alert.imageDataUrl);
            })
            .catch(() => {});
        }, 1200);
      }
    } catch (e) {
      reportAlignmentReject(id, fallbackAlign, e?.message || fallbackReason, "");
    } finally {
      setMisalignBusy(false);
    }
  }
  const mySessionSlotId = data?.slots?.find((m) => m.sessionByMe)?.id || null;
  const activeLockedSlotId = mySessionSlotId || confirmedSlot || null;
  const isClaimedByOther = (id) => {
    const meta = data?.slots?.find((s) => s.id === id);
    return Boolean(
      (meta?.hasSession && !meta?.sessionByMe) ||
        (meta?.reserved && !meta?.reservedByMe),
    );
  };
  const isLockedByOwnChoice = (id) =>
    Boolean(activeLockedSlotId && activeLockedSlotId !== id);
  const isBlocked = (id) => isClaimedByOther(id) || isLockedByOwnChoice(id);
  const isReadyToConfirm = (id) => {
    if (!live || activeLockedSlotId || isClaimedByOther(id)) return false;
    const meta = data?.slots?.find((m) => m.id === id);
    if (meta?.sessionByMe) return false;
    const s = slots.find((x) => x.id === id);
    return Boolean(s && ["PARKED", "CHARGING"].includes(s.status));
  };
  const parkedUnclaimedIds = ids.filter(isReadyToConfirm);
  const parkedUnclaimedKey = parkedUnclaimedIds.join(",");
  const slot = slots.find((s) => s.id === selected),
    own = data?.slots?.find((s) => s.id === selected);
  const selectedBlocked = selected ? isBlocked(selected) : false;
  useEffect(() => {
    if (selectedBlocked && !activeLockedSlotId) selectSlot(null);
  }, [selectedBlocked, activeLockedSlotId]);
  useEffect(() => {
    userDismissed.current = false;
  }, [parkedUnclaimedKey]);
  useEffect(() => {
    if (misalignedIds.length > 0 && !pickedMisaligned && fromQrMisaligned) {
      if (selected) selectSlot(null);
      return;
    }
    if (activeLockedSlotId) {
      if (selected !== activeLockedSlotId) selectSlot(activeLockedSlotId);
      return;
    }
    if (
      !selected &&
      !userDismissed.current &&
      misalignedIds.length === 0 &&
      parkedUnclaimedIds.length === 1
    ) {
      selectSlot(parkedUnclaimedIds[0]);
    }
  }, [
    activeLockedSlotId,
    parkedUnclaimedKey,
    selected,
    misalignedKey,
    pickedMisaligned,
    fromQrMisaligned,
  ]);
  const temp = slot?.tempC ?? slot?.temp_c ?? slot?.temperature;
  const power = slot?.chargePower;
  const soc = slot?.soc;
  const activeTargetSoc =
    live &&
    (slot?.occupied || slot?.status === "CHARGING") &&
    [80, 90, 100].includes(Number(slot?.targetSoc))
      ? Number(slot.targetSoc)
      : act
        ? targetSoc
        : 100;
  const relayOn = live && p?.actuators?.relay === "ON";
  useEffect(() => {
    if (!live || !slot) return;
    if (slot.status === "EMPTY" && !slot.occupied) {
      setSamples((v) => v.filter((s) => s.id !== selected));
      return;
    }
    if (
      previous.current?.payload === p &&
      previous.current?.selected === selected
    )
      return;
    previous.current = { payload: p, selected };
    setSamples((v) =>
      [
        ...v.filter((s) => s.id === selected),
        { id: selected, temp, power, soc },
      ].slice(-120),
    );
  }, [selected, temp, power, soc, p, live]);
  useEffect(() => {
    if (selected)
      document
        .querySelector(`#bays-grid [aria-label^="Ô ${selected}"]`)
        ?.scrollIntoView({
          block: "nearest",
          inline: "center",
          behavior: "smooth",
        });
  }, [selected]);
  const move = (step) => {
    const start = Math.max(0, ids.indexOf(selected));
    for (let offset = 1; offset <= ids.length; offset++) {
      const candidate = ids[(start + step * offset + ids.length * 4) % 4];
      if (!isBlocked(candidate)) {
        selectSlot(candidate);
        return;
      }
    }
  };
  const free = live
    ? slots.filter((s) => {
        const meta = data?.slots?.find((m) => m.id === s.id);
        return s.status === "EMPTY" && !meta?.hasSession && !meta?.reserved;
      }).length
    : "—";
  function actions() {
    if (selectedBlocked)
      return (
        <p className="text-muted btn-span-2">
          {selected && isClaimedByOther(selected)
            ? "Ô đỗ đang được tài khoản khác sử dụng."
            : `Bạn đang xác nhận ô ${activeLockedSlotId}.`}
        </p>
      );
    const disabled = busy !== null || !actionsReady;
    const isCharging = slot?.status === "CHARGING";
    const isFull = Boolean(
      slot?.chargeFull ||
        (Number.isFinite(slot?.soc) && slot.soc >= activeTargetSoc),
    );
    const isBadAlign = Boolean(live && isSlotMisaligned(slot));
    if (isBadAlign) {
      return (
        <>
          <button
            type="button"
            className="btn btn-nv"
            disabled={misalignBusy}
            onClick={() => handlePickMisaligned(selected)}
          >
            {misalignBusy
              ? "Đang lấy ảnh camera…"
              : "Gửi yêu cầu đỗ lại & xem ảnh"}
          </button>
          {pickedMisaligned === selected && (
            <button
              type="button"
              className="btn btn-outline"
              onClick={() => {
                setPickedMisaligned(null);
                clearAlignAlert();
              }}
            >
              Chọn lại ô khác
            </button>
          )}
          <p className="text-muted btn-span-2">
            Xe đang đỗ chưa đúng vị trí. Sau khi đỗ thẳng giữa vạch, hệ thống sẽ
            tự động bật relay và sạc.
          </p>
        </>
      );
    }
    if (!act)
      return (
        <>
          {guestAct && (isCharging || slot?.status === "PARKED") && (
            <button
              type="button"
              className={isCharging ? "btn btn-outline" : "btn btn-nv"}
              disabled={disabled || !live}
              onClick={() =>
                guestAct(
                  isCharging ? "stop-charge" : "start-session",
                  selected,
                )
              }
            >
              {busy === selected
                ? "Đang gửi lệnh…"
                : isCharging
                  ? "Tạm dừng sạc"
                  : isFull
                    ? "Sạc lại"
                    : "Tiếp tục sạc"}
            </button>
          )}
          {confirmedSlot === selected && !isCharging && onClearConfirmed && (
            <button
              type="button"
              className="btn btn-outline"
              disabled={disabled}
              onClick={onClearConfirmed}
            >
              Đổi ô khác
            </button>
          )}
          <Link
            to="/login"
            state={{ from: "/parking", slotId: selected }}
            className="btn btn-outline"
          >
            Đăng nhập để lưu lịch sử
          </Link>
          <p className="text-muted btn-span-2">
            Xe đỗ đúng vị trí và cắm dây sẽ tự động sạc đến 100%. Đăng nhập để
            chọn mốc 80% / 90% / 100%.
          </p>
        </>
      );
    return (
      <>
        {!own?.hasSession && (isCharging || slot?.status === "PARKED") && (
          <button
            type="button"
            className={isCharging ? "btn btn-outline" : "btn btn-nv"}
            disabled={disabled || !live}
            onClick={() => act("start-session", selected)}
          >
            {isCharging
              ? "Lưu phiên sạc vào tài khoản"
              : isFull
                ? "Sạc lại"
                : "Tiếp tục sạc"}
          </button>
        )}
        {own?.sessionByMe && (
          <>
            <button
              type="button"
              className="btn btn-outline"
              disabled={disabled || !live}
              onClick={() => act("stop-charge", selected)}
            >
              Tạm dừng sạc
            </button>
            <button
              type="button"
              className="btn btn-outline"
              disabled={disabled || !live}
              onClick={() => act("finish-session", selected)}
            >
              Kết thúc sau khi xe rời ô
            </button>
          </>
        )}
      </>
    );
  }
  const b = {
    "pk-free": { children: `${free}/4` },
    "pk-chg": {
      children: live
        ? slots.filter((s) => s.status === "CHARGING").length
        : "—",
    },
    "pk-fan": {
      children:
        live && (p?.actuators?.fanLevel ?? p?.fanPct) != null
          ? `${p.actuators?.fanLevel ?? p.fanPct}%`
          : live && p?.fanLevel != null
            ? `${p.fanLevel}%`
            : "—",
    },
    "pk-gas": {
      children:
        live && (p?.gas_pct ?? p?.gasPct ?? p?.gas) != null
          ? `${p.gas_pct ?? p.gasPct ?? p.gas}%`
          : "—",
    },
    // Trang thai tram: chi theo nguong an toan (nhiet, khi, PCCC), giong trang Gioi thieu
    "pk-status": (() => {
      const st = live ? stationSafety(p) : { level: "unknown", label: "—" };
      return { children: st.label, className: `kpi-val is-safety-${st.level}` };
    })(),
    "pk-gate-tag": {
      children: `Barie: ${live ? (p?.actuators?.gate ?? p?.gateState ?? p?.gate ?? "Chưa có dữ liệu") : "—"}`,
    },
    "btn-bay-prev": { onClick: () => move(-1) },
    "btn-bay-next": { onClick: () => move(1) },
    "mobile-bay-nums": {
      children: ids.map((id, i) => {
        const dimmedOther = Boolean(pickedMisaligned && pickedMisaligned !== id);
        const blocked = isBlocked(id) || dimmedOther;
        return (
          <button
            type="button"
            key={id}
            className={
              "bay-num-btn" +
              (selected === id ? " is-active" : "") +
              (dimmedOther ? " is-dimmed-other" : "") +
              (selected && selected !== id && !dimmedOther ? " is-focus-dim" : "")
            }
            role="tab"
            aria-selected={selected === id}
            disabled={blocked}
            aria-disabled={blocked}
            onClick={() => {
              if (misalignedIds.includes(id)) handlePickMisaligned(id);
              else selectSlot(id);
            }}
          >
            <span className="bay-num-dot" />
            <span>{i + 1}</span>
          </button>
        );
      }),
    },
    "bays-grid": {
      children: ids.map((id) => {
        const s = slots.find((x) => x.id === id),
          meta = data?.slots?.find((x) => x.id === id);
        const claimedOther = isClaimedByOther(id);
        const lockedOther = isLockedByOwnChoice(id);
        const dimmedOther = Boolean(pickedMisaligned && pickedMisaligned !== id);
        const focusDim = Boolean(selected && selected !== id && !dimmedOther);
        const blocked = claimedOther || lockedOther || dimmedOther;
        const isMyConfirmed = confirmedSlot === id;
        const status = live ? s?.status || "UNKNOWN" : "UNKNOWN";
        const isOccupied = Boolean(
          live && (s?.occupied || ["PARKED", "CHARGING"].includes(status)),
        );
        const badAlign = Boolean(live && isSlotMisaligned(s));
        const sCap = [80, 90, 100].includes(Number(s?.targetSoc))
          ? Number(s.targetSoc)
          : 100;
        const isFull = Boolean(
          live && (s?.chargeFull || (Number.isFinite(s?.soc) && s.soc >= sCap)),
        );
        const sensorFault = Boolean(
          live && s && (s.tempOk === false || s.ultraOk === false),
        );
        // O bi ESP32 KHOA: loi cam bien nhiet, hoac HC-SR04 + Camera cung loi -> hien o khoa giua bieu tuong o sac
        // Hien o khoa khi ESP32 khoa o HOAC bat ky cam bien cua o bi loi (nhiet / sieu am)
        const slotLocked = Boolean(live && s && (s.locked || s.tempFault || s.senseFault || sensorFault));
        const lockReason = s?.tempFault || s?.tempOk === false
          ? "Lỗi cảm biến nhiệt"
          : s?.senseFault
            ? "Siêu âm + Camera lỗi"
            : s?.ultraOk === false
              ? "Lỗi cảm biến siêu âm"
              : "Khóa";
        const mode =
          status === "UNKNOWN"
            ? "EMPTY"
            : sensorFault
              ? "FAULT"
              : badAlign
                ? s?.alignment === "TILTED"
                  ? "TILTED"
                  : "MISALIGNED"
                : status;
        const stageLabel = badAlign
          ? "Đỗ chưa đúng vị trí"
          : isFull && status !== "EMPTY"
            ? `Đầy ${sCap}% · Đã ngắt PWM`
            : labels[status] || "Chưa có dữ liệu";
        let tagText = "";
        let tagTone = "";
        if (slotLocked) {
          tagText = `Ô khóa · ${lockReason}`;
          tagTone = "is-err";
        } else if (sensorFault) {
          tagText = "Lỗi CB";
          tagTone = "is-err";
        } else if (live && s?.xtalk) {
          // Siêu âm ô này bắt tiếng vọng của ô bên cạnh (ESP32 phát hiện, số đo vẫn được lọc)
          tagText = `Siêu âm nhiễu chéo${s.xtalkFrom ? " từ " + s.xtalkFrom : ""}`;
          tagTone = "is-warn";
        } else if (dimmedOther) {
          tagText = "";
        } else if (claimedOther) {
          tagText = "Đã có người dùng";
          tagTone = "is-warn";
        } else if (lockedOther) {
          tagText = "Đã chọn ô khác";
        } else if (badAlign) {
          tagText = s?.alignment === "TILTED" ? "Đỗ chéo" : "Đỗ lệch";
          tagTone = "is-warn";
        } else if (meta?.sessionByMe) {
          tagText = "Phiên của bạn";
          tagTone = "is-ok";
        } else if (isFull && isOccupied) {
          tagText = `Đầy ${sCap}%`;
          tagTone = "is-ok";
        } else if (status === "CHARGING") {
          tagText = live && cameraState(p) !== "OK"
            ? cameraState(p) === "LOST" ? "Sạc 50% · Mất camera" : "Sạc 50% · Camera che"
            : "Tự động sạc";
          tagTone = live && cameraState(p) !== "OK" ? "is-warn" : "is-ok";
        } else if (live && s?.occludedBlocked) {
          tagText = s?.cable === "CONNECTED"
            ? "Đã cắm súng · Đang xác nhận"
            : "Chờ sạc · Chưa cắm súng";
          tagTone = "is-warn";
        } else if (isMyConfirmed) {
          tagText = "Đã chọn";
          tagTone = "is-ok";
        } else if (status === "CONFIRMING") {
          tagText = "Đang xác nhận xe";
          tagTone = "is-info";
        } else if (isOccupied) {
          tagText = "Đỗ đúng";
          tagTone = "is-ok";
        }
        return (
          <button
            key={id}
            type="button"
            className={`bay-card is-${mode.toLowerCase()}${selected === id ? " is-selected" : ""}${claimedOther || lockedOther ? " is-claimed" : ""}${dimmedOther ? " is-dimmed-other" : ""}${focusDim ? " is-focus-dim" : ""}${badAlign && !pickedMisaligned ? " is-misaligned-pick" : ""}${slotLocked ? " is-locked" : ""}`}
            role="option"
            aria-selected={selected === id}
            disabled={blocked}
            aria-disabled={blocked}
            aria-label={`Ô ${id} · ${tagText || stageLabel}`}
            onClick={() => {
              if (badAlign) {
                handlePickMisaligned(id);
                return;
              }
              if (selected === id) {
                if (!activeLockedSlotId) {
                  userDismissed.current = true;
                  selectSlot(null);
                }
              } else {
                userDismissed.current = false;
                selectSlot(id);
              }
            }}
          >
            <div className="bay-head">
              <div className="bay-id-group">
                <span className="bay-id">{id}</span>
                <span
                  className={`bay-hw-tag${tagTone ? ` ${tagTone}` : ""}`}
                  hidden={!tagText}
                >
                  {tagText}
                </span>
              </div>
            </div>
            <div className="bay-mid">
              <div className="bay-car-wrap">
                <div
                  className="bay-car"
                  aria-hidden="true"
                  dangerouslySetInnerHTML={{
                    __html: buildEvCarSvg(mode, s?.alignment),
                  }}
                />
                {slotLocked && (
                  <span className="bay-lock" role="img" aria-label={`Ô ${id} bị khóa · ${lockReason}`} title={`Ô bị khóa · ${lockReason}`}>
                    <svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true">
                      <path d="M7 10V7a5 5 0 0 1 10 0v3" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
                      <rect x="4.5" y="10" width="15" height="11" rx="2" fill="currentColor" />
                      <circle cx="12" cy="14.6" r="1.7" fill="#0b0b0b" />
                      <rect x="11.2" y="15.4" width="1.6" height="3" rx="0.6" fill="#0b0b0b" />
                    </svg>
                  </span>
                )}
              </div>
              <div className="bay-meta">
                <div className="bay-env mono">
                  {live
                    ? (s?.tempC ?? s?.temp_c ?? s?.temperature ?? "—")
                    : "—"}{" "}
                  °C
                </div>
              </div>
            </div>
            <div className="bay-foot">
              <div className="bay-foot-row">
                <span className="bay-stage">{stageLabel}</span>
                <span className="bay-soc mono">
                  {live && s?.soc != null ? `${s.soc}%` : "—"}
                </span>
              </div>
              <div
                className={`charge-bar${mode === "CHARGING" ? " is-charging" : isFull ? " is-full" : ""}`}
                aria-hidden="true"
              >
                <div
                  className="charge-bar-fill"
                  style={{
                    width:
                      live && Number.isFinite(s?.soc)
                        ? `${Math.max(0, Math.min(100, s.soc))}%`
                        : "0%",
                  }}
                />
              </div>
            </div>
          </button>
        );
      }),
    },
    "bay-pick-prompt": {
      hidden: !!selected || misalignedIds.length > 0,
      children: (
        <>
          <div className="bay-pick-title">
            Chọn một ô để xem trạng thái và biểu đồ sạc
          </div>
          <p className="bay-pick-sub">
            Khi xe đỗ đúng vị trí và cắm dây sạc, hệ thống tự động sạc tới mốc
            đã chọn, mặc định 100%.
          </p>
        </>
      ),
    },
    "bay-detail-panel": { hidden: !selected },
    "sel-title": { children: `Ô ${selected || "A01"}` },
    "sel-tag": {
      children:
        live && Number.isFinite(soc)
          ? `${soc}% pin`
          : own?.sessionByMe
            ? "Phiên của bạn"
            : live && isSlotMisaligned(slot)
              ? "Đỗ lệch"
              : !act
                ? "Tự động sạc"
                : "—",
    },
    "sel-temp-val": { children: live && temp != null ? `${temp} °C` : "— °C" },
    "sel-temp-sub": { children: live ? "Theo cảm biến" : "Chưa có dữ liệu" },
    "sel-power-val": {
      children:
        live && power != null
          ? `${power}% PWM · ${((Number(power) / 100) * 3.3).toFixed(2)} V`
          : "—",
    },
    "sel-power-sub": { children: chargePhaseText(slot, live, activeTargetSoc, cameraState(p) !== "OK") },
    "pk-temp-chart": {
      element: (
        <Spark
          samples={samples}
          field="temp"
          label="Biểu đồ nhiệt độ ô đang chọn"
        />
      ),
    },
    "pk-power-chart": {
      element: (
        <PowerCurveChart
          samples={samples}
          currentSoc={live ? soc : null}
          currentPower={live ? power : null}
          isCharging={Boolean(live && slot?.status === "CHARGING")}
          targetSoc={activeTargetSoc}
        />
      ),
    },
    "sel-state": {
      children: live
        ? isSlotMisaligned(slot)
          ? "Đỗ chưa đúng vị trí · Tạm ngắt"
          : slot?.status === "CHARGING" && Number.isFinite(soc)
            ? `Đang tự động sạc · ${soc}%`
            : slot?.chargeFull
              ? `Đã sạc đầy ${activeTargetSoc}% · Đã ngắt PWM · Xe rời ô ≥ 5 giây để sạc phiên mới`
              : labels[slot?.status] || "Chưa có dữ liệu"
        : "Chưa trực tuyến",
    },
    "sel-cam": {
      children: live
        ? [slot?.alignment, slot?.cable ?? slot?.cableState]
            .filter(Boolean)
            .join(" · ") || "Chưa có dữ liệu"
        : "Chưa có dữ liệu",
    },
    "sel-relay": {
      children:
        live && slot?.status === "CHARGING"
          ? "Relay đóng · Đang cấp điện"
          : live &&
              relayOn &&
              (slot?.chargeFull ||
                (Number.isFinite(soc) && soc >= activeTargetSoc))
            ? "Relay giữ đóng · Đã ngắt PWM sạc"
            : relayOn
              ? "Relay đóng (ô khác đang sạc)"
              : "Relay ngắt",
    },
    "sel-actions": { children: actions() },
    "sel-meter-wrap": { hidden: true },
    "sel-soc-wrap": {
      hidden: !act,
      children: (
        <>
          <span className="field-label">Mức pin mục tiêu (tài khoản)</span>
          <div
            className="soc-selector"
            role="group"
            aria-label="Chọn mức pin sạc 80, 90 hoặc 100 phần trăm"
          >
            {[80, 90, 100].map((v) => (
              <button
                className={
                  "soc-btn" + (activeTargetSoc === v ? " is-active" : "")
                }
                key={v}
                type="button"
                aria-pressed={activeTargetSoc === v}
                onClick={() =>
                  onApplyTargetSoc
                    ? onApplyTargetSoc(selected, v)
                    : setTargetSoc?.(v)
                }
              >
                {v}%
              </button>
            ))}
          </div>
          <p className="text-muted">
            Mặc định 100%. Chọn mốc 80/90/100% chỉ dành cho tài khoản đã đăng
            nhập; đạt mốc hệ thống sẽ ngừng sạc.
          </p>
        </>
      ),
    },
  };
  return (
    <>
      {misalignedIds.length > 0 && (
        <div className="wrap">
          <div className="nv-panel misaligned-pick-banner" role="alert">
            <div className="misaligned-pick-copy">
              <h3>
                {pickedMisaligned
                  ? `Đã chọn ô ${pickedMisaligned} — Yêu cầu đỗ đúng lại vị trí`
                  : "Vui lòng chọn ô xe của bạn"}
              </h3>
              <p>
                {pickedMisaligned
                  ? alerts.alignAlert?.slotId === pickedMisaligned
                    ? `Đã gửi yêu cầu đỗ lại kèm hình ảnh trạng thái đỗ lệch ở phía trên. Hệ thống sẽ tự động cấp sạc khi xe tại ô ${pickedMisaligned} đỗ thẳng giữa vạch.`
                    : `Đang tải hình ảnh trạng thái đỗ lệch của ô ${pickedMisaligned} từ Camera AI…`
                  : `Phát hiện xe đỗ chưa đúng vị trí tại ô ${formatShortSlotList(misalignedIds)}. Chọn ô xe của bạn để xem ảnh chụp và hướng dẫn đỗ lại.`}
              </p>
            </div>
            <div className="misaligned-pick-actions">
              {!pickedMisaligned ? (
                misalignedIds.map((id) => (
                  <button
                    key={id}
                    type="button"
                    className="btn btn-nv btn-sm"
                    disabled={misalignBusy}
                    onClick={() => handlePickMisaligned(id)}
                  >
                    Ô {shortSlotCode(id)}
                  </button>
                ))
              ) : (
                <button
                  type="button"
                  className="btn btn-outline btn-sm"
                  onClick={() => {
                    setPickedMisaligned(null);
                    clearAlignAlert();
                  }}
                >
                  Chọn lại ô khác
                </button>
              )}
            </div>
          </div>
        </div>
      )}
      <ParkingTemplate bindings={b} />
      <div className="wrap">
        <p className="text-muted" role="status">
          {live ? "Thiết bị trực tuyến" : "Chưa có kết nối thiết bị trực tuyến"}
        </p>
        {error && <p role="alert">{error}</p>}
        {notice && <p role="status">{notice}</p>}
      </div>
    </>
  );
}
