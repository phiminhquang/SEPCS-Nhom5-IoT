import React, { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../services/api";
export default function ForgotPassword() {
  const [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const result = await api(
        "/auth/forgot-password",
        Object.fromEntries(new FormData(e.currentTarget)),
      );
      setMessage(result.message);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <h1>Khôi phục mật khẩu</h1>
      <form className="panel" onSubmit={submit}>
        <label>
          Email đăng ký
          <input name="email" type="email" required autoComplete="email" />
        </label>
        <button disabled={busy}>Gửi liên kết khôi phục</button>
        <p role="status">{message}</p>
        <Link to="/login">Quay lại đăng nhập</Link>
      </form>
    </>
  );
}
