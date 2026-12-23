import React, { useEffect, useRef, useState } from "react";
import StationParking from "../components/StationParking";
import Parking from "./Parking";
import { useDeviceState } from "../hooks/useDeviceState";
import { useParkingData } from "../hooks/useParkingData";
import { useSession } from "../hooks/useSession";
import { api } from "../services/api";
import { notify } from "../services/notifications";
import {
  reportAlignmentReject,
  requireNotifConsent,
} from "../services/liveAlerts";
const GUEST_CONFIRMED_KEY = "sepcs-guest-confirmed-slot";
const VALID_SLOTS = ["A01", "A02", "A03", "A04"];
function readConfirmedSlot() {
  try {
    const v = sessionStorage.getItem(GUEST_CONFIRMED_KEY);
    return VALID_SLOTS.includes(v) ? v : null;
  } catch {
    return null;
  }
}
function GuestParking({ device }) {
  const { data, error: loadError, loading, ready, refresh } = useParkingData(
    "/parking/public-summary",
  );
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(null),
    [confirmedSlot, setConfirmedSlotState] = useState(readConfirmedSlot);
  const inflight = useRef(false);
  const setConfirmedSlot = (slotId) => {
    setConfirmedSlotState(slotId);
    try {
      if (slotId) sessionStorage.setItem(GUEST_CONFIRMED_KEY, slotId);
      else sessionStorage.removeItem(GUEST_CONFIRMED_KEY);
    } catch {}
  };
  useEffect(() => {
    if (!confirmedSlot) return;
    const hw = device.online
      ? device.payload?.slots?.find((s) => s.id === confirmedSlot)
      : null;
    const meta = data?.slots?.find((m) => m.id === confirmedSlot);
    if (
      (hw && !hw.occupied && hw.status === "EMPTY") ||
      meta?.hasSession ||
      meta?.reserved
    ) {
      setConfirmedSlot(null);
    }
  }, [confirmedSlot, device, data]);
  async function runGuestAct(action, slotId) {
    if (inflight.current || !ready) return;
    inflight.current = true;
    setBusy(slotId);
    setError("");
    setNotice("");
    const key = `sepcs-guest-request:${action}:${slotId}`;
    try {
      let body;
      try {
        body = JSON.parse(sessionStorage.getItem(key));
      } catch {}
      if (!body) {
        body = { slotId, requestId: crypto.randomUUID() };
        sessionStorage.setItem(key, JSON.stringify(body));
      }
      const result = await api("/parking/guest/" + action, body);
      if (result.status !== "UNKNOWN") sessionStorage.removeItem(key);
      if (action === "start-session" && result.status === "PUBLISHED")
        setConfirmedSlot(slotId);
      const msg = `${slotId} · ${result.message || result.status}`;
      setNotice(msg);
      notify.success(msg);
      await refresh().catch(() => {});
    } catch (e) {
      if ([400, 403, 404, 409, 422].includes(e.status))
        sessionStorage.removeItem(key);
      setError(e.message);
      notify.error(e.message);
      const hw = device.payload?.slots?.find((s) => s.id === slotId);
      const badAlign =
        Boolean(e.alert) ||
        ["MISALIGNED", "TILTED"].includes(hw?.alignment) ||
        hw?.alignBlocked === true;
      if (action === "start-session" && badAlign) {
        const alignment =
          e.alert?.alignment ||
          (hw?.alignment === "TILTED" ? "TILTED" : "MISALIGNED");
        reportAlignmentReject(
          slotId,
          alignment,
          e.alert?.reason || e.message,
          e.alert?.imageDataUrl || "",
        );
      }
    } finally {
      inflight.current = false;
      setBusy(null);
    }
  }
  function guestAct(action, slotId) {
    if (action === "start-session") {
      requireNotifConsent(() => {
        runGuestAct(action, slotId);
      });
      return;
    }
    runGuestAct(action, slotId);
  }
  return (
    <>
      <StationParking
        device={device}
        data={data}
        guestAct={guestAct}
        confirmedSlot={confirmedSlot}
        onClearConfirmed={() => setConfirmedSlot(null)}
        actionsReady={ready}
        busy={busy}
        error={error || loadError || device.error}
        notice={notice}
      />
      {loadError && (
        <div className="wrap">
          <button
            type="button"
            className="btn btn-outline btn-sm"
            disabled={loading}
            onClick={() => refresh().catch(() => {})}
          >
            {loading ? "Đang kiểm tra…" : "Thử lại"}
          </button>
        </div>
      )}
    </>
  );
}
export default function Dashboard() {
  const session = useSession(),
    device = useDeviceState();
  return session ? <Parking /> : <GuestParking device={device} />;
}
