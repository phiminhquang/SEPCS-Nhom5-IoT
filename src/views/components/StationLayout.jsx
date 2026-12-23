import { tripLabel } from "../services/safety";
import React, { useEffect, useRef, useState } from "react";
import { NavLink, Link, useLocation } from "react-router-dom";
import { api, setSession } from "../services/api";
import { useSession } from "../hooks/useSession";
import { useDeviceState } from "../hooks/useDeviceState";
import { useLiveIncidentMonitor } from "../hooks/useAlerts";
import { notify } from "../services/notifications";
import {
  acknowledgeAndEnableNotif,
  clearAlignAlert,
  clearPopupItems,
  dismissHud,
  setPopoverOpen,
  testPopupNotification,
  useLiveAlerts,
} from "../services/liveAlerts";
const Bolt = () => (
  <span className="brand-mark" aria-hidden="true">
    <svg viewBox="0 0 24 24" width="14" height="14">
      <path
        d="M13.8 2L4.5 13.2h6.3L9.6 22l9.9-11.4h-6.4L13.8 2z"
        fill="currentColor"
      />
    </svg>
  </span>
);
export default function StationLayout({ children }) {
  const session = useSession(),
    location = useLocation(),
    device = useDeviceState(),
    alerts = useLiveAlerts();
  useLiveIncidentMonitor(device);
  const bellRef = useRef(null),
    popoverRef = useRef(null);
  const [open, setOpen] = useState(false),
    [error, setError] = useState(""),
    [zoomImg, setZoomImg] = useState("");
  const [theme, setTheme] = useState(() =>
    localStorage.getItem("sepcs_theme") === "light" ? "light" : "dark",
  );
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("sepcs_theme", theme);
  }, [theme]);
  useEffect(() => {
    setOpen(false);
    setPopoverOpen(false);
  }, [location.pathname]);
  useEffect(() => {
    if (!alerts.popoverOpen) return;
    const onDown = (e) => {
      if (
        popoverRef.current?.contains(e.target) ||
        bellRef.current?.contains(e.target)
      )
        return;
      setPopoverOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") setPopoverOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [alerts.popoverOpen]);
  useEffect(() => {
    if (!open) return;
    const close = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [open]);
  const admin = session?.profile?.role === "admin";
  const links = [
    ["/about", "Giới thiệu"],
    ["/", "Bãi đỗ"],
    ...(admin
      ? [
          ["/telemetry", "Cảm biến"],
          ["/control", "Điều khiển"],
          ["/safety", "An toàn"],
        ]
      : []),
    ...(session ? [["/history", "Lịch sử"]] : []),
    ...(admin ? [["/simulate", "Mô phỏng"]] : []),
  ];
  const extras = admin
    ? [
        ["/camera", "Camera AI"],
        ["/commands", "Đối chiếu lệnh"],
        ["/users", "Tài khoản"],
      ]
    : [];
  const free = device.online
    ? device.payload?.slots?.filter((s) => s.status === "EMPTY").length
    : null;
  const label = links.find(([p]) => p === location.pathname)?.[1] || "SEPCS";
  async function logout() {
    try {
      await api("/auth/logout", {});
      try {
        sessionStorage.removeItem("sepcs-selected-slot");
        sessionStorage.removeItem("sepcs-guest-confirmed-slot");
      } catch {}
      setSession(null);
      setError("");
      notify.success("Đã đăng xuất · Quay về chế độ Khách.");
    } catch (e) {
      setError(e.message);
      notify.error(e.message);
    }
  }
  const nav = (drawer = false) =>
    links.map(([to, text]) => (
      <NavLink
        key={to}
        to={to}
        end
        className={({ isActive }) =>
          (drawer ? "drawer-item" : "nav-tab") + (isActive ? " is-active" : "")
        }
      >
        {text}
      </NavLink>
    ));
  return (
    <>
      <a href="#main-content" className="skip-link">
        Bỏ qua tới nội dung
      </a>
      <header className="topbar">
        <div className="wrap topbar-row">
          <button
            className="mobile-menu-btn"
            aria-label="Mở menu điều hướng"
            aria-expanded={open}
            aria-controls="mobile-drawer"
            onClick={() => setOpen(!open)}
          >
            ☰
          </button>
          <Link to="/" className="brand" translate="no">
            <Bolt />
            <span className="brand-name">SEPCS</span>
          </Link>
          <span className="mobile-cur-page">{label}</span>
          <nav className="nav-tabs" aria-label="Điều hướng chính">
            {nav()}
          </nav>
          <div className="topbar-actions">
            <div className="live-status" aria-live="polite">
              <span className="live-dot" aria-hidden="true" />
              <span>
                {device.online
                  ? `${device.payload?.priorityLevel || "Trực tuyến"} · ${free ?? "—"}/4 trống`
                  : "Mất kết nối ESP8266/MQTT · dữ liệu cũ · ESP32 tự chạy cục bộ"}
              </span>
            </div>
            <button
              ref={bellRef}
              type="button"
              id="btn-notif-bell"
              className="notif-bell-btn"
              aria-label="Thông báo sự cố Popup"
              aria-expanded={alerts.popoverOpen}
              aria-controls="notif-popover"
              title="Thông báo sự cố Popup"
              onClick={() => setPopoverOpen()}
            >
              <svg
                viewBox="0 0 24 24"
                width="18"
                height="18"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
              >
                <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M14 21h-4" />
              </svg>
              <span
                className="notif-badge"
                hidden={alerts.unread + alerts.dbUnread === 0}
              >
                {alerts.unread + alerts.dbUnread > 99
                  ? "99+"
                  : alerts.unread + alerts.dbUnread}
              </span>
            </button>
            <Link
              to={session ? "/profile" : "/login"}
              className="auth-btn"
              aria-label={session ? "Hồ sơ" : "Sign in / Register"}
            >
              <svg
                viewBox="0 0 24 24"
                width="20"
                height="20"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
              >
                <circle cx="12" cy="12" r="10" />
                <circle cx="12" cy="9.2" r="2.7" />
                <path d="M6.3 20L8.4 14.6H15.6L17.7 20" />
              </svg>
              <span>
                {session ? session.profile?.full_name || "Hồ sơ" : "Sign in / Register"}
              </span>
            </Link>
            <button
              className="theme-btn"
              aria-label="Chuyển giao diện Sáng / Tối"
              aria-pressed={theme === "light"}
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
            >
              <span className="theme-icon" aria-hidden="true" />
              <span>{theme === "dark" ? "Sáng" : "Tối"}</span>
            </button>
          </div>
        </div>
      </header>
      <div
        className={"mobile-drawer-backdrop" + (open ? " is-open" : "")}
        onClick={() => setOpen(false)}
        aria-hidden="true"
      />
      <aside
        id="mobile-drawer"
        className={"mobile-drawer" + (open ? " is-open" : "")}
        aria-label="Menu điều hướng di động"
        aria-hidden={!open}
        inert={!open}
      >
        <div className="drawer-head">
          <span className="drawer-brand">
            <Bolt />
            SEPCS
          </span>
          <button
            className="drawer-close-btn"
            aria-label="Đóng menu"
            onClick={() => setOpen(false)}
          >
            ×
          </button>
        </div>
        <nav className="drawer-nav" aria-label="Danh mục trang">
          {nav(true)}
          {extras.map(([p, t]) => (
            <Link className="drawer-item" to={p} key={p}>
              {t}
            </Link>
          ))}
        </nav>
        <div className="drawer-foot">
          <div className="drawer-role-pill">
            Chế độ: {admin ? "Admin" : session ? "User" : "Khách (Guest)"}
          </div>
          <Link
            className="btn btn-nv btn-sm"
            to={session ? "/profile" : "/login"}
          >
            {session ? "Hồ sơ" : "Sign in / Register"}
          </Link>
        </div>
      </aside>
      {device.online &&
        (device.payload?.emergency ||
          device.payload?.latched ||
          device.payload?.priorityLevel === "P0") && (
          <div className="alert-bar" role="alert">
            <div className="wrap alert-row">
              <div className="alert-copy">
                <span className="alert-tag">CẢNH BÁO AN TOÀN</span>
                <span>
                  {tripLabel(device.payload)}
                </span>
              </div>
              {admin && (
                <Link to="/safety" className="btn btn-nv btn-sm">
                  Mở An toàn
                </Link>
              )}
            </div>
          </div>
        )}
      {device.online && device.payload?.camFusion === false && (
        <div className="occluded-banner" role="alert">
          <div className="wrap occluded-row">
            <span className="prio-badge is-p2 mono">P2 · FAIL-SAFE</span>
            <span>
              Mất tín hiệu Camera AI · ESP32 tự vận hành, sạc tối đa 50%.
            </span>
          </div>
        </div>
      )}
      {device.online &&
        device.payload?.camFusion &&
        device.payload?.camOccluded === true && (
          <div className="occluded-banner" role="alert">
            <div className="wrap occluded-row">
              <span className="prio-badge is-p2 mono">P2 · FAIL-SAFE</span>
              <span>
                Camera AI đang bị che · ESP32 tự vận hành, sạc tối đa 50%.
              </span>
            </div>
          </div>
        )}
      {!alerts.acknowledged && (
        <div
          id="os-notif-prompt-bar"
          className="os-notif-bar"
          role="region"
          aria-label="Quy tắc thông báo bắt buộc khi sạc"
        >
          <div className="wrap os-notif-row">
            <span className="os-notif-text">
              <strong>Cần bật thông báo khi sạc</strong> để nhận cảnh báo ngay
              khi <strong>sạc đầy</strong>, đỗ lệch, camera bị che hoặc có sự
              cố PCCC (P0–P3).
            </span>
            <div className="os-notif-actions">
              <button
                type="button"
                className="btn btn-nv btn-sm"
                onClick={() => acknowledgeAndEnableNotif()}
              >
                Tôi đã hiểu rồi
              </button>
            </div>
          </div>
        </div>
      )}
      {alerts.alignAlert && (
        <div className="align-reject-panel" role="alert">
          <div className="wrap">
            <div
              className={
                "align-reject-card" +
                (alerts.alignAlert.imageDataUrl ? "" : " is-text-only")
              }
            >
              {alerts.alignAlert.imageDataUrl && (
                <div className="align-reject-media">
                  <img
                    src={alerts.alignAlert.imageDataUrl}
                    alt={`Ảnh camera ô ${alerts.alignAlert.slotId} đỗ chưa đúng vạch`}
                    title="Bấm để phóng to ảnh"
                    style={{ cursor: "zoom-in" }}
                    onClick={() => setZoomImg(alerts.alignAlert.imageDataUrl)}
                  />
                  <span className="align-reject-chip mono">CAMERA AI</span>
                </div>
              )}
              <div className="align-reject-body">
                <div className="align-reject-head">
                  <span className="status-pill is-err">
                    YÊU CẦU ĐỖ ĐÚNG VỊ TRÍ
                  </span>
                  <span className="mono align-reject-time">
                    {alerts.alignAlert.timeText}
                  </span>
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    onClick={clearAlignAlert}
                  >
                    Đã xem
                  </button>
                </div>
                <h2>
                  Ô {alerts.alignAlert.slotId} ·{" "}
                  {alerts.alignAlert.alignmentLabel} — Vui lòng đỗ lại đúng vị
                  trí
                </h2>
                <p>{alerts.alignAlert.reason}</p>
                <div className="align-reject-steps mono">
                  <span>1. Tạm ngắt cấp điện sạc</span>
                  <span>2. Đỗ xe thẳng đúng giữa vạch sơn</span>
                  <span>3. Đỗ đúng & cắm dây để tự động sạc</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
      <main id="main-content">
        {[
          "/",
          "/parking",
          "/map",
          "/about",
          "/control",
          "/safety",
          "/telemetry",
          "/history",
          "/simulate",
        ].includes(location.pathname) ? (
          children
        ) : (
          <section className="page-view">
            <div className="wrap mvc-content">{children}</div>
          </section>
        )}
      </main>
      <footer className="site-footer">
        <div className="wrap footer-row">
          <div className="footer-brand">
            <Bolt />
            <span>SEPCS</span>
          </div>
          <div className="mvc-footer">
            {extras.map(([p, t]) => (
              <Link to={p} key={p}>
                {t}
              </Link>
            ))}
            {session && (
              <button className="btn btn-outline btn-sm" onClick={logout}>
                Đăng xuất
              </button>
            )}
            {error && <p role="alert">{error}</p>}
          </div>
        </div>
      </footer>
      <div
        ref={popoverRef}
        id="notif-popover"
        className="notif-popover"
        role="dialog"
        aria-label="Trung tâm thông báo Popup"
        hidden={!alerts.popoverOpen}
      >
        <div className="notif-pop-head">
          <strong>Thông báo sự cố</strong>
          <div className="notif-pop-actions">
            <button
              type="button"
              className="notif-link-btn"
              onClick={() => testPopupNotification()}
            >
              Thử popup
            </button>
            {alerts.items.length > 0 && (
              <button
                type="button"
                className="notif-link-btn"
                onClick={clearPopupItems}
              >
                Xóa tất cả
              </button>
            )}
            <button
              type="button"
              className="drawer-close-btn"
              aria-label="Đóng thông báo"
              onClick={() => setPopoverOpen(false)}
            >
              ×
            </button>
          </div>
        </div>
        <div className="notif-perm-bar">
          <div className="notif-perm-copy">
            <span className="notif-perm-title">
              Thông báo hệ thống (Windows / Điện thoại)
            </span>
            <span className="notif-perm-sub">
              {alerts.permission === "granted"
                ? "Đã bật · Popup web & hệ điều hành"
                : alerts.permission === "denied"
                  ? "Đang chặn ở trình duyệt · Popup web vẫn bật"
                  : alerts.permission === "unsupported"
                    ? "Trình duyệt không hỗ trợ OS · Popup web vẫn bật"
                    : "Bắt buộc khi sạc · Chưa cấp quyền OS"}
            </span>
          </div>
          {alerts.permission !== "granted" && (
            <div className="notif-perm-btns">
              <button
                type="button"
                className="btn btn-nv btn-sm"
                onClick={() => acknowledgeAndEnableNotif()}
              >
                Tôi đã hiểu rồi
              </button>
            </div>
          )}
        </div>
        <div className="notif-list">
          {!alerts.items.length ? (
            <div className="notif-empty">
              Chưa có thông báo sự cố mới trong phiên này.
            </div>
          ) : (
            alerts.items.map((item) => (
              <div
                key={item.id}
                className={`notif-item is-${item.severity}`}
              >
                <div className="notif-item-head">
                  <strong>
                    {item.slotLabel} · {item.title}
                  </strong>
                  <span className="notif-item-time mono">
                    {item.timeText}
                  </span>
                </div>
                <div className="notif-item-body">{item.body}</div>
              </div>
            ))
          )}
        </div>
        {session && (
          <div className="notif-pop-footer">
            <Link to="/alerts" onClick={() => setPopoverOpen(false)}>
              Xem lịch sử thông báo ({alerts.dbUnread} chưa đọc)
            </Link>
          </div>
        )}
      </div>
      <div
        id="live-popup-stack"
        className="live-popup-stack"
        aria-live="assertive"
        aria-atomic="true"
      >
        {alerts.activeHud && (
          <div
            key={alerts.activeHud.id}
            className={`live-popup-card is-${alerts.activeHud.severity}${alerts.hudLeaving ? " is-leaving" : ""}`}
            role="status"
            title={alerts.activeHud.body}
            style={{ "--hud-ttl": `${alerts.activeHud.ttlMs}ms` }}
            onClick={() => {
              dismissHud();
              setPopoverOpen(true);
            }}
          >
            <span className="live-popup-dot" aria-hidden="true" />
            <span className="live-popup-slot mono">
              {alerts.activeHud.slotLabel}
            </span>
            <span className="live-popup-title">{alerts.activeHud.title}</span>
            <span className="live-popup-meta mono">
              {alerts.activeHud.timeText.slice(0, 5)}
            </span>
            <button
              type="button"
              className="live-popup-close"
              aria-label="Đóng thông báo"
              onClick={(e) => {
                e.stopPropagation();
                dismissHud();
              }}
            >
              ×
            </button>
          </div>
        )}
      </div>
      {zoomImg && (
        <div
          id="photo-zoom-modal"
          className="photo-zoom-modal"
          role="dialog"
          aria-modal="true"
          aria-label="Phóng to ảnh cảnh báo đỗ lệch"
          onClick={() => setZoomImg("")}
        >
          <img src={zoomImg} alt="Ảnh phóng to ô đỗ chưa đúng vạch" />
        </div>
      )}
      {alerts.consentOpen && (
        <div
          className="auth-modal-backdrop mvc-auth"
          role="dialog"
          aria-modal="true"
          aria-labelledby="notif-consent-title"
        >
          <div className="auth-modal-card notif-consent-card">
            <div className="auth-modal-head">
              <h1 id="notif-consent-title">Thông báo bắt buộc khi sạc</h1>
            </div>
            <p className="notif-consent-body">
              Hệ thống SEPCS <strong>bắt buộc bật thông báo</strong> trong suốt
              quá trình sạc để cảnh báo tức thì khi <strong>sạc đầy</strong>, xe
              đỗ lệch/camera bị che (P2), lỗi cảm biến (P1), quá nhiệt/khí gas
              (P3) hoặc ngắt khẩn PCCC (P0).
            </p>
            <p className="text-muted">
              Khi bấm nút bên dưới, hệ thống sẽ xin quyền thông báo hệ điều hành
              (nếu trình duyệt hỏi) và tiếp tục bắt đầu sạc.
            </p>
            <button
              type="button"
              className="btn btn-nv notif-consent-btn"
              onClick={() => acknowledgeAndEnableNotif()}
            >
              Tôi đã hiểu rồi
            </button>
          </div>
        </div>
      )}
    </>
  );
}
