"""Cầu nối biên cho Camera_Vision."""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import cv2  # type: ignore
except Exception:
    cv2 = None

try:
    from .esp_edge_link import DEFAULT_ESP_UDP_PORT, EspEdgeLink
except Exception:
    DEFAULT_ESP_UDP_PORT = 18892
    EspEdgeLink = None  # type: ignore

SLOT_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("Slot 1", "A01"),
    ("Slot 2", "A02"),
    ("Slot 3", "A03"),
    ("Slot 4", "A04"),
)

VALID_ALIGNMENTS = {"NONE", "ALIGNED", "TILTED", "MISALIGNED"}
VALID_CABLE_STATES = {"NONE", "IN_SLOT_UNPLUGGED", "CONNECTED"}
# Chong gui anh P2 lien tuc: phai lech on dinh moi chup, gui xong nghi quan sat, xoa anh khi da dung on dinh
P2_PHOTO_STABLE_SEC = 3.0     # O phai lech/cheo lien tuc >= 3s moi chup anh
P2_PHOTO_COOLDOWN_SEC = 30.0  # Gui xong 1 anh -> nghi quan sat 30s (doi lech <-> cheo khong gui lai)
P2_CLEAR_STABLE_SEC = 3.0     # Xe do dung / roi o on dinh >= 3s moi xoa anh
DEFAULT_LOCAL_SERVERS = ("http://127.0.0.1:18891", "http://127.0.0.1:18890")


def normalize_charger_code(raw: Any) -> Optional[str]:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    upper = text.upper()
    m = re.search(r"(?:^|[^0-9])0*([12])(?=$|[^0-9])", upper)
    if m:
        return f"EV{m.group(1)}"
    return text[:16]


def derive_gate_quad(
    slot_pts_dict: Dict[str, List[List[float]]],
    h_frame: int,
    w_frame: int,
    explicit_gate: Optional[List[List[float]]] = None,
) -> Optional[List[List[int]]]:
    """Tạo tứ giác vùng Cổng ra/vào ngay phía lối đi trước hàng 4 ô đỗ (hoặc lấy từ cấu hình)."""
    if explicit_gate and len(explicit_gate) == 4:
        return [[int(round(p[0])), int(round(p[1]))] for p in explicit_gate]
    ref = slot_pts_dict.get("Slot 2") or slot_pts_dict.get("Slot 3")
    if not ref or len(ref) != 4:
        ref = next((pts for pts in slot_pts_dict.values() if len(pts) == 4), None)
    if not ref:
        return None
    pts_y = sorted(ref, key=lambda p: float(p[1]))
    top_pair = sorted(pts_y[:2], key=lambda p: float(p[0]))
    bot_pair = sorted(pts_y[2:], key=lambda p: float(p[0]))
    tl, tr = top_pair[0], top_pair[1]
    bl, br = bot_pair[0], bot_pair[1]
    vx = ((bl[0] - tl[0]) + (br[0] - tr[0])) * 0.5
    vy = ((bl[1] - tl[1]) + (br[1] - tr[1])) * 0.5
    if abs(vx) + abs(vy) < 12.0:
        return None

    def clamp_pt(px: float, py: float) -> List[int]:
        return [
            max(4, min(w_frame - 5, int(round(px)))),
            max(4, min(h_frame - 5, int(round(py)))),
        ]

    g_tl = clamp_pt(bl[0] + 0.08 * vx, bl[1] + 0.08 * vy)
    g_tr = clamp_pt(br[0] + 0.08 * vx, br[1] + 0.08 * vy)
    g_bl = clamp_pt(bl[0] + 0.68 * vx, bl[1] + 0.68 * vy)
    g_br = clamp_pt(br[0] + 0.68 * vx, br[1] + 0.68 * vy)
    if abs(g_bl[1] - g_tl[1]) + abs(g_bl[0] - g_tl[0]) < 24:
        return None
    return [g_tl, g_bl, g_br, g_tr]


