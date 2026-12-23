import { tripLabel } from "./safety";
import { useSyncExternalStore } from "react";
import { getSession } from "./api";
import { notify } from "./notifications";

const NOTIF_ACK_KEY = "sepcs-notif-acked";
const COOLDOWN_MS = 15000;
const DB_DEDUPE_MS = 25000;
const MAX_ITEMS = 30;
const listeners = new Set();

function readAck() {
  try {
    return localStorage.getItem(NOTIF_ACK_KEY) === "1";
  } catch {
    return false;
  }
}

export function getNotifPermission() {
  if (typeof window === "undefined" || !("Notification" in window))
    return "unsupported";
  return String(window.Notification.permission || "default");
}

export function isNotifAcknowledged() {
  return readAck() || getNotifPermission() === "granted";
}

let state = {
  items: [],
  unread: 0,
  dbUnread: 0,
  activeHud: null,
  hudLeaving: false,
  popoverOpen: false,
  alignAlert: null,
  acknowledged: isNotifAcknowledged(),
  permission: getNotifPermission(),
  consentOpen: false,
};

let hudTimer = null;
let hudLeaveTimer = null;
let pendingConsentAction = null;
const lastKeyAt = new Map();
const prev = {
  inited: false,
  pccc: false,
  fault: false,
  warn: false,
  occluded: false,
  chargingSlots: {},
  fullSlots: {},
};

function emit() {
  state = { ...state };
  for (const fn of listeners) fn();
}

export function useLiveAlerts() {
  return useSyncExternalStore(
    (fn) => {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    () => state,
  );
}

export function resetLiveAlertState() {
  state.dbUnread = 0;
  emit();
}

export function setDbUnread(count) {
  const next = Math.max(0, Number(count) || 0);
  if (state.dbUnread === next) return;
  state.dbUnread = next;
  emit();
}

function formatSlotLabel(slotId) {
  return !slotId || slotId === "ALL" ? "TOÀN BÃI" : `Ô ${slotId}`;
}

function isLocalDesktop() {
  if (typeof window === "undefined") return false;
  const h = window.location?.hostname || "";
  return h === "127.0.0.1" || h === "localhost";
}

async function triggerDesktopToast({
  key,
  title,
  body = "",
  severity = "ok",
  url = "http://127.0.0.1:3001/",
  actionLabel = "Mở SEPCS",
  force = false,
}) {
  if (!isLocalDesktop() || typeof fetch !== "function") return false;
  try {
    const res = await fetch("/api/notify/desktop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        key,
        title,
        body,
        severity,
        url,
        actionLabel,
        force: Boolean(force),
      }),
    });
    if (!res.ok) return false;
    const data = await res.json().catch(() => ({}));
    return Boolean(data?.sent);
  } catch {
    return false;
  }
}

async function sendOsNotification(entry) {
  if (getNotifPermission() !== "granted") return;
  const title =
    entry.severity === "err"
      ? `SEPCS · ${entry.title}`
      : `SEPCS · ${entry.title}`;
  const opts = {
    body: entry.body || entry.title,
    tag: entry.key,
    renotify: true,
    icon: "/icon-192.png",
    data: { url: "/alerts" },
  };
  try {
    const reg = await navigator.serviceWorker?.getRegistration();
    if (reg && reg.active && typeof reg.showNotification === "function") {
      await reg.showNotification(title, opts);
      return;
    }
    new window.Notification(title, opts);
  } catch {}
}

export function dismissHud() {
  if (hudTimer) {
    clearTimeout(hudTimer);
    hudTimer = null;
  }
  if (!state.activeHud) return;
  state.hudLeaving = true;
  emit();
  if (hudLeaveTimer) clearTimeout(hudLeaveTimer);
  hudLeaveTimer = setTimeout(() => {
    hudLeaveTimer = null;
    state.activeHud = null;
    state.hudLeaving = false;
    emit();
  }, 180);
}

function isRecentlyShown(key, windowMs, now) {
  const exact = lastKeyAt.get(key);
  if (exact && now - exact < windowMs) return true;
  if (key === "p1_fault") {
    for (const [k, ts] of lastKeyAt) {
      if (k.startsWith("p1_fault") && now - ts < windowMs) return true;
    }
  }
  return false;
}

