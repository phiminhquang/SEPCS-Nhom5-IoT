import React from "react";
import { useNavigate } from "react-router-dom";
import AboutTemplate from "../original/AboutTemplate";
import { useDeviceState } from "../hooks/useDeviceState";
import { stationSafety } from "../services/safety";
export default function About() {
  const navigate = useNavigate(),
    device = useDeviceState();
  return (
    <AboutTemplate
      bindings={{
        "btn-about-go-parking": { onClick: () => navigate("/") },
        "ab-free": {
          children: device.online
            ? `${device.payload?.slots?.filter((s) => s.status === "EMPTY").length ?? "—"}/4`
            : "—/4",
        },
        "ab-state": (() => {
          const st = device.online ? stationSafety(device.payload) : { level: "unknown", label: "—" };
          return { children: st.label, className: `kpi-val is-safety-${st.level}` };
        })(),
      }}
    />
  );
}
