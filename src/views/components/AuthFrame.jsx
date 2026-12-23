import React, { useEffect, useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
export default function AuthFrame({ title, signup = false, children }) {
  const navigate = useNavigate(),
    dialog = useRef(null),
    close = useRef(null);
  useEffect(() => {
    const previous = document.activeElement;
    close.current?.focus();
    const key = (e) => {
      if (e.key === "Escape") navigate("/");
      if (e.key !== "Tab") return;
      const controls = [
        ...dialog.current.querySelectorAll(
          'a,button,input,select,textarea,[tabindex="0"]',
        ),
      ].filter((el) => !el.disabled && el.getClientRects().length);
      const first = controls[0],
        last = controls.at(-1);
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last?.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first?.focus();
      }
    };
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("keydown", key);
      previous?.focus();
    };
  }, [navigate]);
  return (
    <div
      className="auth-modal-backdrop mvc-auth"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
      ref={dialog}
    >
      <div className="auth-modal-card">
        <div className="auth-modal-head">
          <div>
            <span className="about-eyebrow mono">
              SEPCS · GUEST &lt; USER &lt; ADMIN
            </span>
            <h1 id="auth-modal-title">{title}</h1>
          </div>
          <button
            ref={close}
            className="drawer-close-btn"
            aria-label="Đóng hộp thoại"
            onClick={() => navigate("/")}
          >
            ×
          </button>
        </div>
        <div
          className="auth-tabs"
          role="tablist"
          aria-label="Chọn đăng nhập hoặc đăng ký"
        >
          <Link
            to="/login"
            className={"auth-tab" + (!signup ? " is-active" : "")}
            role="tab"
            aria-selected={!signup}
          >
            Sign in
          </Link>
          <Link
            to="/signup"
            className={"auth-tab" + (signup ? " is-active" : "")}
            role="tab"
            aria-selected={signup}
          >
            Register
          </Link>
        </div>
        <div className="mvc-content">{children}</div>
      </div>
    </div>
  );
}
