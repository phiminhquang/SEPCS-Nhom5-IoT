import React from "react";
import { Navigate, useLocation } from "react-router-dom";
import { getAuthError, restoreSession } from "../services/api";
import { useSession, useAuthStatus } from "../hooks/useSession";
export default function RequireAuth({ children, admin = false }) {
  const session = useSession();
  const status = useAuthStatus();
  const location = useLocation();
  if (status === "loading")
    return <p role="status">Đang khôi phục phiên đăng nhập…</p>;
  if (status === "error")
    return (
      <section className="panel">
        <p role="alert">{getAuthError()}</p>
        <button onClick={restoreSession}>Thử lại kết nối</button>
      </section>
    );
  if (!session)
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (admin && session.profile?.role !== "admin")
    return (
      <section className="panel">
        <h1>Quyền truy cập</h1>
        <p>Trang này yêu cầu tài khoản quản trị.</p>
      </section>
    );
  return children;
}
