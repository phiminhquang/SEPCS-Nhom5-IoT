import React, { useEffect, useState } from "react";
import { api } from "../services/api";
export default function Camera() {
  const [data, setData] = useState(null),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const load = () =>
      Promise.all([
        api("/camera/health"),
        api("/camera/slots"),
        api("/camera/photos"),
      ])
        .then(([health, slots, photos]) => {
          if (active) {
            setData({ health, slots, photos: photos.data });
            setError("");
          }
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    load();
    const timer = setInterval(load, 5000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);
  return (
    <>
      <h1>Camera AI</h1>
      <p>Trạng thái từ dịch vụ Python tại bãi đỗ.</p>
      {error && <p role="alert">{error}</p>}
      {data?.photos?.map((photo) => (
        <article className="panel" key={photo.slotId}>
          <h2>Ảnh từ chối sạc · {photo.slotId}</h2>
          <p>{photo.reason}</p>
          {photo.imageDataUrl ? (
            <img
              className="camera-photo"
              src={photo.imageDataUrl}
              alt={"Ảnh đỗ lệch tại " + photo.slotId}
            />
          ) : (
            <p>Chưa có ảnh từ camera.</p>
          )}
        </article>
      ))}
      <div className="panel">
        <pre>
          {data ? JSON.stringify(data, null, 2) : "Đang chờ dữ liệu Camera AI…"}
        </pre>
      </div>
    </>
  );
}
