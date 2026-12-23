import React, { useEffect, useState } from "react";
import { api, getSession, setSession } from "../services/api";
export default function Users() {
  const [rows, setRows] = useState([]),
    [q, setQ] = useState(""),
    [error, setError] = useState("");
  const load = () =>
    api("/users?q=" + encodeURIComponent(q))
      .then((d) => {
        setRows(d.data);
        setError("");
      })
      .catch((e) => setError(e.message));
  useEffect(() => {
    load();
  }, []);
  async function change(user, role) {
    try {
      await api("/users/role", { userId: user.id, role });
      if (user.id === getSession().user.id) {
        const { profile } = await api("/profile");
        setSession({ ...getSession(), profile });
      }
      await load();
    } catch (e) {
      setError(e.message);
    }
  }
  return (
    <>
      <h1>Quản lý tài khoản</h1>
      <form
        className="search-form"
        onSubmit={(e) => {
          e.preventDefault();
          load();
        }}
      >
        <label>
          Tìm theo họ tên, email hoặc tên đăng nhập
          <input
            value={q}
            maxLength="100"
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <button>Tìm kiếm</button>
      </form>
      {error && <p role="alert">{error}</p>}
      <div className="panel table">
        <table>
          <thead>
            <tr>
              <th>Họ tên</th>
              <th>Email</th>
              <th>Vai trò</th>
              <th>Đổi quyền</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((u) => (
              <tr key={u.id}>
                <td>{u.full_name}</td>
                <td>{u.email}</td>
                <td>{u.role}</td>
                <td>
                  <button
                    onClick={() =>
                      change(u, u.role === "admin" ? "user" : "admin")
                    }
                  >
                    {u.role === "admin"
                      ? "Chuyển thành người dùng"
                      : "Cấp quyền quản trị"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
