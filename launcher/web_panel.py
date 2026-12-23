#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lightweight Edge WebView2 child window controlled by SEPCS Launcher over stdin/stdout."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import threading


def _emit(line: str) -> None:
    try:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="SEPCS Embedded WebView2 Panel")
    parser.add_argument("--url", default="http://127.0.0.1:3001/")
    parser.add_argument("--title", default="SEPCS Web App")
    parser.add_argument("--storage", default="")
    parser.add_argument("--detached", action="store_true")
    parser.add_argument("--parent-pid", type=int, default=0)
    args = parser.parse_args()

    # Match CustomTkinter's PROCESS_PER_MONITOR_DPI_AWARE (2) so screen coordinates align 1:1 on 125%/150% DPI displays.
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                import ctypes
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    try:
        import webview
    except Exception as exc:
        _emit(f"ERR:pywebview unavailable: {exc}")
        return 2

    storage_path = None
    if args.storage:
        p = pathlib.Path(args.storage)
        p.mkdir(parents=True, exist_ok=True)
        storage_path = str(p)

    window = webview.create_window(
        args.title,
        args.url,
        width=1120,
        height=740,
        x=0 if not args.detached else None,
        y=0 if not args.detached else None,
        frameless=not args.detached,
        easy_drag=False,
        draggable=False,
        shadow=bool(args.detached),
        hidden=not args.detached,
        background_color="#0B1120",
        text_select=True,
    )

    handle_sent = threading.Event()
    closing = threading.Event()
    desired_visible = [bool(args.detached)]
    desired_bounds = [None]  # Optional tuple (x, y, w, h)
    perm_hooked_ctrls = set()
    perm_hooked_core = [False]
    perm_refs = []

    def _grant_notifications() -> None:
        if perm_hooked_core[0]:
            return
        try:
            native = window.native
            if native is None or getattr(native, "IsDisposed", False):
                return

            def _apply() -> None:
                if perm_hooked_core[0] or getattr(native, "IsDisposed", False):
                    return
                try:
                    from urllib.parse import urlsplit
                    from Microsoft.Web.WebView2.Core import (
                        CoreWebView2PermissionKind,
                        CoreWebView2PermissionState,
                    )
                except Exception:
                    return

                def _attach_core(core) -> None:
                    if core is None or perm_hooked_core[0]:
                        return
                    try:
                        def _on_perm(_sender, e) -> None:
                            try:
                                kind = getattr(e, "PermissionKind", None)
                                if (
                                    kind != CoreWebView2PermissionKind.Notifications
                                    and str(kind or "") != "Notifications"
                                ):
                                    return
                                uri = str(getattr(e, "Uri", "") or "")
                                parsed = urlsplit(uri)
                                if (
                                    parsed.scheme == "http"
                                    and parsed.hostname in ("127.0.0.1", "localhost")
                                    and parsed.port
                                ):
                                    e.State = CoreWebView2PermissionState.Allow
                                    try:
                                        e.SavesInProfile = True
                                    except Exception:
                                        pass
                            except Exception:
                                pass

                        core.PermissionRequested += _on_perm
                        perm_refs.append(_on_perm)
                        perm_hooked_core[0] = True
                    except Exception as exc:
                        _emit(f"WARN:perm:{exc}")

                def _walk(parent) -> None:
                    controls = getattr(parent, "Controls", None)
                    if controls is None:
                        return
                    for ctrl in controls:
                        if perm_hooked_core[0]:
                            return
                        core = getattr(ctrl, "CoreWebView2", None)
                        if core is not None:
                            _attach_core(core)
                            if perm_hooked_core[0]:
                                return
                        if hasattr(ctrl, "CoreWebView2InitializationCompleted"):
                            try:
                                cid = int(ctrl.GetHashCode())
                            except Exception:
                                cid = id(ctrl)
                            if cid not in perm_hooked_ctrls:
                                perm_hooked_ctrls.add(cid)
                                try:
                                    def _on_init(_sender, _e, c=ctrl) -> None:
                                        _attach_core(getattr(c, "CoreWebView2", None))

                                    ctrl.CoreWebView2InitializationCompleted += _on_init
                                    perm_refs.append(_on_init)
                                except Exception:
                                    pass
                        _walk(ctrl)

                _walk(native)

            if getattr(native, "InvokeRequired", False):
                from System import Action
                native.BeginInvoke(Action(_apply))
            else:
                _apply()
        except Exception as exc:
            _emit(f"WARN:perm:{exc}")

    def _set_form_visible(visible: bool, force_refresh: bool = False, bounds=None) -> None:
        desired_visible[0] = bool(visible)
        if bounds is not None:
            desired_bounds[0] = bounds
        try:
            native = window.native
            if native is None or getattr(native, "IsDisposed", False):
                return

            def _apply() -> None:
                try:
                    if getattr(native, "IsDisposed", False):
                        return
                    if visible:
                        b = desired_bounds[0]
                        if b is not None:
                            try:
                                bx, by, bw, bh = int(b[0]), int(b[1]), int(b[2]), int(b[3])
                                if bw >= 120 and bh >= 80:
                                    native.SetBounds(bx, by, bw, bh)
                            except Exception:
                                pass
                        # WinForms WebView2 pauses CoreWebView2Controller.IsVisible while Form/Control.Visible is False.
                        # Toggle Visible / Show on the WinForms UI thread so WebView2 paints instead of staying solid black.
                        if not bool(getattr(native, "Visible", False)):
                            native.Show()
                        elif force_refresh:
                            native.Show()
                        if b is not None:
                            try:
                                bx, by, bw, bh = int(b[0]), int(b[1]), int(b[2]), int(b[3])
                                if bw >= 120 and bh >= 80:
                                    native.SetBounds(bx, by, bw, bh)
                            except Exception:
                                pass
                        try:
                            for ctrl in native.Controls:
                                if not bool(getattr(ctrl, "Visible", False)):
                                    ctrl.Visible = True
                                ctrl.Show()
                                ctrl.PerformLayout()
                                ctrl.Invalidate()
                        except Exception:
                            pass
                        native.PerformLayout()
                        native.Refresh()
                    else:
                        if bool(getattr(native, "Visible", False)):
                            native.Hide()
                except Exception as exc:
                    _emit(f"WARN:vis:{exc}")

            if getattr(native, "InvokeRequired", False):
                from System import Action
                native.BeginInvoke(Action(_apply))
            else:
                _apply()
        except Exception as exc:
            _emit(f"WARN:vis:{exc}")

    def _emit_handle_from_native(native) -> None:
        if handle_sent.is_set() or native is None:
            return
        try:
            if getattr(native, "IsDisposed", False):
                return
            h_obj = getattr(native, "Handle", None)
            if h_obj is not None:
                hwnd = int(h_obj.ToInt64())
                if hwnd:
                    handle_sent.set()
                    _emit(f"HWND:{hwnd}")
        except Exception as exc:
            _emit(f"WARN:handle:{exc}")

    def _report_handle() -> None:
        if handle_sent.is_set():
            return
        try:
            native = window.native
            if native is None or getattr(native, "IsDisposed", False):
                return
            # Never touch WinForms Handle off the UI thread
            if getattr(native, "InvokeRequired", False):
                from System import Action
                native.BeginInvoke(Action(lambda: _emit_handle_from_native(native)))
            else:
                _emit_handle_from_native(native)
        except Exception as exc:
            _emit(f"WARN:handle:{exc}")

    def _on_ready() -> None:
        _report_handle()
        _grant_notifications()

    def _on_loaded() -> None:
        _report_handle()
        _grant_notifications()
        if desired_visible[0]:
            _set_form_visible(True, force_refresh=True)
        try:
            cur = window.get_current_url() or ""
            if cur:
                _emit(f"URL:{cur}")
        except Exception:
            pass

    def _on_closing() -> None:
        closing.set()
        _emit("CLOSED")

    def _poll_handle() -> None:
        import time

        for _ in range(120):
            if closing.is_set() or handle_sent.is_set():
                return
            _report_handle()
            time.sleep(0.05)

    def _stdin_loop() -> None:
        try:
            for raw in sys.stdin:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                cmd = str(msg.get("cmd") or "")
                try:
                    if cmd == "navigate":
                        url = str(msg.get("url") or "").strip()
                        if url:
                            window.load_url(url)
                    elif cmd == "reload":
                        window.evaluate_js("window.location.reload()")
                    elif cmd == "back":
                        window.evaluate_js("window.history.back()")
                    elif cmd == "forward":
                        window.evaluate_js("window.history.forward()")
                    elif cmd == "show":
                        b = None
                        if all(k in msg for k in ("x", "y", "w", "h")):
                            b = (msg["x"], msg["y"], msg["w"], msg["h"])
                        _set_form_visible(True, force_refresh=bool(msg.get("force", True)), bounds=b)
                    elif cmd == "hide":
                        _set_form_visible(False)
                    elif cmd in ("set_docked", "pin", "notify_pos"):
                        pass
                    elif cmd == "close":
                        closing.set()
                        window.destroy()
                        return
                except Exception as exc:
                    _emit(f"WARN:{cmd}:{exc}")
        except Exception:
            pass
        finally:
            # Parent closed stdin -> exit cleanly so no orphan webview remains.
            if not closing.is_set():
                closing.set()
                try:
                    window.destroy()
                except Exception:
                    os._exit(0)

    window.events.loaded += _on_loaded
    window.events.shown += _on_ready
    window.events.initialized += _on_ready
    window.events.closing += _on_closing

    threading.Thread(target=_poll_handle, daemon=True).start()
    threading.Thread(target=_stdin_loop, daemon=True).start()

    try:
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=storage_path,
        )
    except Exception as exc:
        _emit(f"ERR:start:{exc}")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
