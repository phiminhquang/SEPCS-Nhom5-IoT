import { commandAckLabel } from "../services/sessionMetrics";
import { useDeviceState } from "../hooks/useDeviceState";
import { useParkingData } from "../hooks/useParkingData";
import StationParking from "../components/StationParking";
import React, { useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { api } from "../services/api";
import { useSession } from "../hooks/useSession";
import { notify } from "../services/notifications";
import {
  reportAlignmentReject,
  requireNotifConsent,
  setAlignAlertImage,
} from "../services/liveAlerts";
const statusLabel = {
  ACK_RESOLVED: "Đã nhận phản hồi ESP",
  QUEUED: "Đang chờ gửi",
  SENDING: "Chưa xác định kết quả gửi",
  PUBLISHED: "Đã gửi tới broker",
  REVIEWED: "Đã đối chiếu thủ công",
  UNKNOWN: "Chưa xác định kết quả",
  CLOSED: "Đã đóng phiên",
};
// Lenh o do (Sac/Dung) co slotId
function commandText(p = {}) {
  if (p.pillarState) return p.pillarState === "CHARGING" ? "Sạc" : "Dừng sạc";
  if (p.fanLevel !== undefined) return p.fanLevel === -1 ? "Quạt tự động" : `Quạt ${p.fanLevel}%`;
  if (p.gate) return p.gate === "OPEN" ? "Mở barie" : "Đóng barie";
  if (p.buzzer) return p.buzzer === "ON" ? "Bật còi" : "Tắt còi";
  if (p.action)
    return (
      { emergency: "Dừng khẩn cấp", reset: "Xác nhận an toàn", arm: "Bật điện" }[p.action] ||
      p.action
    );
  return "Không rõ";
}
export default function Parking() {
  const session = useSession();
  const location = useLocation();
  const device = useDeviceState();
  const { data, error: loadError, loading, ready, refresh } = useParkingData();
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(null),
    [targetSoc, setTargetSoc] = useState(100);
  const inflight = useRef(false);
  async function runAct(action, slotId) {
    if (inflight.current || !ready) return;
    inflight.current = true;
    setBusy(slotId);
    setError("");
    setNotice("");
    const context =
      data?.sessions?.find((s) => s.slot_id === slotId && !s.ended_at)?.id ||
      data?.sessions?.find((s) => s.slot_id === slotId)?.id ||
      "initial";
    const key = `sepcs-request:${session.user.id}:${context}:${action}:${slotId}`;
    try {
      let body;
      try {
        body = JSON.parse(sessionStorage.getItem(key));
      } catch {}
      if (!body) {
        body = {
          slotId,
          requestId: crypto.randomUUID(),
          targetSoc: action === "start-session" ? Number(targetSoc) : 100,
        };
        sessionStorage.setItem(key, JSON.stringify(body));
      }
      const result = await api("/parking/" + action, body);
      // Unknown outcomes retain the same request key so a retry cannot send twice.
      if (!["UNKNOWN", "SENDING"].includes(result.status))
        sessionStorage.removeItem(key);
      const msg = `${slotId} · ${statusLabel[result.status] || result.status}. ${result.message || ""}`;
      setNotice(msg);
      notify.success(msg);
      await refresh();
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
        const img = e.alert?.imageDataUrl || "";
        reportAlignmentReject(
          slotId,
          alignment,
          e.alert?.reason || e.message,
          img,
        );
        if (!img && session?.profile?.role === "admin") {
          setTimeout(() => {
            api("/camera/photos")
              .then((r) => {
                const match = r.data?.find((x) => x.slotId === slotId);
                if (match?.imageDataUrl)
                  setAlignAlertImage(slotId, match.imageDataUrl);
              })
              .catch(() => {});
          }, 800);
        }
      }
    } finally {
      inflight.current = false;
      setBusy(null);
    }
  }
  async function applyTargetSoc(slotId, nextSoc) {
    const val = [80, 90, 100].includes(Number(nextSoc)) ? Number(nextSoc) : 100;
    setTargetSoc(val);
    if (!slotId || !device.online) return;
    const hw = device.payload?.slots?.find((s) => s.id === slotId);
    if (!hw || (!hw.occupied && hw.status !== "CHARGING")) return;
    try {
      const res = await api("/parking/target-soc", { slotId, targetSoc: val });
      notify.success(res?.message || `Đã đặt mốc sạc ${slotId}: ${val}%`);
    } catch (e) {
      notify.error(e?.message || "Không gửi được mốc sạc tới thiết bị");
    }
  }
  function act(action, slotId) {
    if (action === "start-session") {
      requireNotifConsent(() => {
        runAct(action, slotId);
      });
      return;
    }
    runAct(action, slotId);
  }
  return (
    <>
      <StationParking
        device={device}
        data={data}
        act={act}
        initialSelected={location.state?.slotId || null}
        busy={busy}
        targetSoc={targetSoc}
        setTargetSoc={setTargetSoc}
        onApplyTargetSoc={applyTargetSoc}
        error={error || loadError || device.error}
        notice={notice}
        actionsReady={ready}
      />
      {loading && !data && !loadError && (
        <p className="wrap text-muted" role="status">
          Đang tải thông tin bãi đỗ…
        </p>
      )}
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
      <div className="wrap mvc-content">
        <h2>Lệnh của bạn</h2>
        <div className="panel table">
          <table>
            <thead>
              <tr>
                <th>Thời gian</th>
                <th>Ô đỗ</th>
                <th>Yêu cầu</th>
                <th>Kết quả gửi</th>
              </tr>
            </thead>
            <tbody>
              {ready && !data?.commands.length && (
                <tr>
                  <td colSpan="4">Bạn chưa gửi lệnh nào.</td>
                </tr>
              )}
              {data?.commands.map((c) => (
                <tr key={c.id}>
                  <td>{new Date(c.created_at).toLocaleString("vi-VN")}</td>
                  <td>{c.payload.slotId || "Toàn bãi"}</td>
                  <td>{commandText(c.payload)}</td>
                  <td>
                    {statusLabel[c.dispatch_state]}
                    <br />
                    <small>{commandAckLabel(c)}</small>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <h2>Phiên của bạn</h2>
        <div className="panel table">
          <table>
            <thead>
              <tr>
                <th>Ô đỗ</th>
                <th>Yêu cầu lúc</th>
                <th>Kết thúc</th>
                <th>Pin mục tiêu</th>
              </tr>
            </thead>
            <tbody>
              {ready && !data?.sessions.length && (
                <tr>
                  <td colSpan="4">Bạn chưa có phiên sạc nào.</td>
                </tr>
              )}
              {data?.sessions.map((s) => (
                <tr key={s.id}>
                  <td>{s.slot_id}</td>
                  <td>{new Date(s.requested_at).toLocaleString("vi-VN")}</td>
                  <td>
                    {s.ended_at
                      ? new Date(s.ended_at).toLocaleString("vi-VN")
                      : "Đang mở"}
                  </td>
                  <td>
                    {s.target_soc}%
                    {s.end_reason === "VEHICLE_DEPARTED" && (
                      <small> · Tự đóng khi xe rời ô</small>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
