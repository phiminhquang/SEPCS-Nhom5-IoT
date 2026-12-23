import { notify } from "../services/notifications";
import AuthFrame from "../components/AuthFrame";
import React, { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api, setSession } from "../services/api";
export default function Login() {
  const [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const navigate = useNavigate(),
    location = useLocation();
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      const credentials = Object.fromEntries(new FormData(event.currentTarget));
      const result = await api("/auth/login", credentials);
      setSession(result);
      const { profile } = await api("/profile");
      setSession({ ...result, profile });
      notify.success("Đăng nhập thành công.");
      navigate(location.state?.from || "/parking", {
        replace: true,
        state: location.state?.slotId
          ? { slotId: location.state.slotId }
          : undefined,
      });
    } catch (error) {
      setSession(null);
      setMessage(error.message);
      notify.error(error.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <AuthFrame title="Đăng nhập SEPCS">
      <p>Đăng nhập để quản lý ô đỗ và phiên sạc của bạn.</p>
      <form className="panel" onSubmit={submit}>
        <label>
          Tên đăng nhập hoặc Email
          <input
            name="email"
            type="text"
            required
            autoComplete="username"
            maxLength="254"
          />
        </label>
        <label>
          Mật khẩu
          <input
            name="password"
            type="password"
            required
            autoComplete="current-password"
          />
        </label>
        <button disabled={busy}>
          {busy ? "Đang đăng nhập…" : "Đăng nhập"}
        </button>
        <p role="alert">{message}</p>
      </form>
      <p>
        <Link to="/signup" state={location.state}>
          Tạo tài khoản
        </Link>{" "}
        · <Link to="/forgot-password">Quên mật khẩu?</Link>
      </p>
    </AuthFrame>
  );
}
