import { commandAckLabel } from "../services/sessionMetrics";
import React, { useEffect, useState } from "react";
import { api } from "../services/api";
export default function Commands() {
  const [rows, setRows] = useState([]),
    [error, setError] = useState(""),
    [note, setNote] = useState(""),
    [busy, setBusy] = useState(false);
  const load = () =>
    api("/commands")
      .then((d) => {
        setRows(d.data);
        setError("");
      })
      .catch((e) => setError(e.message));
  useEffect(() => {
    load();
  }, []);
  async function review(command) {
    setBusy(true);
    try {
      await api("/commands/review", {
        commandId: command.id,
        expected: command.dispatch_state,
        note,
      });
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <h1>Đối chiếu lệnh thiết bị</h1>
      <p>
        Đối chiếu lệnh chưa rõ kết quả với trạng thái hiện tại. Thao tác này ghi
        nhận việc kiểm tra, không gửi lại lệnh hoặc xác nhận ACK từ firmware.
      </p>
      <button onClick={load}>Làm mới</button>
      <label>
        Ghi chú đối chiếu
        <textarea
          value={note}
          maxLength="500"
          onChange={(e) => setNote(e.target.value)}
          required
        />
      </label>
      {error && <p role="alert">{error}</p>}
      <div className="panel table">
        <table>
          <thead>
            <tr>
              <th>Thời gian</th>
              <th>Ô đỗ</th>
              <th>Yêu cầu</th>
              <th>Trạng thái gửi</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id}>
                <td>{new Date(c.created_at).toLocaleString("vi-VN")}</td>
                <td>{c.payload.slotId || "Toàn bãi"}</td>
                <td>
                  {c.payload.pillarState ||
                    c.payload.action ||
                    JSON.stringify(c.payload)}
                </td>
                <td>
                  {c.dispatch_state}
                  <br />
                  <small>{commandAckLabel(c)}</small>
                </td>
                <td>
                  {["QUEUED", "SENDING", "UNKNOWN"].includes(
                    c.dispatch_state,
                  ) ? (
                    <button
                      disabled={busy || !note.trim()}
                      onClick={() => review(c)}
                    >
                      Đối chiếu và đóng lệnh
                    </button>
                  ) : (
                    c.review_note || "—"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
