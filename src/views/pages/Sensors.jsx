import React, { useState } from "react";
import SensorsTemplate from "../original/SensorsTemplate";
import { useDeviceState } from "../hooks/useDeviceState";
import Camera from "./Camera";
import History from "./History";
export default function Sensors() {
  const device = useDeviceState(),
    [selected, setSelected] = useState("camera");
  const slots = device.payload?.slots || [];
  const sensors = [
    ["camera", "Camera AI", "Camera_Vision"],
    ["esp", "Mạch ESP", "ESP32 / ESP8266"],
    ["ultra", "Siêu âm", "HC-SR04"],
    ["temp", "Nhiệt độ", "DS18B20"],
    ["gas", "Khí", "MQ-2"],
  ];
  const unit = (name, value) => (
    <div className="sensor-unit-card is-muted" key={name}>
      <div className="kv-row">
        <span>{name}</span>
        <strong className="mono">{value ?? "—"}</strong>
      </div>
    </div>
  );
  const b = {
    "sen-health-pill": {
      children: device.online ? "Đã nhận telemetry" : "Chờ kết nối",
      className: "status-pill is-muted",
    },
    "sensor-grid": {
      children: sensors.map(([id, title, sub]) => (
        <button
          type="button"
          className={`sensor-card is-muted${selected === id ? " is-selected" : ""}`}
          key={id}
          onClick={() => setSelected(id)}
        >
          <div className="sensor-card-head">
            <strong>{title}</strong>
            <span className="status-pill is-muted">
              {device.online ? "Có telemetry" : "Chờ kết nối"}
            </span>
          </div>
          <span className="mono text-muted">{sub}</span>
        </button>
      )),
    },
    "sen-detail-title": {
      children: sensors
        .find((s) => s[0] === selected)
        ?.slice(1)
        .join(" · "),
    },
    "sen-detail-status": {
      children: device.online ? "Theo telemetry" : "Chưa có dữ liệu",
      className: "status-pill is-muted",
    },
    "sen-camera-panel": {
      hidden: selected !== "camera",
      children: (
        <div className="mvc-content">
          <Camera />
        </div>
      ),
    },
    "sen-esp-panel": {
      hidden: selected !== "esp",
      children: (
        <>
          <div className="sensor-units-grid is-single">
            {unit("Kết nối", device.online ? "Trực tuyến" : "Chưa trực tuyến")}
          </div>
          <p className="fusion-note mono">
            Kết nối MQTT, Supabase và Camera được cấu hình trong file .env của
            máy chủ.
          </p>
          <pre>
            {device.payload
              ? JSON.stringify(device.payload, null, 2)
              : "Chờ dữ liệu từ thiết bị"}
          </pre>
        </>
      ),
    },
    "sen-generic-panel": {
      hidden: ["camera", "esp"].includes(selected),
      children: (
        <div className="sensor-units-grid">
          {selected === "gas"
            ? unit(
                "MQ-2",
                device.online
                  ? (device.payload?.gas_pct ??
                      device.payload?.gas ??
                      device.payload?.gasPct)
                  : null,
              )
            : slots.length
              ? slots.map((s) =>
                  unit(
                    s.id,
                    device.online
                      ? selected === "temp"
                        ? `${s.tempC ?? s.temp_c ?? s.temperature ?? "—"} °C`
                        : s.occupied == null
                          ? "—"
                          : s.occupied
                            ? "Có xe"
                            : "Trống"
                      : null,
                  ),
                )
              : unit("Cảm biến", "Chờ dữ liệu")}
        </div>
      ),
    },
  };
  return (
    <>
      <SensorsTemplate bindings={b} />
      <div className="wrap mvc-content">
        <History kind="telemetry" title="Dữ liệu cảm biến" />
      </div>
    </>
  );
}