export function pushPopup({
  key,
  title,
  body = "",
  severity = "warn",
  slotId = "ALL",
  force = false,
  source = "live",
  sendOs = true,
}) {
  const now = Date.now();
  const k = String(key || title);
  const windowMs = source === "db" ? DB_DEDUPE_MS : COOLDOWN_MS;
  if (!force && isRecentlyShown(k, windowMs, now)) return false;
  lastKeyAt.set(k, now);

  const session = getSession();
  const isAdmin = session?.profile?.role === "admin";
  const watched =
    session && !isAdmin ? session.profile?.watched_slot || "ALL" : "ALL";
  if (
    !force &&
    severity !== "err" &&
    slotId !== "ALL" &&
    watched !== "ALL" &&
    slotId !== watched
  ) {
    return false;
  }

  const sev = severity === "err" ? "err" : severity === "warn" ? "warn" : "ok";
  const ttlMs = sev === "err" ? 6000 : 4000;
  const timeText = new Date(now).toLocaleTimeString("vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  const entry = {
    id: `${k}:${now}`,
    key: k,
    title: String(title || ""),
    body: String(body || title || ""),
    severity: sev,
    slotId: slotId || "ALL",
    slotLabel: formatSlotLabel(slotId),
    timeText,
    ts: now,
    ttlMs,
  };

  state.items = [entry, ...state.items].slice(0, MAX_ITEMS);
  if (!state.popoverOpen) state.unread += 1;
  state.activeHud = entry;
  state.hudLeaving = false;
  emit();

  if (hudTimer) clearTimeout(hudTimer);
  if (hudLeaveTimer) {
    clearTimeout(hudLeaveTimer);
    hudLeaveTimer = null;
  }
  hudTimer = setTimeout(() => {
    hudTimer = null;
    dismissHud();
  }, ttlMs);

  if (sendOs) sendOsNotification(entry);
  return true;
}

export function setPopoverOpen(forceState) {
  const next =
    typeof forceState === "boolean" ? forceState : !state.popoverOpen;
  if (state.popoverOpen === next && (!next || state.unread === 0)) return;
  state.popoverOpen = next;
  if (next) state.unread = 0;
  emit();
}

export function clearPopupItems() {
  state.items = [];
  state.unread = 0;
  emit();
}

export function reportAlignmentReject(
  slotId,
  alignment,
  reason,
  imageDataUrl = "",
) {
  const alVi = alignment === "TILTED" ? "Đỗ chéo" : "Đỗ lệch vạch";
  const text =
    reason ||
    `[P2] Từ chối cấp nguồn sạc — Ô ${slotId} đang ${alVi.toLowerCase()}. Vui lòng đỗ lại đúng giữa vạch sơn.`;
  const timeText = new Date().toLocaleTimeString("vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  state.alignAlert = {
    slotId,
    alignment,
    alignmentLabel: alVi,
    reason: text,
    timeText,
    imageDataUrl,
  };
  emit();
  pushPopup({
    key: `p2_align_${slotId}`,
    title: "Đỗ chưa đúng vị trí · Chặn cấp sạc",
    body: text,
    severity: "warn",
    slotId,
    force: true,
  });
}

export function setAlignAlertImage(slotId, imageDataUrl) {
  if (!state.alignAlert || state.alignAlert.slotId !== slotId || !imageDataUrl)
    return;
  state.alignAlert = { ...state.alignAlert, imageDataUrl };
  emit();
}

export function clearAlignAlert() {
  if (!state.alignAlert) return;
  state.alignAlert = null;
  emit();
}

