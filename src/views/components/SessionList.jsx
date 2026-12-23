import React, { useEffect, useState } from "react";
import { api, setSession } from "../services/api";
export default function SessionList() {
  const [rows, setRows] = useState([]),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const load = () =>
    api("/auth/sessions")
      .then((result) => {
        setRows(result.data);
        setError("");
      })
      .catch((e) => setError(e.message));
  useEffect(() => {
    load();
  }, []);
  async function revoke(id) {
    setBusy(true);
    try {
      const result = await api("/auth/revoke-session", { sessionId: id });
      if (result.current) {
        setSession(null);
        return;
      }
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel">
      <h2>Phiên đăng nhập</h2>
      {error && <p role="alert">{error}</p>}
      <div className="table">
        <table>
          <thead>
            <tr>
              <th>Phiên</th>
              <th>Đăng nhập lúc</th>
              <th>Hết hạn</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>{row.current ? "Phiên hiện tại" : row.id.slice(0, 8)}</td>
                <td>{new Date(row.created_at).toLocaleString("vi-VN")}</td>
                <td>{new Date(row.expires_at).toLocaleString("vi-VN")}</td>
                <td>
                  <button disabled={busy} onClick={() => revoke(row.id)}>
                    Đăng xuất phiên
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
