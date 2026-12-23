import { useEffect } from "react";
import { api } from "../services/api";
import { useSession } from "./useSession";
import {
  observeDevice,
  pushPopup,
  resetLiveAlertState,
  setDbUnread,
} from "../services/liveAlerts";

function dbDedupeKey(alert) {
  const t = String(alert.event_type || "").toUpperCase();
  if (t === "TRIPPED" || t === "PCCC_ALARM") return "p0_pccc";
  if (t === "FAULT") return "p1_fault";
  if (t === "CAMERA_OCCLUDED") return "p2_occluded";
  if (t === "ALIGNMENT_REJECTED")
    return `p2_align_${alert.slot_id || "ALL"}`;
  if (t === "WARNING") return "p3_warn";
  return `db_${alert.id}`;
}

export function useAlerts() {
  const session = useSession();
  const id = session?.user?.id;
  useEffect(() => {
    if (!id) {
      resetLiveAlertState();
      return;
    }
    let active = true,
      initialized = false,
      seen = new Set();
    try {
      seen = new Set(
        JSON.parse(localStorage.getItem("sepcs-seen-alerts:" + id) || "[]"),
      );
    } catch {}
    async function poll() {
      try {
        const { data } = await api("/alerts");
        if (!active || !Array.isArray(data)) return;
        setDbUnread(data.filter((a) => !a.read_at).length);
        for (const alert of data) {
          const key = String(alert.id);
          if (initialized && !seen.has(key) && !alert.read_at) {
            const sev =
              alert.severity === "CRITICAL"
                ? "err"
                : alert.severity === "WARN"
                  ? "warn"
                  : "ok";
            pushPopup({
              key: dbDedupeKey(alert),
              title:
                alert.severity === "CRITICAL"
                  ? "Cảnh báo khẩn cấp"
                  : alert.severity === "WARN"
                    ? "Cảnh báo an toàn"
                    : "Thông báo hệ thống",
              body: alert.message,
              severity: sev,
              slotId: alert.slot_id || "ALL",
              source: "db",
            });
          }
          seen.add(key);
        }
        initialized = true;
        try {
          localStorage.setItem(
            "sepcs-seen-alerts:" + id,
            JSON.stringify([...seen].slice(-200)),
          );
        } catch {}
      } catch {}
    }
    poll();
    const timer = setInterval(poll, 15000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [id]);
}

export function useLiveIncidentMonitor(device) {
  useEffect(() => {
    observeDevice(device);
  }, [device]);
}
