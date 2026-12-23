"""Kênh bắt tay trực tiếp tại biên (Edge-First Direct Handshake) giữa Camera_Vision và ESP32"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
try:
    from core.esp_status_codec import expand_status
except ImportError:  # chay truc tiep trong thu muc core
    from esp_status_codec import expand_status
from typing import Any, Callable, Dict, List, Optional, Tuple

DEFAULT_ESP_UDP_PORT = 18892
DEFAULT_CAM_DISCOVERY_PORT = 18893
DEFAULT_HANDSHAKE_TIMEOUT_SEC = 0.18
DEFAULT_DISCOVERY_INTERVAL_SEC = 2.0
DEFAULT_SYNC_HEARTBEAT_SEC = 1.0   # 22/12: ESP32 coi mat Camera sau 5s -> nhip tim 1s (du 4-5 goi UDP)
DEFAULT_PEER_TTL_SEC = 12.0


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def get_local_ipv4() -> str:
    """Lấy IPv4 mạng LAN/Wi-Fi đang hoạt động mà không gửi gói tin ra Internet."""
    sock: Optional[socket.socket] = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = str(sock.getsockname()[0] or "").strip()
        return ip if ip and not ip.startswith("127.") else ""
    except OSError:
        return ""
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def compute_lan_broadcast_ips(local_ip: str = "") -> List[str]:
    """Tính các địa chỉ broadcast LAN khả dĩ (/24, /21 cho mạng trường 10.x, và 255.255.255.255)."""
    targets: List[str] = []
    ip = (local_ip or get_local_ipv4()).strip()
    parts = ip.split(".")
    if len(parts) == 4:
        try:
            o0, o1, o2, _ = [int(p) for p in parts]
            if 0 <= o0 <= 255 and 0 <= o1 <= 255 and 0 <= o2 <= 255:
                b24 = f"{o0}.{o1}.{o2}.255"
                if b24 not in targets:
                    targets.append(b24)
                if o0 == 10:
                    b21 = f"{o0}.{o1}.{o2 | 0x07}.255"
                    if b21 not in targets:
                        targets.append(b21)
        except ValueError:
            pass
    if "255.255.255.255" not in targets:
        targets.append("255.255.255.255")
    return targets


def parse_host_port(raw: str, default_port: int = DEFAULT_ESP_UDP_PORT) -> Tuple[str, int]:
    """Tách IP/host và cổng UDP tùy chọn từ chuỗi cấu hình (vd: '192.168.1.50' hoặc '192.168.1.50:18892')."""
    text = str(raw or "").strip()
    if not text:
        return "", default_port
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0].strip()
    if ":" in text:
        host_part, port_part = text.rsplit(":", 1)
        try:
            port_val = int(port_part.strip())
            if 1 <= port_val <= 65535:
                return host_part.strip(), port_val
        except ValueError:
            pass
    return text, default_port


def extract_esp_flags_from_camera_payload(payload: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[str]]:
    """Chuyển payload Camera_Vision sang đúng 5 cờ đồng bộ ESP32 + lệnh Barie tự động (nếu bật)."""
    details = payload.get("details") or []
    raw_slots = payload.get("slots") or []
    cam_occluded = bool(payload.get("occluded", False))
    cam_occupied = [0, 0, 0, 0]
    cam_cables = [0, 0, 0, 0]
    cam_aligned = [1, 1, 1, 1]
    cam_align_code = [0, 0, 0, 0]
    cam_cable_code = [0, 0, 0, 0]

    if details:
        for idx in range(min(4, len(details))):
            d = details[idx] or {}
            occ = bool(d.get("occupied", False)) and not cam_occluded
            al = str(d.get("alignment", "NONE") or "NONE").upper()
            cb = str(d.get("cableState", "NONE") or "NONE").upper()
            cam_occupied[idx] = 1 if occ else 0
            is_bad_align = occ and al in ("TILTED", "MISALIGNED")
            cam_aligned[idx] = 0 if is_bad_align else 1
            if not occ:
                cam_align_code[idx] = 0
            elif al == "TILTED":
                cam_align_code[idx] = 2
            elif al == "MISALIGNED":
                cam_align_code[idx] = 3
            else:
                cam_align_code[idx] = 1
            if not cam_occluded:
                if cb == "CONNECTED" and occ and al == "ALIGNED":
                    cam_cables[idx] = 1
                    cam_cable_code[idx] = 2
                elif cb == "IN_SLOT_UNPLUGGED" and occ and al == "ALIGNED":
                    cam_cable_code[idx] = 1
    elif raw_slots and not cam_occluded:
        for idx in range(min(4, len(raw_slots))):
            occ = bool(raw_slots[idx])
            cam_occupied[idx] = 1 if occ else 0
            cam_align_code[idx] = 1 if occ else 0

    cam_pccc = bool(payload.get("pcccAlarm", False))
    ctrl_msg: Dict[str, Any] = {
        "camOccupied": cam_occupied,
        "camCable": cam_cables,
        "camAligned": cam_aligned,
        "camAlignCode": cam_align_code,
        "camCableCode": cam_cable_code,
        "camOccluded": cam_occluded,
        "camPccc": cam_pccc,
    }

    desired_gate: Optional[str] = None
    barrier_info = payload.get("barrier")
    if isinstance(barrier_info, dict) and barrier_info.get("enabled") and not cam_occluded:
        g_cmd = str(barrier_info.get("gateCommand", "") or "").upper()
        if g_cmd in ("OPEN", "CLOSED"):
            desired_gate = g_cmd

    return ctrl_msg, desired_gate


class EspEdgeLink:
    """Quản lý khám phá chủ động & bắt tay UDP trực tiếp Camera_Vision <-> ESP32 trên Wi-Fi LAN."""

    def __init__(
        self,
        esp_host: str = "",
        esp_port: int = DEFAULT_ESP_UDP_PORT,
        discovery_port: int = DEFAULT_CAM_DISCOVERY_PORT,
        handshake_timeout_sec: float = DEFAULT_HANDSHAKE_TIMEOUT_SEC,
        discovery_interval_sec: float = DEFAULT_DISCOVERY_INTERVAL_SEC,
        sync_heartbeat_sec: float = DEFAULT_SYNC_HEARTBEAT_SEC,
        peer_ttl_sec: float = DEFAULT_PEER_TTL_SEC,
        enable_broadcast: bool = True,
        on_status: Optional[Callable[[bool, str, Optional[float], str], None]] = None,
        on_esp_telemetry: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        raw_host = esp_host or os.environ.get("SEPCS_ESP32_LAN_IP", "")
        parsed_ip, parsed_port = parse_host_port(raw_host, default_port=int(esp_port or DEFAULT_ESP_UDP_PORT))
        self.configured_ip: str = parsed_ip
        self.configured_port: int = parsed_port
        self.discovery_port: int = int(discovery_port)
        self.handshake_timeout_sec: float = max(0.02, float(handshake_timeout_sec))
        self.discovery_interval_sec: float = max(0.3, float(discovery_interval_sec))
        self.sync_heartbeat_sec: float = max(0.5, float(sync_heartbeat_sec))
        self.peer_ttl_sec: float = max(3.0, float(peer_ttl_sec))
        self.enable_broadcast: bool = bool(enable_broadcast)
        self.on_status = on_status
        self.on_esp_telemetry = on_esp_telemetry
        self.enabled: bool = True

        self._lock = threading.Lock()
        self._discover_wake = threading.Event()
        self._running = False
        self._sock: Optional[socket.socket] = None
        self._beacon_sock: Optional[socket.socket] = None
        self._recv_thread: Optional[threading.Thread] = None
        self._beacon_thread: Optional[threading.Thread] = None
        self._discover_thread: Optional[threading.Thread] = None

        self.esp_ip: str = parsed_ip
        self.esp_port: int = parsed_port
        self.paired: bool = False
        self.last_rx_mono: float = 0.0
        self.last_rtt_ms: Optional[float] = None
        self.latest_esp_status: Optional[Dict[str, Any]] = None
        self.handshake_ok_count: int = 0
        self.handshake_timeout_count: int = 0
        self._consecutive_timeouts: int = 0

        self._sync_seq: int = 0
        self._pending_events: Dict[int, threading.Event] = {}
        self._pending_replies: Dict[int, Dict[str, Any]] = {}
        self._probe_sent_ts: Dict[int, float] = {}

        self._last_sync_sig: Optional[Tuple[Any, ...]] = None
        self._last_sync_mono: float = 0.0
        self._last_auto_gate_cmd: Optional[str] = None
        self._manual_gate_override_until: float = 0.0
        self._last_notified_state: Optional[Tuple[bool, str]] = None

    def configure(
        self,
        esp_host: Optional[str] = None,
        esp_port: Optional[int] = None,
        enabled: Optional[bool] = None,
    ) -> None:
        trigger = False
        with self._lock:
            if esp_host is not None:
                def_port = int(esp_port) if esp_port else self.configured_port
                new_ip, new_port = parse_host_port(esp_host, default_port=def_port)
                if new_ip != self.configured_ip or new_port != self.configured_port:
                    self.configured_ip = new_ip
                    self.configured_port = new_port
                    if new_ip:
                        self.esp_ip = new_ip
                        self.esp_port = new_port
                    else:
                        self.esp_ip = ""
                        self.paired = False
                    self._last_sync_sig = None
                    self._last_auto_gate_cmd = None
                    trigger = True
            elif esp_port is not None and 1 <= int(esp_port) <= 65535:
                self.configured_port = int(esp_port)
                if not self.paired:
                    self.esp_port = int(esp_port)
            if enabled is not None:
                self.enabled = bool(enabled)
                if self.enabled:
                    trigger = True
        if trigger:
            self._discover_wake.set()

    def apply_manual_gate_override(self, remaining_sec: float) -> None:
        """Tạm nhường quyền điều khiển Barie khi người dùng vừa bấm mở/đóng thủ công trên Web."""
        rem = float(remaining_sec or 0.0)
        with self._lock:
            if rem > 0.0:
                self._manual_gate_override_until = max(
                    self._manual_gate_override_until,
                    time.monotonic() + rem,
                )
            else:
                self._manual_gate_override_until = 0.0

    def trigger_discovery(self) -> None:
        """Chủ động quét tìm ESP32 ngay lập tức trên Wi-Fi LAN."""
        with self._lock:
            self._last_sync_sig = None
        self._discover_wake.set()

    def start(self) -> bool:
        with self._lock:
            if self._running:
                return True
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                except OSError:
                    pass
                sock.bind(("0.0.0.0", 0))
                sock.settimeout(0.25)
                self._sock = sock
            except OSError:
                self._sock = None
                return False

            if self.discovery_port > 0:
                try:
                    bsock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    bsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    bsock.bind(("0.0.0.0", self.discovery_port))
                    bsock.settimeout(0.35)
                    self._beacon_sock = bsock
                except OSError:
                    self._beacon_sock = None

            self._running = True
            self._recv_thread = threading.Thread(target=self._recv_loop, name="EspEdgeRecv", daemon=True)
            self._recv_thread.start()
            if self._beacon_sock is not None:
                self._beacon_thread = threading.Thread(target=self._beacon_loop, name="EspEdgeBeacon", daemon=True)
                self._beacon_thread.start()
            self._discover_thread = threading.Thread(target=self._discovery_loop, name="EspEdgeDiscover", daemon=True)
            self._discover_thread.start()

        self._discover_wake.set()
        return True

    def stop(self) -> None:
        with self._lock:
            self._running = False
            sock = self._sock
            bsock = self._beacon_sock
            self._sock = None
            self._beacon_sock = None
            recv_t = self._recv_thread
            beacon_t = self._beacon_thread
            disc_t = self._discover_thread
            self._recv_thread = None
            self._beacon_thread = None
            self._discover_thread = None
            for ev in self._pending_events.values():
                ev.set()
            self._pending_events.clear()
        self._discover_wake.set()
        for s in (sock, bsock):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
        for t in (recv_t, beacon_t, disc_t):
            if t is not None and t.is_alive():
                t.join(timeout=1.0)

    def _next_seq(self) -> int:
        with self._lock:
            self._sync_seq = (self._sync_seq % 1000000) + 1
            return self._sync_seq

    def _notify_status(self, force: bool = False) -> None:
        cb = self.on_status
        if cb is None:
            return
        with self._lock:
            paired = self.paired
            ip = self.esp_ip
            rtt = self.last_rtt_ms
            key = (paired, ip)
            if (not force) and self._last_notified_state == key:
                return
            self._last_notified_state = key
        msg = (
            f"Đã kết nối trực tiếp ESP32 ({ip})"
            if paired and ip
            else "Chưa kết nối ESP32 trên Wi-Fi LAN (:18892)"
        )
        try:
            cb(paired, ip, rtt, msg)
        except Exception:
            pass

    def _send_hello_to(self, target_ip: str, target_port: int) -> None:
        sock = self._sock
        if sock is None or not target_ip:
            return
        seq = self._next_seq()
        now_pc = time.perf_counter()
        with self._lock:
            self._probe_sent_ts[seq] = now_pc
            if len(self._probe_sent_ts) > 64:
                oldest = [k for k, _ in sorted(self._probe_sent_ts.items(), key=lambda kv: kv[1])[:-32]]
                for k in oldest:
                    self._probe_sent_ts.pop(k, None)
        pkt = json.dumps(
            {
                "type": "SEPCS_EDGE_HELLO",
                "from": "camera_vision",
                "proto": 1,
                "syncSeq": seq,
                "ts": int(time.time() * 1000),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        try:
            sock.sendto(pkt, (target_ip, int(target_port)))
        except OSError:
            pass

    def _broadcast_probe_once(self) -> None:
        with self._lock:
            if not self.enabled:
                return
            cfg_ip = self.configured_ip
            cfg_port = self.configured_port
            known_ip = self.esp_ip
            known_port = self.esp_port

        targets: List[Tuple[str, int]] = []
        if cfg_ip:
            targets.append((cfg_ip, cfg_port))
        if known_ip and (known_ip, known_port) not in targets:
            targets.append((known_ip, known_port))
        if self.enable_broadcast:
            for b_ip in compute_lan_broadcast_ips():
                pair = (b_ip, cfg_port or DEFAULT_ESP_UDP_PORT)
                if pair not in targets:
                    targets.append(pair)

        for t_ip, t_port in targets:
            self._send_hello_to(t_ip, t_port)

    def _discovery_loop(self) -> None:
        while self._running:
            self._discover_wake.wait(timeout=self.discovery_interval_sec)
            self._discover_wake.clear()
            if not self._running:
                break
            now_m = time.monotonic()
            need_probe = False
            stale_drop = False
            with self._lock:
                if not self.enabled:
                    continue
                age = (now_m - self.last_rx_mono) if self.last_rx_mono > 0 else 9999.0
                if self.paired and age > self.peer_ttl_sec:
                    self.paired = False
                    stale_drop = True
                if (not self.paired) or age > max(4.0, self.peer_ttl_sec * 0.5):
                    need_probe = True
            if stale_drop:
                self._notify_status(force=True)
            if need_probe:
                self._broadcast_probe_once()

    def _beacon_loop(self) -> None:
        while self._running:
            bsock = self._beacon_sock
            if bsock is None:
                break
            try:
                raw, addr = bsock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception:
                continue

            try:
                data = expand_status(json.loads(raw.decode("utf-8", errors="ignore")))
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            if str(data.get("type") or "").upper() != "SEPCS_ESP_BEACON":
                continue

            esp_ip = str(data.get("localIp") or (addr[0] if addr else "")).strip()
            esp_port = _safe_int(data.get("lanPort"), DEFAULT_ESP_UDP_PORT)
            if not esp_ip or esp_ip == "0.0.0.0" or "." not in esp_ip:
                continue
            if not (1 <= esp_port <= 65535):
                esp_port = DEFAULT_ESP_UDP_PORT

            with self._lock:
                if self.configured_ip and self.configured_ip != esp_ip:
                    continue
                self.esp_ip = esp_ip
                self.esp_port = esp_port
                self.last_rx_mono = time.monotonic()

            self._send_hello_to(esp_ip, esp_port)

    def _recv_loop(self) -> None:
        while self._running:
            sock = self._sock
            if sock is None:
                break
            try:
                raw, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception:
                continue

            try:
                data = expand_status(json.loads(raw.decode("utf-8", errors="ignore")))
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            board_str = str(data.get("board") or "").upper()
            if not (board_str.startswith("ESP") or isinstance(data.get("slots"), list)):
                continue

            now_m = time.monotonic()
            now_pc = time.perf_counter()
            seq = _safe_int(data.get("syncSeq"), 0)
            src_ip = str(addr[0]) if (addr and addr[0] and addr[0] != "0.0.0.0") else str(data.get("localIp") or "")
            lan_p = _safe_int(data.get("lanPort"), 0)
            if not (1 <= lan_p <= 65535):
                lan_p = _safe_int(addr[1] if (addr and len(addr) >= 2) else 0, DEFAULT_ESP_UDP_PORT) or DEFAULT_ESP_UDP_PORT

            matched_ev: Optional[threading.Event] = None
            status_changed = False
            with self._lock:
                if self.configured_ip and src_ip and src_ip != self.configured_ip:
                    continue
                was_paired = self.paired
                prev_ip = self.esp_ip
                if src_ip:
                    self.esp_ip = src_ip
                self.esp_port = lan_p
                self.paired = True
                self.last_rx_mono = now_m
                self._consecutive_timeouts = 0
                self.latest_esp_status = data
                if prev_ip and self.esp_ip != prev_ip:
                    self._last_auto_gate_cmd = None
                if seq > 0 and seq in self._probe_sent_ts:
                    probe_t0 = self._probe_sent_ts.pop(seq)
                    self.last_rtt_ms = round((now_pc - probe_t0) * 1000.0, 2)
                if seq > 0 and seq in self._pending_events:
                    self._pending_replies[seq] = data
                    matched_ev = self._pending_events.get(seq)
                status_changed = (not was_paired) or (prev_ip != self.esp_ip)

            if matched_ev is not None:
                matched_ev.set()
            if status_changed:
                self._notify_status(force=True)
            if self.on_esp_telemetry is not None:
                try:
                    self.on_esp_telemetry(data)
                except Exception:
                    pass

    def handshake_camera_payload(
        self,
        cam_payload: Dict[str, Any],
        *,
        force_sync: bool = False,
    ) -> Dict[str, Any]:
        """Thực hiện bắt tay biên trực tiếp Camera_Vision <-> ESP32 TRƯỚC khi đẩy lên Cloud Hub / Web."""
        now_m = time.monotonic()
        ctrl_msg, desired_gate = extract_esp_flags_from_camera_payload(cam_payload)

        with self._lock:
            enabled = self.enabled
            dst_ip = self.esp_ip or self.configured_ip
            dst_port = self.esp_port or self.configured_port or DEFAULT_ESP_UDP_PORT
            sock = self._sock
            paired = self.paired
            last_rx_age = (now_m - self.last_rx_mono) if self.last_rx_mono > 0 else 9999.0
            cached_esp = dict(self.latest_esp_status) if isinstance(self.latest_esp_status, dict) else None
            cached_rtt = self.last_rtt_ms

            send_auto_gate = False
            if desired_gate in ("OPEN", "CLOSED"):
                esp_actual_gate = ""
                if isinstance(self.latest_esp_status, dict):
                    acts = self.latest_esp_status.get("actuators")
                    if isinstance(acts, dict):
                        esp_actual_gate = str(acts.get("gate", "") or "").upper()
                gate_mismatch = (
                    esp_actual_gate in ("OPEN", "CLOSED")
                    and esp_actual_gate != desired_gate
                    and (now_m - self._last_sync_mono) >= 0.35
                )
                if now_m >= self._manual_gate_override_until and (
                    desired_gate != self._last_auto_gate_cmd or gate_mismatch
                ):
                    send_auto_gate = True

            sig = (
                tuple(ctrl_msg["camOccupied"]),
                tuple(ctrl_msg["camCable"]),
                tuple(ctrl_msg["camAligned"]),
                tuple(ctrl_msg["camAlignCode"]),
                tuple(ctrl_msg["camCableCode"]),
                bool(ctrl_msg["camOccluded"]),
                bool(ctrl_msg["camPccc"]),
            )
            need_wire_sync = (
                force_sync
                or send_auto_gate
                or (sig != self._last_sync_sig)
                or ((now_m - self._last_sync_mono) >= self.sync_heartbeat_sec)
            )

        if not enabled:
            return {"mode": "disabled", "synced": False, "rttMs": None}

        if sock is None:
            if not self.start():
                return {"mode": "socket_error", "synced": False, "rttMs": None}
            sock = self._sock

        if not dst_ip or sock is None:
            self._discover_wake.set()
            return {"mode": "discovering", "synced": False, "rttMs": None}

        if (not need_wire_sync) and paired and cached_esp is not None and last_rx_age < self.peer_ttl_sec:
            return {
                "mode": "direct_cam_esp_udp",
                "synced": True,
                "cached": True,
                "syncSeq": int(cached_esp.get("syncSeq") or 0),
                "rttMs": cached_rtt,
                "espIp": dst_ip,
                "espPort": dst_port,
                "gateSent": "",
                "espStatus": cached_esp,
            }

        seq = self._next_seq()
        ev = threading.Event()
        t0 = time.perf_counter()
        with self._lock:
            self._pending_events[seq] = ev
            self._pending_replies.pop(seq, None)
            self._probe_sent_ts[seq] = t0

        wire_msg = dict(ctrl_msg)
        wire_msg["type"] = "SEPCS_EDGE_SYNC"
        wire_msg["from"] = "camera_vision"
        wire_msg["syncSeq"] = seq
        if send_auto_gate and desired_gate in ("OPEN", "CLOSED"):
            wire_msg["gate"] = desired_gate
            wire_msg["source"] = "camera-auto-barrier"

        raw = json.dumps(wire_msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        try:
            sock.sendto(raw, (dst_ip, int(dst_port)))
        except OSError:
            with self._lock:
                self._pending_events.pop(seq, None)
                self._probe_sent_ts.pop(seq, None)
            self._discover_wake.set()
            return {"mode": "send_error", "synced": False, "rttMs": None, "espIp": dst_ip, "espPort": dst_port}

        got = ev.wait(self.handshake_timeout_sec)
        rtt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        with self._lock:
            self._pending_events.pop(seq, None)
            reply = self._pending_replies.pop(seq, None)
            if got and reply is not None:
                self.handshake_ok_count += 1
                self._consecutive_timeouts = 0
                self.last_rtt_ms = rtt_ms
                self._last_sync_sig = sig
                self._last_sync_mono = time.monotonic()
                if send_auto_gate and desired_gate in ("OPEN", "CLOSED"):
                    ack_gate = ""
                    if isinstance(reply, dict) and isinstance(reply.get("actuators"), dict):
                        ack_gate = str(reply["actuators"].get("gate", "") or "").upper()
                    if not ack_gate or ack_gate == desired_gate:
                        self._last_auto_gate_cmd = desired_gate
                    else:
                        self._last_auto_gate_cmd = ack_gate
                paired_ip = self.esp_ip or dst_ip
                paired_port = self.esp_port or dst_port
            else:
                self._probe_sent_ts.pop(seq, None)
                self.handshake_timeout_count += 1
                self._consecutive_timeouts += 1
                dropped = False
                if self._consecutive_timeouts >= 3 and (time.monotonic() - self.last_rx_mono) > self.peer_ttl_sec:
                    if self.paired:
                        self.paired = False
                        self._last_auto_gate_cmd = None
                        dropped = True
                paired_ip = dst_ip
                paired_port = dst_port

        if got and reply is not None:
            self._notify_status(force=False)
            return {
                "mode": "direct_cam_esp_udp",
                "synced": True,
                "syncSeq": seq,
                "rttMs": rtt_ms,
                "espIp": paired_ip,
                "espPort": paired_port,
                "gateSent": desired_gate if send_auto_gate else "",
                "espStatus": reply,
            }

        if dropped:
            self._notify_status(force=True)
            self._discover_wake.set()
        return {
            "mode": "direct_timeout",
            "synced": False,
            "syncSeq": seq,
            "rttMs": rtt_ms,
            "espIp": paired_ip,
            "espPort": paired_port,
            "gateSent": "",
        }

    def snapshot(self) -> Dict[str, Any]:
        now_m = time.monotonic()
        with self._lock:
            age_sec = round(now_m - self.last_rx_mono, 2) if self.last_rx_mono > 0 else None
            return {
                "enabled": self.enabled,
                "paired": self.paired,
                "espIp": self.esp_ip,
                "espPort": self.esp_port,
                "lastRttMs": self.last_rtt_ms,
                "lastRxAgeSec": age_sec,
                "okCount": self.handshake_ok_count,
                "timeoutCount": self.handshake_timeout_count,
            }
