import { useEffect, useState } from "react";
import { io } from "socket.io-client";
import { api, base } from "../services/api";
export function useDeviceState() {
  const [state, setState] = useState({ online: false, payload: null });
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const accept = (data) => {
      if (active) {
        data = {
          ...data,
          online:
            data.online &&
            !data.retained &&
            (!Number.isFinite(data.receivedAt) ||
              Date.now() - data.receivedAt < 15000),
        };
        setState((previous) =>
          (previous.receivedAt || 0) > (data.receivedAt || 0) ? previous : data,
        );
        setError("");
      }
    };
    let pending = false;
    const load = () => {
      if (pending) return;
      pending = true;
      return api("/state")
        .then(accept)
        .catch((e) => {
          if (active) {
            setError(e.message);
            setState((value) => ({ ...value, online: false }));
          }
        })
        .finally(() => {
          pending = false;
        });
    };
    load();
    const socket = io(base || undefined);
    socket.on("device:state", accept);
    const timer = setInterval(load, 5000);
    const freshness = setInterval(() => {
      if (active)
        setState((value) =>
          value.online &&
          Number.isFinite(value.receivedAt) &&
          Date.now() - value.receivedAt >= 15000
            ? { ...value, online: false }
            : value,
        );
    }, 1000);
    return () => {
      active = false;
      clearInterval(timer);
      clearInterval(freshness);
      socket.disconnect();
    };
  }, []);
  return { ...state, error };
}
