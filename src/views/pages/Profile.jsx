import SessionList from "../components/SessionList";
import { Link } from "react-router-dom";
import React, { useState } from "react";
import { useSession } from "../hooks/useSession";
import { api, setSession, getSession } from "../services/api";
import { notify } from "../services/notifications";
export default function Profile() {
  const session = useSession();
  const [profile, setProfile] = useState(session.profile),
    [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const { full_name, notify_email, alert_email, watched_slot } = profile;
      const result = await api(
        "/profile",
        { full_name, notify_email, alert_email, watched_slot },
        { method: "PATCH" },
      );
      setProfile(result.profile);
      const current = getSession();
      if (current?.user?.id === session.user.id)
        setSession({ ...current, profile: result.profile });
      setMessage("Đã lưu hồ sơ.");
      notify.success("Đã lưu hồ sơ.");
    } catch (e) {
      setMessage(e.message);
      notify.error(e.message);
    } finally {
      setBusy(false);
    }
  }
  const field = (key, value) => setProfile((p) => ({ ...p, [key]: value }));
  return (
    <>
      <h1>Hồ sơ của bạn</h1>
      <p>
        <Link to="/password">Đổi mật khẩu</Link>
      </p>
      <form className="panel" onSubmit={submit}>
        <p>
          {profile.email} ·{" "}
          {profile.role === "admin" ? "Quản trị viên" : "Người dùng"}
        </p>
        <label>
          Họ và tên
          <input
            value={profile.full_name}
            maxLength="120"
            onChange={(e) => field("full_name", e.target.value)}
          />
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={profile.notify_email}
            onChange={(e) => field("notify_email", e.target.checked)}
          />
          Nhận email cảnh báo qua Python Hub
        </label>
        <label>
          Email nhận cảnh báo
          <input
            type="email"
            value={profile.alert_email}
            onChange={(e) => field("alert_email", e.target.value)}
          />
        </label>
        <label>
          Ô đỗ theo dõi
          <select
            value={profile.watched_slot}
            onChange={(e) => field("watched_slot", e.target.value)}
          >
            {["ALL", "A01", "A02", "A03", "A04"].map((id) => (
              <option key={id} value={id}>
                {id === "ALL" ? "Tất cả" : id}
              </option>
            ))}
          </select>
        </label>
        <button disabled={busy}>Lưu hồ sơ</button>
        <p role="status">{message}</p>
      </form>
      <SessionList />
    </>
  );
}