export function observeDevice(device) {
  if (!device?.online || !device.payload) return;
  const p = device.payload;
  const slots = Array.isArray(p.slots) ? p.slots : [];

  if (state.alignAlert) {
    const target = slots.find((s) => s.id === state.alignAlert.slotId);
    const stillBad = Boolean(
      target &&
        (target.alignBlocked === true ||
          ["MISALIGNED", "TILTED"].includes(target.alignment)),
    );
    if (
      target &&
      !stillBad &&
      (!target.occupied ||
        target.status === "EMPTY" ||
        target.alignment === "ALIGNED")
    ) {
      clearAlignAlert();
    }
  }

  const faulted = slots
    .filter((s) => s.tempOk === false || s.ultraOk === false)
    .map((s) => s.id);
  const curPccc = Boolean(
    p.emergency ||
      p.latched ||
      p.state === "TRIPPED" ||
      p.priorityLevel === "P0",
  );
  const curFault = Boolean(
    p.state === "FAULT" || p.priorityLevel === "P1" || faulted.length > 0,
  );
  const curOcc = Boolean(p.camFusion && p.camOccluded === true);
  const curCamLost = Boolean(p.camFusion === false);
  const curWarn = Boolean(
    (p.state === "WARNING" || p.priorityLevel === "P3") && !curPccc,
  );

  const isSlotFull = (s) => {
    const cap = Number(s.targetSoc) || 100;
    return Boolean(
      s.chargeFull === true ||
        s.status === "FULL" ||
        s.stopReason === "TARGET_REACHED" ||
        (Number.isFinite(Number(s.soc)) &&
          s.soc !== null &&
          Number(s.soc) >= cap),
    );
  };

  if (!prev.inited) {
    prev.inited = true;
    prev.pccc = curPccc;
    prev.fault = curFault;
    prev.warn = curWarn;
    prev.occluded = curOcc;
    prev.camLost = curCamLost;
    for (const s of slots) {
      prev.fullSlots[s.id] = isSlotFull(s);
      prev.chargingSlots[s.id] = s.status === "CHARGING";
    }
    return;
  }

  if (curPccc && !prev.pccc) {
    pushPopup({
      key: "p0_pccc",
      title: tripLabel(p) + " — Đã ngắt Relay",
      body: "Đã ngắt Relay tổng, mở Barie thoát hiểm & bật quạt 100%. Nguyên nhân: " + tripLabel(p).replace(/^PCCC · /, "") + ".",
      severity: "err",
      slotId: "ALL",
    });
  }
  if (curFault && !prev.fault) {
    const fList = faulted.join(", ") || "ALL";
    pushPopup({
      key: `p1_fault_${fList}`,
      title: "Lỗi cảm biến an toàn (P1)",
      body: `Phát hiện lỗi đầu đo tại ${fList === "ALL" ? "toàn bãi" : fList} — Đã khóa bảo vệ ô bị ảnh hưởng.`,
      severity: "err",
      slotId: faulted.length === 1 ? faulted[0] : "ALL",
    });
  }
  if (curOcc && !prev.occluded) {
    pushPopup({
      key: "p2_occluded",
      title: "Camera AI bị che khuất (Fail-Safe)",
      body: "ESP32 tự vận hành, sạc tối đa 50%.",
      severity: "warn",
      slotId: "ALL",
    });
  }
  if (curCamLost && !prev.camLost) {
    pushPopup({
      key: "p2_cam_lost",
      title: "Mất tín hiệu Camera AI (Fail-Safe)",
      body: "ESP32 tự vận hành, sạc tối đa 50%.",
      severity: "warn",
      slotId: "ALL",
    });
  }
  if (curWarn && !prev.warn) {
    const temp = Number(p.temperature);
    const gas = Number(p.gas_pct ?? p.gasPct ?? p.gas ?? 0);
    const hot = Number.isFinite(temp) && temp >= 40;
    pushPopup({
      key: "p3_warn",
      title: hot
        ? `Quá nhiệt ${temp.toFixed(1)} °C (P3)`
        : `Khí gas cao ${Math.round(gas)}% (P3)`,
      body: hot
        ? `Nhiệt độ ${temp.toFixed(1)} °C — Tăng quạt & giảm dòng sạc.`
        : `Khí gas ${Math.round(gas)}% — Đã tăng tốc quạt hút.`,
      severity: "warn",
      slotId: "ALL",
    });
  }
  for (const s of slots) {
    const cap = Number(s.targetSoc) || 100;
    const chgNow = s.status === "CHARGING";
    if (chgNow && !prev.chargingSlots[s.id]) {
      pushPopup({
        key: `charging_${s.id}`,
        title: "Bắt đầu tự động sạc",
        body: `Đã bắt đầu sạc tự động tới mốc ${cap}%.`,
        severity: "ok",
        slotId: s.id,
      });
    }
    prev.chargingSlots[s.id] = chgNow;

    const fullNow = isSlotFull(s);
    if (fullNow && !prev.fullSlots[s.id]) {
      pushPopup({
        key: `full_${s.id}`,
        title: `Đạt mốc ${cap}% · Đã ngắt PWM sạc`,
        body: `Pin xe tại ô ${s.id} đã đạt mốc ${cap}%, đã ngừng sạc.`,
        severity: "ok",
        slotId: s.id,
      });
    }
    prev.fullSlots[s.id] = fullNow;
  }

  prev.pccc = curPccc;
  prev.fault = curFault;
  prev.warn = curWarn;
  prev.occluded = curOcc;
  prev.camLost = curCamLost;
}