def build_camera_payload(
    slots_dict: Dict[str, Dict[str, Any]],
    *,
    is_locked: bool = True,
    occluded: bool = False,
    pccc_alarm: bool = False,
    gate_occupied: bool = False,
    barrier_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    details: List[Dict[str, Any]] = []
    bits: List[int] = []

    for src_name, slot_id in SLOT_PAIRS:
        info = slots_dict.get(src_name) or slots_dict.get(slot_id) or {}
        occupied = bool(info.get("occupied", False)) and not occluded
        raw_align = str(info.get("alignment", "NONE") or "NONE").upper()
        alignment = raw_align if (occupied and raw_align in VALID_ALIGNMENTS and raw_align != "NONE") else (
            "ALIGNED" if occupied else "NONE"
        )

        raw_cable = str(
            info.get("cable_state")
            or ("CONNECTED" if info.get("cable_connected") else "NONE")
        ).upper()
        cable_state = (
            raw_cable
            if (
                not occluded
                and raw_cable in VALID_CABLE_STATES
                and (raw_cable != "CONNECTED" or (occupied and alignment == "ALIGNED"))
            )
            else "NONE"
        )
        cable_charger = (
            normalize_charger_code(info.get("cable_charger"))
            if (occupied and cable_state == "CONNECTED")
            else None
        )

        raw_conf = info.get("car_det_score") or info.get("car_confidence") or 0.0
        try:
            confidence = round(max(0.0, min(1.0, float(raw_conf))), 3) if occupied else 0.0
        except (TypeError, ValueError):
            confidence = 0.0

        raw_enc = info.get("encroached_by")
        enc_map = dict(SLOT_PAIRS)
        encroached_by = (
            enc_map.get(str(raw_enc), str(raw_enc))
            if (not occupied and not occluded and raw_enc)
            else None
        )

        bits.append(1 if occupied else 0)
        details.append(
            {
                "id": slot_id,
                "occupied": occupied,
                "alignment": alignment,
                "cableState": cable_state,
                "cableCharger": cable_charger,
                "encroachedBy": encroached_by,
                "confidence": confidence,
                "settling": bool(info.get("settling", False)),
            }
        )

    barrier_payload: Optional[Dict[str, Any]] = None
    barrier_has_car = False
    if isinstance(barrier_state, dict):
        b_cnt = int(barrier_state.get("beforeCount", 0) or 0)
        u_cnt = int(barrier_state.get("underCount", 0) or 0)
        a_cnt = int(barrier_state.get("afterCount", 0) or 0)
        barrier_has_car = (b_cnt + u_cnt + a_cnt) > 0
        barrier_payload = {
            "enabled": bool(barrier_state.get("enabled", False)),
            "gateCommand": str(barrier_state.get("gateCommand", "CLOSED") or "CLOSED").upper(),
            "statusCode": str(barrier_state.get("statusCode", "IDLE_CLOSED") or "IDLE_CLOSED"),
            "statusText": str(barrier_state.get("statusText", "") or ""),
            "direction": str(barrier_state.get("direction", "NONE") or "NONE").upper(),
            "carZone": str(barrier_state.get("carZone", "NONE") or "NONE").upper(),
            "lotFullDenied": bool(barrier_state.get("lotFullDenied", False)),
            "beforeCount": b_cnt,
            "underCount": u_cnt,
            "afterCount": a_cnt,
            "armVisualState": str(barrier_state.get("armVisualState", "CALIBRATING") or "CALIBRATING").upper(),
            "armVerified": bool(barrier_state.get("armVerified", False)),
            "armMismatch": bool(barrier_state.get("armMismatch", False)),
            "armStatusText": str(barrier_state.get("armStatusText", "") or ""),
        }

    out_payload: Dict[str, Any] = {
        "source": "camera-vision",
        "locked": bool(is_locked),
        "occluded": bool(occluded),
        "pcccAlarm": bool(pccc_alarm),
        "gateOccupied": (bool(gate_occupied) or barrier_has_car) and not occluded,
        "slots": bits,
        "details": details,
    }
    if barrier_payload is not None:
        out_payload["barrier"] = barrier_payload
    return out_payload


def extract_slot_roi(frame: Any, points: Any) -> Optional[Tuple[Any, List[Tuple[float, float]]]]:
    """Cắt nhanh đúng vùng ô đỗ từ khung hình camera đang ghi trực tiếp + trả tọa độ tương đối 4 đỉnh."""
    if frame is None or not points or len(points) < 3:
        return None
    try:
        h, w = frame.shape[:2]
        pts_scaled = [(float(p[0]), float(p[1])) for p in points]
        xs_raw = [p[0] for p in pts_scaled]
        ys_raw = [p[1] for p in pts_scaled]
        if (w > 0 and h > 0) and (max(xs_raw) > (w + 2.0) or max(ys_raw) > (h + 2.0)):
            sx = float(w) / 1920.0
            sy = float(h) / 1080.0
            pts_scaled = [(px * sx, py * sy) for px, py in pts_scaled]
        xs = [p[0] for p in pts_scaled]
        ys = [p[1] for p in pts_scaled]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        bw = max(20.0, x1 - x0)
        bh = max(20.0, y1 - y0)

        pad_x = max(16, int(round(bw * 0.14)))
        pad_top = max(16, int(round(bh * 0.12)))
        pad_bot = max(44, int(round(bh * 0.24)))

        cx0 = max(0, int(round(x0)) - pad_x)
        cy0 = max(0, int(round(y0)) - pad_top)
        cx1 = min(w, int(round(x1)) + pad_x)
        cy1 = min(h, int(round(y1)) + pad_bot)
        if cx1 - cx0 < 24 or cy1 - cy0 < 24:
            return None
        rel_pts = [(px - cx0, py - cy0) for px, py in pts_scaled]
        return frame[cy0:cy1, cx0:cx1].copy(), rel_pts
    except Exception:
        return None


def encode_roi_zoom_data_url(
    roi: Any,
    *,
    rel_points: Optional[List[Tuple[float, float]]] = None,
    slot_num: int = 0,
    alignment: str = "",
    target_w: int = 280,
    quality: int = 48,
) -> str:
    """Nén nhẹ cận cảnh khung hình camera thật đang ghi (~4.5–6 KB JPEG) kèm viền nét đứt & nhãn OSD sắc nét."""
    if cv2 is None or roi is None:
        return ""
    try:
        rh, rw = roi.shape[:2]
        if rw < 16 or rh < 16:
            return ""
        scale = float(target_w) / float(rw)
        new_h = max(48, int(round(rh * scale)))
        zoomed = cv2.resize(roi, (target_w, new_h), interpolation=cv2.INTER_LINEAR)

        al_up = str(alignment or "").upper()
        if al_up in ("TILTED", "MISALIGNED"):
            is_tilted = al_up == "TILTED"
            border_bgr = (0, 215, 255) if is_tilted else (40, 40, 240)
            if rel_points and len(rel_points) >= 3:
                spts = [(int(round(px * scale)), int(round(py * scale))) for px, py in rel_points]
                n = len(spts)
                for idx_p in range(n):
                    p1 = spts[idx_p]
                    p2 = spts[(idx_p + 1) % n]
                    dist = max(1.0, ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2) ** 0.5)
                    steps = max(4, int(dist // 12))
                    for k in range(0, steps, 2):
                        t0 = k / float(steps)
                        t1 = min(1.0, (k + 1) / float(steps))
                        a = (int(p1[0] + (p2[0] - p1[0]) * t0), int(p1[1] + (p2[1] - p1[1]) * t0))
                        b = (int(p1[0] + (p2[0] - p1[0]) * t1), int(p1[1] + (p2[1] - p1[1]) * t1))
                        cv2.line(zoomed, a, b, border_bgr, 2, cv2.LINE_AA)

            zh, zw = zoomed.shape[:2]
            bar_h = 26
            lbl = (
                f"Slot {slot_num}: [DO CHEO - CAN CHINH THANG]"
                if is_tilted
                else f"Slot {slot_num}: [DO LECH VACH!]"
            )
            cv2.rectangle(zoomed, (0, zh - bar_h), (zw, zh), (14, 14, 16), -1)
            cv2.rectangle(zoomed, (0, zh - bar_h), (zw - 1, zh - 1), border_bgr, 1)
            cv2.putText(
                zoomed,
                lbl,
                (6, zh - 8),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.37,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )

        ok, buf = cv2.imencode(
            ".jpg",
            zoomed,
            [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)],
        )
        if not ok:
            return ""
        return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")
    except Exception:
        return ""


def crop_slot_zoom_data_url(
    frame: Any,
    points: Any,
    *,
    slot_num: int = 0,
    alignment: str = "",
    target_w: int = 280,
    quality: int = 48,
) -> str:
    """Cắt và nén nhẹ cận cảnh đúng ô đỗ từ khung hình đang ghi trực tiếp thành Data URL JPEG siêu nhẹ."""
    extracted = extract_slot_roi(frame, points)
    if extracted is None:
        return ""
    roi, rel_pts = extracted
    return encode_roi_zoom_data_url(
        roi,
        rel_points=rel_pts,
        slot_num=slot_num,
        alignment=alignment,
        target_w=target_w,
        quality=quality,
    )


def _payload_signature(payload: Dict[str, Any]) -> Tuple[Any, ...]:
    b = payload.get("barrier") if isinstance(payload.get("barrier"), dict) else {}
    return (
        payload.get("locked"),
        payload.get("occluded"),
        payload.get("pcccAlarm"),
        payload.get("gateOccupied"),
        (
            b.get("enabled"),
            b.get("gateCommand"),
            b.get("statusCode"),
            b.get("carZone"),
            b.get("lotFullDenied"),
        ),
        tuple(
            (
                d.get("occupied"),
                d.get("alignment"),
                d.get("cableState"),
                d.get("cableCharger"),
            )
            for d in payload.get("details", [])
        ),
    )


def _has_explicit_port(raw: str) -> bool:
    val = (raw or "").strip().rstrip("/")
    if not val:
        return False
    if "://" in val:
        val = val.split("://", 1)[1]
    host_part = val.split("/", 1)[0]
    return ":" in host_part


def normalize_server_url(raw: str) -> str:
    val = (raw or "").strip().rstrip("/")
    if not val:
        return ""
    if not val.startswith(("http://", "https://")):
        val = f"http://{val}"
    host_part = val.split("://", 1)[1].split("/", 1)[0]
    if val.startswith("http://") and ":" not in host_part:
        val = val.replace(host_part, f"{host_part}:18891", 1)
    return val


class SepcsWebBridge:
    """Luồng nền thuần Biên (Edge-Only State Sync + Event-Only P2 Photo Alert)."""

    def __init__(
        self,
        server_url: str = "",
        device_token: str = "",
        heartbeat_sec: float = 3.0,
        on_status: Optional[Callable[[bool, str, str], None]] = None,
        esp_lan_ip: str = "",
        esp_lan_port: int = DEFAULT_ESP_UDP_PORT,
        enable_direct_esp: bool = True,
        edge_link: Optional[Any] = None,
        on_edge_status: Optional[Callable[[bool, str, Optional[float], str], None]] = None,
        on_esp_telemetry: Optional[Callable[[Dict[str, Any]], None]] = None,
        enable_p2_photo_alert: bool = True,
    ) -> None:
        raw_url = server_url or os.environ.get("EV_SERVER_URL", "")
        self._explicit_has_port = _has_explicit_port(raw_url)
        self.server_url = normalize_server_url(raw_url)
        self.device_token = (device_token or os.environ.get("EV_DEVICE_TOKEN", "")).strip()
        self.heartbeat_sec = max(1.5, float(heartbeat_sec))
        self.on_status = on_status
        self.enabled = True
        self.enable_p2_photo_alert = bool(enable_p2_photo_alert)

        self._lock = threading.Lock()
        self._http_lock = threading.Lock()
        self._wake = threading.Event()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._latest_payload: Optional[Dict[str, Any]] = None
        self._pending_rois: Dict[str, Any] = {}
        self._pending_clears: set[str] = set()
        self._inflight_alerts: set[str] = set()
        self._alerted_slots: Dict[str, Tuple[str, float]] = {}
        self._last_sent_sig: Optional[Tuple[Any, ...]] = None
        self._last_sent_at: float = 0.0
        self._last_edge_sig: Optional[Tuple[Any, ...]] = None
        self._last_edge_at: float = 0.0
        self._next_hub_retry_at: float = 0.0
        self._last_snap_at: Dict[str, float] = {}
        self._p2_bad_since: Dict[str, float] = {}    # Bat dau lech lien tuc
        self._p2_good_since: Dict[str, float] = {}   # Bat dau dung / trong lien tuc
        self._preferred_base: Optional[str] = None
        self._last_ok: Optional[bool] = None
        self._last_endpoint: str = ""
        self._http_conn: Optional[http.client.HTTPConnection] = None
        self._http_conn_key: Tuple[str, int] = ("", 0)
        self.p2_photo_sent_count: int = 0
        self.p2_photo_clear_count: int = 0

        if edge_link is not None:
            self.edge_link = edge_link
            self._owns_edge_link = False
        elif enable_direct_esp and EspEdgeLink is not None:
            self.edge_link = EspEdgeLink(
                esp_host=esp_lan_ip,
                esp_port=esp_lan_port,
                on_status=on_edge_status,
                on_esp_telemetry=on_esp_telemetry,
            )
            self._owns_edge_link = True
        else:
            self.edge_link = None
            self._owns_edge_link = False

    def configure(
        self,
        server_url: str = "",
        device_token: Optional[str] = None,
        enabled: Optional[bool] = None,
        esp_lan_ip: Optional[str] = None,
        enable_direct_esp: Optional[bool] = None,
    ) -> None:
        with self._lock:
            new_has_port = _has_explicit_port(server_url)
            new_url = normalize_server_url(server_url)
            if new_url != self.server_url or new_has_port != self._explicit_has_port:
                self.server_url = new_url
                self._explicit_has_port = new_has_port
                self._preferred_base = None
                self._last_sent_sig = None
                self._next_hub_retry_at = 0.0
            if device_token is not None:
                new_tok = device_token.strip()
                if new_tok != self.device_token:
                    self.device_token = new_tok
                    self._last_sent_sig = None
            if enabled is not None:
                self.enabled = bool(enabled)
        if self.edge_link is not None and (esp_lan_ip is not None or enable_direct_esp is not None):
            self.edge_link.configure(esp_host=esp_lan_ip, enabled=enable_direct_esp)
        self._wake.set()

    def trigger_esp_discovery(self) -> None:
        if self.edge_link is not None:
            self.edge_link.trigger_discovery()

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        if self.edge_link is not None and self._owns_edge_link:
            self.edge_link.start()
        self._thread = threading.Thread(target=self._loop, name="SepcsWebBridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._wake.set()
        if self.edge_link is not None and self._owns_edge_link:
            self.edge_link.stop()
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive():
            t.join(timeout=1.5)
        self._close_http_conn()

    def _close_http_conn_locked(self) -> None:
        conn = self._http_conn
        self._http_conn = None
        self._http_conn_key = ("", 0)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def _close_http_conn(self) -> None:
        with self._http_lock:
            self._close_http_conn_locked()

    def publish(
        self,
        slots_dict: Dict[str, Dict[str, Any]],
        *,
        is_locked: bool = True,
        occluded: bool = False,
        pccc_alarm: bool = False,
        gate_occupied: bool = False,
        live_frame: Any = None,
        barrier_state: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._lock:
            enabled_now = self.enabled
            enable_p2 = self.enable_p2_photo_alert
        if not enabled_now:
            return
        payload = build_camera_payload(
            slots_dict,
            is_locked=is_locked,
            occluded=occluded,
            pccc_alarm=pccc_alarm,
            gate_occupied=gate_occupied,
            barrier_state=barrier_state,
        )
        sig = _payload_signature(payload)
        now_m = time.monotonic()
        with self._lock:
            changed = sig != self._last_edge_sig
            alerted_copy = dict(self._alerted_slots)
            inflight_copy = set(self._inflight_alerts)
            last_snap_copy = dict(self._last_snap_at)

        queued_rois: Dict[str, Any] = {}
        queued_clears: List[str] = []
        cleared_snap_ids: List[str] = []
        updated_snap_ts: Dict[str, float] = {}
        if enable_p2 and not occluded:
            for idx_pair, (src_name, slot_id) in enumerate(SLOT_PAIRS, start=1):
                info = slots_dict.get(src_name) or slots_dict.get(slot_id) or {}
                occ = bool(info.get("occupied", False))
                al = str(info.get("alignment", "NONE") or "NONE").upper()
                if occ and al in ("TILTED", "MISALIGNED"):
                    self._p2_good_since.pop(slot_id, None)
                    bad_t0 = self._p2_bad_since.setdefault(slot_id, now_m)
                    prev_entry = alerted_copy.get(slot_id)
                    last_t = last_snap_copy.get(slot_id, 0.0)
                    need_photo = (
                        slot_id not in inflight_copy
                        and (now_m - bad_t0) >= P2_PHOTO_STABLE_SEC
                        and (prev_entry is None or (now_m - prev_entry[1]) >= P2_PHOTO_COOLDOWN_SEC)
                        and (last_t == 0.0 or (now_m - last_t) >= P2_PHOTO_COOLDOWN_SEC)
                    )
                    if need_photo and live_frame is not None:
                        extracted = extract_slot_roi(live_frame, info.get("points"))
                        if extracted is not None:
                            roi_img, rel_pts = extracted
                            queued_rois[slot_id] = (roi_img, rel_pts, idx_pair, al)
                            updated_snap_ts[slot_id] = now_m
                elif not occ or al == "ALIGNED":
                    self._p2_bad_since.pop(slot_id, None)
                    good_t0 = self._p2_good_since.setdefault(slot_id, now_m)
                    if (now_m - good_t0) >= P2_CLEAR_STABLE_SEC:
                        cleared_snap_ids.append(slot_id)
                        if slot_id in alerted_copy or slot_id in inflight_copy:
                            queued_clears.append(slot_id)
        elif enable_p2 and occluded:
            for _src_name, slot_id in SLOT_PAIRS:
                cleared_snap_ids.append(slot_id)
                if slot_id in alerted_copy or slot_id in inflight_copy:
                    queued_clears.append(slot_id)

        with self._lock:
            self._latest_payload = payload
            for sid in cleared_snap_ids:
                self._last_snap_at.pop(sid, None)
            if updated_snap_ts:
                self._last_snap_at.update(updated_snap_ts)
            if queued_rois:
                self._pending_rois.update(queued_rois)
                for sid in queued_rois:
                    self._pending_clears.discard(sid)
            if queued_clears:
                for sid in queued_clears:
                    self._pending_rois.pop(sid, None)
                    self._pending_clears.add(sid)
            elif not occluded:
                for _src_name, sid in SLOT_PAIRS:
                    info = slots_dict.get(_src_name) or slots_dict.get(sid) or {}
                    occ = bool(info.get("occupied", False))
                    al = str(info.get("alignment", "NONE") or "NONE").upper()
                    if (not occ) or al == "ALIGNED":
                        self._pending_rois.pop(sid, None)
        if changed or queued_rois or queued_clears:
            self._wake.set()

    def _candidate_bases(self) -> List[str]:
        with self._lock:
            explicit = self.server_url
            has_port = self._explicit_has_port
            pref = self._preferred_base
        if explicit:
            base = explicit.rstrip("/")
            if has_port:
                return [base]
            scheme, rest = base.split("://", 1)
            host_only = rest.split("/", 1)[0].split(":", 1)[0]
            if scheme == "https":
                return [base]
            bases = [
                f"{scheme}://{host_only}:18891",
                f"{scheme}://{host_only}:18890",
                f"{scheme}://{host_only}",
            ]
            if pref in bases:
                bases.remove(pref)
                bases.insert(0, pref)
            return bases
        bases = list(DEFAULT_LOCAL_SERVERS)
        if pref in bases:
            bases.remove(pref)
            bases.insert(0, pref)
        return bases

    def _post_json_endpoint(self, base_url: str, endpoint_path: str, payload: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        parsed = urllib.parse.urlparse(base_url.rstrip("/"))
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
            "Connection": "keep-alive",
        }
        with self._lock:
            tok = self.device_token
        if tok:
            headers["Authorization"] = f"Bearer {tok}"

        if parsed.scheme == "http" and parsed.hostname:
            host = parsed.hostname
            port = parsed.port or 80
            path = f"{parsed.path.rstrip('/')}{endpoint_path}"
            req_timeout = 0.7 if host in ("127.0.0.1", "localhost") else 1.5
            with self._http_lock:
                for attempt in range(2):
                    try:
                        if self._http_conn is None or self._http_conn_key != (host, port):
                            self._close_http_conn_locked()
                            self._http_conn = http.client.HTTPConnection(host, port, timeout=req_timeout)
                            self._http_conn_key = (host, port)
                        conn = self._http_conn
                        if conn.sock is None:
                            conn.connect()
                            if conn.sock is not None:
                                try:
                                    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                                except OSError:
                                    pass
                        conn.request("POST", path, body=body, headers=headers)
                        resp = conn.getresponse()
                        raw = resp.read().decode("utf-8", errors="ignore")
                        if 200 <= resp.status < 300:
                            data = json.loads(raw) if raw else {}
                            return bool(data.get("ok", data.get("accepted", True))), (data if isinstance(data, dict) else {})
                        return False, {}
                    except (http.client.HTTPException, OSError, TimeoutError):
                        self._close_http_conn_locked()
                        if attempt == 1:
                            raise
                return False, {}

        url = f"{base_url.rstrip('/')}{endpoint_path}"
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=1.5) as resp:
            if 200 <= resp.status < 300:
                raw = resp.read().decode("utf-8", errors="ignore")
                data = json.loads(raw) if raw else {}
                return bool(data.get("ok", data.get("accepted", True))), (data if isinstance(data, dict) else {})
        return False, {}

    def _post_once_json(self, base_url: str, payload: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        return self._post_json_endpoint(base_url, "/api/camera-slots", payload)

    def _post_once(self, base_url: str, payload: Dict[str, Any]) -> bool:
        ok, _ = self._post_once_json(base_url, payload)
        return ok

    def _send_p2_snapshot_event(self, snap_payload: Dict[str, Any]) -> bool:
        """Chỉ gửi đúng sự kiện ảnh P2 đỗ lệch (hoặc xóa ảnh) lên Hub (/api/camera-snapshot)."""
        sent_base = ""
        last_err = ""
        for base in self._candidate_bases():
            try:
                ok_post, _ = self._post_json_endpoint(base, "/api/camera-snapshot", snap_payload)
                if ok_post:
                    sent_base = base
                    break
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError) as exc:
                last_err = str(exc)
        if sent_base:
            with self._lock:
                self._preferred_base = sent_base
                self._next_hub_retry_at = 0.0
            self._notify(True, sent_base, f"Đã gửi ảnh cảnh báo P2 ({sent_base})")
            return True
        with self._lock:
            self._next_hub_retry_at = time.monotonic() + 3.0
        self._notify(False, "", last_err or "Chờ Hub nhận ảnh P2")
        return False

    def _notify(self, ok: bool, endpoint: str, msg: str) -> None:
        if self._last_ok == ok and self._last_endpoint == endpoint:
            return
        self._last_ok = ok
        self._last_endpoint = endpoint
        if self.on_status is not None:
            try:
                self.on_status(ok, endpoint, msg)
            except Exception:
                pass

    def _loop(self) -> None:
        while self._running:
            self._wake.wait(timeout=0.35)
            self._wake.clear()
            if not self._running or not self.enabled:
                continue

            now = time.monotonic()
            with self._lock:
                payload = dict(self._latest_payload) if self._latest_payload is not None else None
                pending_rois = dict(self._pending_rois) if self._pending_rois else {}
                pending_clears = list(self._pending_clears) if self._pending_clears else []
                self._pending_rois.clear()
                self._pending_clears.clear()
                last_edge_sig = self._last_edge_sig
                last_edge_at = self._last_edge_at
                next_hub_retry = self._next_hub_retry_at

            if payload is not None and self.edge_link is not None:
                sig = _payload_signature(payload)
                edge_hb = getattr(self.edge_link, "sync_heartbeat_sec", 2.5)
                edge_changed = sig != last_edge_sig
                if edge_changed or ((now - last_edge_at) >= edge_hb):
                    edge_res = self.edge_link.handshake_camera_payload(
                        payload,
                        force_sync=edge_changed,
                    )
                    now_done = time.monotonic()
                    edge_ok = isinstance(edge_res, dict) and bool(edge_res.get("synced"))
                    with self._lock:
                        self._last_edge_at = now_done
                        if edge_ok:
                            self._last_edge_sig = sig
                            self._last_sent_sig = sig
                            self._last_sent_at = now_done

            if not self.enable_p2_photo_alert or (not pending_rois and not pending_clears):
                continue

            if time.monotonic() < next_hub_retry:
                with self._lock:
                    for sid in pending_clears:
                        self._pending_clears.add(sid)
                    for sid, item in pending_rois.items():
                        self._pending_rois.setdefault(sid, item)
                continue

            roi_items = list(pending_rois.items())
            for r_idx, (slot_id, item) in enumerate(roi_items):
                roi_img, rel_pts, s_num, al_code = item
                b64 = encode_roi_zoom_data_url(
                    roi_img,
                    rel_points=rel_pts,
                    slot_num=s_num,
                    alignment=al_code,
                )
                if not b64:
                    continue
                with self._lock:
                    self._inflight_alerts.add(slot_id)
                try:
                    ok_snap = self._send_p2_snapshot_event(
                        {
                            "slotId": slot_id,
                            "alignment": al_code,
                            "cleared": False,
                            "imageDataUrl": b64,
                        }
                    )
                finally:
                    with self._lock:
                        self._inflight_alerts.discard(slot_id)
                if ok_snap:
                    with self._lock:
                        self._alerted_slots[slot_id] = (al_code, time.monotonic())
                        self.p2_photo_sent_count += 1
                else:
                    with self._lock:
                        for rem_sid, rem_item in roi_items[r_idx:]:
                            self._pending_rois.setdefault(rem_sid, rem_item)
                    break

            for c_idx, slot_id in enumerate(pending_clears):
                ok_clr = self._send_p2_snapshot_event(
                    {
                        "slotId": slot_id,
                        "cleared": True,
                    }
                )
                if ok_clr:
                    with self._lock:
                        self._alerted_slots.pop(slot_id, None)
                        self.p2_photo_clear_count += 1
                else:
                    with self._lock:
                        for rem_sid in pending_clears[c_idx:]:
                            self._pending_clears.add(rem_sid)
                    break
