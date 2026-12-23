import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, setSession, getSession } from "../services/api";
export default function ChangePassword() {
  const [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const current = getSession();
      const data = await api("/auth/password", {
        ...Object.fromEntries(new FormData(e.currentTarget)),
      });
      const active = getSession();
      if (!active || active.user?.id !== current?.user?.id) return;
      setSession({ ...active, ...data });
      navigate("/profile", { replace: true });
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <h1>Đổi mật khẩu</h1>
      <form className="panel" onSubmit={submit}>
        <label>
          Mật khẩu mới
          <input
            name="password"
            type="password"
            minLength="6"
            maxLength="128"
            required
            autoComplete="new-password"
          />
        </label>
        <label>
          Nhập lại mật khẩu
          <input
            name="confirm_password"
            type="password"
            required
            autoComplete="new-password"
          />
        </label>
        <button disabled={busy}>Lưu mật khẩu</button>
        <p role="alert">{message}</p>
      </form>
    </>
  );
}