export async function acknowledgeAndEnableNotif({ sendConfirm = true } = {}) {
  try {
    localStorage.setItem(NOTIF_ACK_KEY, "1");
  } catch {}
  let perm = getNotifPermission();
  if (perm === "default") {
    try {
      perm = await window.Notification.requestPermission();
    } catch {
      perm = getNotifPermission();
    }
  }
  state.acknowledged = true;
  state.permission = perm;
  state.consentOpen = false;
  emit();

  if (sendConfirm) {
    const confirmTitle = "Đã bật thông báo sạc & an toàn";
    const confirmBody =
      "Bạn sẽ nhận thông báo ngay khi bắt đầu sạc, sạc đầy, đỗ lệch hoặc có cảnh báo PCCC.";
    if (isLocalDesktop()) {
      pushPopup({
        key: "notif_enabled_confirm",
        title: confirmTitle,
        body: confirmBody,
        severity: "ok",
        slotId: "ALL",
        force: true,
        sendOs: false,
      });
      const sent = await triggerDesktopToast({
        key: "notif_enabled_confirm",
        title: confirmTitle,
        body: confirmBody,
        severity: "ok",
        url: "http://127.0.0.1:3001/",
        actionLabel: "Mở SEPCS",
        force: true,
      });
      if (!sent && perm === "granted") {
        sendOsNotification({
          key: "notif_enabled_confirm",
          title: confirmTitle,
          body: confirmBody,
          severity: "ok",
        });
      }
    } else if (perm === "granted") {
      pushPopup({
        key: "notif_enabled_confirm",
        title: confirmTitle,
        body: confirmBody,
        severity: "ok",
        slotId: "ALL",
        force: true,
      });
    } else if (perm === "denied") {
      notify.error(
        "Trình duyệt đang chặn thông báo hệ điều hành. Thông báo nhảy ngay trên màn hình web vẫn luôn bật.",
      );
    } else {
      notify.success(
        "Đã xác nhận quy tắc thông báo. Thông báo nhảy trên màn hình web luôn bật trong quá trình sạc.",
      );
    }
  }

  const next = pendingConsentAction;
  pendingConsentAction = null;
  if (typeof next === "function") next();
  return perm;
}

export async function testPopupNotification() {
  const title = "Thông báo popup SEPCS đang hoạt động";
  const body =
    "Cảnh báo sẽ tự bật khi bắt đầu sạc, đạt mốc đầy, đỗ lệch vạch hoặc có sự cố PCCC.";
  const local = isLocalDesktop();
  pushPopup({
    key: "test_popup",
    title,
    body,
    severity: "ok",
    slotId: "ALL",
    force: true,
    sendOs: !local,
  });
  if (local) {
    const sent = await triggerDesktopToast({
      key: "test_popup",
      title,
      body,
      severity: "ok",
      url: "http://127.0.0.1:3001/",
      actionLabel: "Mở SEPCS",
      force: true,
    });
    if (!sent && getNotifPermission() === "granted") {
      sendOsNotification({
        key: "test_popup",
        title,
        body,
        severity: "ok",
      });
    }
  }
}

export function requireNotifConsent(onProceed) {
  if (isNotifAcknowledged()) {
    onProceed();
    return;
  }
  pendingConsentAction = onProceed;
  state.consentOpen = true;
  emit();
}
