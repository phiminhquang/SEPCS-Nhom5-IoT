import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, setSession } from "../services/api";
export default function AuthCallback() {
  const navigate = useNavigate(),
    started = useRef(false),
    [message, setMessage] = useState("Đang xác nhận liên kết…");
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const fragment = new URLSearchParams(window.location.hash.slice(1)),
      query = new URLSearchParams(window.location.search);
    const type = fragment.get("type") || query.get("type");
    const body = fragment.get("access_token")
      ? {
          access_token: fragment.get("access_token"),
          refresh_token: fragment.get("refresh_token"),
        }
      : { token_hash: query.get("token_hash"), type };
    history.replaceState(null, "", "/auth/callback");
    api("/auth/callback", body)
      .then(async (result) => {
        setSession(result);
        const { profile } = await api("/profile");
        setSession({ ...result, profile });
        navigate(type === "recovery" ? "/password" : "/parking", {
          replace: true,
        });
      })
      .catch((e) => {
        setSession(null);
        setMessage(e.message);
      });
  }, []);
  return (
    <>
      <h1>Xác nhận tài khoản</h1>
      <p role="status">{message}</p>
    </>
  );
}
