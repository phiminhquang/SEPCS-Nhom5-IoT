"""
sepcs_cloud_hub.py — Cổng hợp nhất 5 lớp: Camera AI <-> EMQX Cloud <-> ESP32 <-> Supabase <-> Web SEPCS
========================================================================================================
Chạy 100% bằng thư viện chuẩn Python 3 (KHÔNG cần pip install paho-mqtt!).

Chức năng:
  1. Lắng nghe HTTP cổng 18891 (cổng mặc định số 1 mà Camera_Vision tự đẩy sang):
     - POST /api/camera-slots  : nhận kết quả YOLO/OpenCV từ Camera_Vision (không cần sửa Camera_Vision)
     - GET  /api/camera-slots  : trả trạng thái Camera mới nhất cho LAN
     - GET  /api/hub/health    : kiểm tra tình trạng Camera AI, EMQX, ESP32 LWT, Supabase
     - GET  /                  : phục vụ luôn giao diện Web SEPCS tại http://127.0.0.1:18891/
  2. Kết nối EMQX Cloud Serverless (MQTT 3.1.1 over TLS :8883):
     - Đẩy dữ liệu Camera AI lên topic `sepcs/v1/lot1/camera` (retained) để Web ở mọi nơi xem realtime.
     - Gửi lệnh đồng bộ trạng thái cắm dây sạc (`camCable`) + cờ PCCC (`camPccc`) sang ESP32 qua `sepcs/v1/lot1/control`
       để đầu đo nhiệt độ súng sạc & công suất sạc trên mạch thật chỉ bật khi Camera xác nhận đã cắm dây!
     - Nhận dữ liệu thực tế từ ESP32 tại `sepcs/v1/lot1/status` và `sepcs/v1/lot1/lwt`.
  3. Hợp nhất dữ liệu (Sensor Fusion) & ghi Supabase PostgreSQL:
     - Ghi `telemetry_logs` đã hợp nhất (độ lệch + cắm dây từ Camera AI + nhiệt/RoR/gas/siêu âm từ ESP32).
     - Tự động mở/đóng bản ghi `charging_sessions` khi xe bắt đầu / kết thúc sạc.
     - Ghi `safety_events` tức thì khi có sự cố PCCC (từ ESP32 hoặc Camera) hoặc mất mạch (LWT offline).

Cách chạy nhanh:
    Chạy file `start_sepcs_hub.bat` (hoặc đặt biến môi trường EMQX_PASS, SUPABASE_KEY rồi chạy python sepcs_cloud_hub.py)
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import datetime
from email.message import EmailMessage
import hmac
import json
import math
import mimetypes
import os
import pathlib
import queue
import re
import secrets
import smtplib
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import cv2  # type: ignore
except Exception:
    cv2 = None


# 1. ĐỌC CẤU HÌNH (ENV HOẶC .env.local)
SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
ALERT_SNAP_DIR = SCRIPT_DIR / "alert_snapshots"
CAM_SLOTS_CFG_PATH = pathlib.Path(
    os.environ.get("SEPCS_CAM_SLOTS_CONFIG", str(SCRIPT_DIR.parent / "camera_vision" / "config" / "slots_config.json"))
)

VALID_SLOT_IDS = ("A01", "A02", "A03", "A04")
SEPCS_WIN_AUMID = "SEPCS.LocalControlCenter.3.0"
_WIN_TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
$b64 = $env:SEPCS_TOAST_B64
if (-not $b64) { exit 0 }
$p = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($b64)) | ConvertFrom-Json
$aumid = [string]$p.aumid
$reg = "HKCU:\Software\Classes\AppUserModelId\$aumid"
if (-not (Test-Path $reg)) { New-Item -Path $reg -Force | Out-Null }
Set-ItemProperty -Path $reg -Name "DisplayName" -Value "SEPCS"
if ($p.iconPath -and (Test-Path -LiteralPath $p.iconPath)) {
  Set-ItemProperty -Path $reg -Name "IconUri" -Value ([string]$p.iconPath)
}
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast activationType="protocol"><visual><binding template="ToastGeneric"></binding></visual></toast>')
$toastEl = $xml.SelectSingleNode('/toast')
$launchUrl = if ($p.url) { [string]$p.url } else { 'http://127.0.0.1:3001/' }
$toastEl.SetAttribute('launch', $launchUrl)
if ($p.urgent) { $toastEl.SetAttribute('scenario', 'urgent') }
$binding = $xml.SelectSingleNode('//binding')
if ($p.logoPath -and (Test-Path -LiteralPath $p.logoPath)) {
  $logo = $xml.CreateElement('image')
  $logo.SetAttribute('placement', 'appLogoOverride')
  $logo.SetAttribute('src', ([System.Uri]([string]$p.logoPath)).AbsoluteUri)
  [void]$binding.AppendChild($logo)
}
if ($p.heroPath -and (Test-Path -LiteralPath $p.heroPath)) {
  $hero = $xml.CreateElement('image')
  $hero.SetAttribute('placement', 'hero')
  $hero.SetAttribute('src', ([System.Uri]([string]$p.heroPath)).AbsoluteUri)
  [void]$binding.AppendChild($hero)
}
$t1 = $xml.CreateElement('text')
$t1.InnerText = [string]$p.title
[void]$binding.AppendChild($t1)
if ($p.body) {
  $t2 = $xml.CreateElement('text')
  $t2.InnerText = [string]$p.body
  [void]$binding.AppendChild($t2)
}
if ($p.actionLabel) {
  $actions = $xml.CreateElement('actions')
  $act = $xml.CreateElement('action')
  $act.SetAttribute('content', [string]$p.actionLabel)
  $act.SetAttribute('arguments', $launchUrl)
  $act.SetAttribute('activationType', 'protocol')
  [void]$actions.AppendChild($act)
  [void]$toastEl.AppendChild($actions)
}
$note = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($aumid).Show($note)
""".strip()
_WIN_TOAST_ENC_CMD = base64.b64encode(_WIN_TOAST_PS.encode("utf-16le")).decode("ascii")
_EMAIL_RE = re.compile(r"^[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+$")
_MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
}


class QuietHTTPServer(ThreadingHTTPServer):
    """Bo qua loi client ngat ket noi giua chung (trinh duyet / Camera dong socket) de log Hub khong bao Traceback gia."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys as _sys
        if isinstance(_sys.exc_info()[1], (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


# --- Giai ma ban tin UDP rut gon cua ESP32 ("c": 1) — ban sao cua camera_vision/core/esp_status_codec.py ---
_ESP_SLOT_DEFAULTS: Dict[str, Any] = {
    "occupied": False, "status": "EMPTY", "alignment": "NONE", "cable": "NONE",
    "tempActive": False, "tempC": None, "tempOk": True, "tempFault": False,
    "senseFault": False, "locked": False, "distCm": None, "ultraOk": True,
    "ultraOor": False, "chargePower": 0, "xtalk": False,
    "full": False, "stop": "",
}
# Ly do ngat sac tu ESP32 (21/12/2026): truong "stop" (UDP) / "stopReason" (MQTT qua ESP8266) -> charging_sessions.stop_reason
_ESP_STOP_TO_DB: Dict[str, str] = {"MANUAL": "MANUAL", "UNPLUG": "CABLE_UNPLUGGED", "RELAY": "RELAY_TRIP"}


def session_stop_reason(fsm: str, slot: Dict[str, Any]) -> str:
    """Ly do ket thuc phien sac ghi vao Supabase.
    SAFETY_TRIP (P0) > VEHICLE_DEPARTED (xe roi o) > FULL (dat moc) > MANUAL / CABLE_UNPLUGGED / RELAY_TRIP (ESP32 bao) > MANUAL."""
    slot = slot if isinstance(slot, dict) else {}
    if str(fsm or "").upper() == "TRIPPED":
        return "SAFETY_TRIP"
    if str(slot.get("status", "")).upper() == "EMPTY":
        return "VEHICLE_DEPARTED"
    if slot.get("chargeFull") is True or slot.get("full") is True:
        return "FULL"
    esp_stop = str(slot.get("stopReason") or slot.get("stop") or "").strip().upper()
    return _ESP_STOP_TO_DB.get(esp_stop, "MANUAL")


_ESP_TOP_DEFAULTS: Dict[str, Any] = {
    "gas_ok": True, "camFusion": False, "camOccluded": False, "tripSources": 0,
    "latched": False, "edgePaired": False, "espNowMasterPaired": False,
    "espNowMasterWebOk": False, "temperature": None, "priorityReason": "",
}


def _expand_esp_status(data: Dict[str, Any], prev: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Tra ve ban tin day du. Ban tin khong co "c": 1 (MQTT / firmware cu) tra ve nguyen ven.

    prev: ban tin day du gan nhat (vd. tu MQTT) de giu cac truong chi Web dung (soc, targetSoc...).
    """
    if not isinstance(data, dict) or data.get("c") != 1:
        return data
    out: Dict[str, Any] = dict(prev) if isinstance(prev, dict) else {}
    prev_slots = {str(s.get("id")): s for s in (out.get("slots") or []) if isinstance(s, dict)}
    out.update(_ESP_TOP_DEFAULTS)
    out.update({k: v for k, v in data.items() if k not in ("slots", "actuators", "c", "pad")})
    act = dict(out.get("actuators") or {}) if isinstance(out.get("actuators"), dict) else {}
    act.update(data.get("actuators") or {})
    out["actuators"] = act
    slots = []
    for s in data.get("slots") or []:
        if not isinstance(s, dict):
            continue
        merged = dict(prev_slots.get(str(s.get("id")), {}))
        merged.update(_ESP_SLOT_DEFAULTS)
        merged.update(s)
        slots.append(merged)
    out["slots"] = slots
    return out


def _safe_int(val: Any, default: Optional[int] = 0) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: Optional[float] = 0.0) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _sanitize_slot_id(raw: Any, allow_all: bool = False) -> str:
    text = str(raw or "").strip().upper()
    if allow_all and text == "ALL":
        return "ALL"
    if text in VALID_SLOT_IDS:
        return text
    if text.startswith("SLOT"):
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits in ("1", "2", "3", "4"):
            return f"A0{digits}"
    if text in ("S1", "S2", "S3", "S4", "1", "2", "3", "4"):
        return f"A0{text[-1]}"
    return "A01"


def load_local_env() -> None:
    for env_file in (SCRIPT_DIR.parent / ".env", SCRIPT_DIR / ".env.local"):
        if not env_file.is_file():
            continue
        for raw in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if k and v and k not in os.environ:
                os.environ[k] = v
    for source, target in (("MQTT_HOST", "EMQX_HOST"), ("MQTT_PORT", "EMQX_PORT"),
                           ("MQTT_USER", "EMQX_USER"), ("MQTT_PASS", "EMQX_PASS"), ("MQTT_TLS", "EMQX_TLS"),
                           ("MQTT_PREFIX", "SEPCS_TOPIC_PREFIX")):
        if os.environ.get(source) and not os.environ.get(target):
            os.environ[target] = os.environ[source]


load_local_env()

HTTP_HOST = os.environ.get("SEPCS_HTTP_HOST", "0.0.0.0").strip() or "0.0.0.0"
HTTP_PORT = _env_int("SEPCS_HTTP_PORT", 18891)
EV_DEVICE_TOKEN = os.environ.get("EV_DEVICE_TOKEN", "").strip()

EMQX_HOST = os.environ.get("EMQX_HOST", "m116b616.ala.asia-southeast1.emqxsl.com").strip()
EMQX_PORT = _env_int("EMQX_PORT", 8883)
EMQX_USER = os.environ.get("EMQX_USER", "sepcs_device").strip()
EMQX_PASS = os.environ.get("EMQX_PASS", "").strip()


def mqtt_use_tls(port: int, flag: str) -> bool:
    """TLS hay khong: theo EMQX_TLS (0/false/no/off = tat); de trong -> tu suy theo cong (1883 = broker noi bo khong TLS)."""
    f = (flag or "").strip().lower()
    if f:
        return f not in ("0", "false", "no", "off")
    return int(port) != 1883


# 22/12/2026: chuyen sang broker Mosquitto noi bo (127.0.0.1:1883, EMQX_TLS=0) - xem scripts/mqtt_local_setup.py
EMQX_TLS = mqtt_use_tls(EMQX_PORT, os.environ.get("EMQX_TLS", ""))
TOPIC_PREFIX = os.environ.get("SEPCS_TOPIC_PREFIX", "sepcs/v1/lot1").strip("/")
LOT_ID = os.environ.get("SEPCS_LOT_ID", "lot1").strip() or "lot1"

SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://sqadoiwublxjkuuubyku.supabase.co").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
SMTP_PORT = _env_int("SMTP_PORT", 465)
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASS = os.environ.get("SMTP_PASS", "").strip()
SMTP_FROM = os.environ.get("SMTP_FROM", "").strip()
ALERT_EMAIL_FALLBACK = os.environ.get("ALERT_EMAIL_FALLBACK", "").strip()
EMAIL_COOLDOWN_SEC = _env_float("SEPCS_EMAIL_COOLDOWN_SEC", 120.0)
SEPCS_WEB_URL = os.environ.get("SEPCS_WEB_URL", "https://sepcs.vercel.app/").strip()
LOG_INTERVAL_SEC = _env_float("SEPCS_LOG_INTERVAL_SEC", 15.0)
CAM_ESP_SYNC_SEC = _env_float("SEPCS_CAM_SYNC_SEC", 3.0)
ENABLE_LAN_EDGE_SYNC = os.environ.get("SEPCS_ENABLE_LAN_EDGE_SYNC", "1").strip() != "0"
ESP32_LAN_IP = os.environ.get("SEPCS_ESP32_LAN_IP", "").strip()
ESP32_LAN_PORT = _env_int("SEPCS_ESP32_LAN_PORT", 18892)
LAN_HANDSHAKE_TIMEOUT_SEC = _env_float("SEPCS_LAN_HANDSHAKE_TIMEOUT_SEC", 0.18)


# 2. CLIENT MQTT 3.1.1 TLS THUẦN PYTHON (0 THƯ VIỆN NGOÀI)
def _encode_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        if n > 0:
            b |= 0x80
        out.append(b)
        if n == 0:
            break
    return bytes(out)


def _encode_str(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("!H", len(raw)) + raw


class TlsMqttClient:
    """Client MQTT 3.1.1 tối giản (TLS hoặc TCP thường cho broker nội bộ), tự reconnect, thread-safe, không cần paho-mqtt."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        client_id: str,
        lwt_topic: str = "",
        lwt_payload: str = "offline",
        on_connect: Optional[Callable[[], None]] = None,
        on_message: Optional[Callable[[str, bytes], None]] = None,
        use_tls: bool = True,
    ) -> None:
        self.use_tls = use_tls
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.client_id = client_id
        self.lwt_topic = lwt_topic
        self.lwt_payload = lwt_payload
        self.on_connect = on_connect
        self.on_message = on_message

        self._sock: Optional[ssl.SSLSocket] = None
        self._send_lock = threading.Lock()
        self._id_lock = threading.Lock()
        self._running = False
        self._connected = False
        self._pkt_id = 1
        self._last_ping = 0.0
        self._awaiting_pingresp_since: float = 0.0
        self._thread: Optional[threading.Thread] = None

    @property
    def connected(self) -> bool:
        return self._connected

    def _next_id(self) -> int:
        with self._id_lock:
            self._pkt_id = (self._pkt_id % 65535) + 1
            return self._pkt_id

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="TlsMqttClient", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._connected:
            self._send_raw(b"\xe0\x00")
        self._close_socket()

    def _close_socket(self) -> None:
        self._connected = False
        self._awaiting_pingresp_since = 0.0
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _send_raw(self, data: bytes) -> bool:
        with self._send_lock:
            sock = self._sock
            if sock is None:
                return False
            try:
                sock.sendall(data)
                return True
            except OSError:
                self._connected = False
                return False

    def _recv_exact(self, sock: ssl.SSLSocket, n: int, deadline_sec: float = 4.0) -> Optional[bytes]:
        buf = bytearray()
        deadline = time.monotonic() + deadline_sec
        while len(buf) < n:
            try:
                chunk = sock.recv(n - len(buf))
            except socket.timeout:
                if time.monotonic() >= deadline:
                    raise OSError("MQTT mid-packet read timeout")
                continue
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def _read_packet(self, sock: ssl.SSLSocket, allow_idle_timeout: bool = False) -> Optional[Tuple[int, bytes]]:
        try:
            hdr = sock.recv(1)
        except socket.timeout:
            if allow_idle_timeout:
                raise
            raise OSError("MQTT header timeout")
        if not hdr:
            return None
        type_flags = hdr[0]
        mult = 1
        rem_len = 0
        done_varint = False
        for _ in range(4):
            b_raw = self._recv_exact(sock, 1, deadline_sec=3.0)
            if not b_raw:
                return None
            b = b_raw[0]
            rem_len += (b & 0x7F) * mult
            if (b & 0x80) == 0:
                done_varint = True
                break
            mult *= 128
        if not done_varint or rem_len > 2 * 1024 * 1024:
            raise OSError(f"MQTT malformed remaining length ({rem_len})")
        body = self._recv_exact(sock, rem_len, deadline_sec=5.0) if rem_len > 0 else b""
        if body is None:
            return None
        return type_flags, body

    def _connect_once(self) -> bool:
        if not self.host or not self.password:
            return False
        raw_sock = socket.create_connection((self.host, self.port), timeout=8)
        try:
            raw_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        if self.use_tls:
            tls_sock = ssl.create_default_context().wrap_socket(raw_sock, server_hostname=self.host)
        else:
            tls_sock = raw_sock  # broker noi bo (Mosquitto) trong mang hotspot/LAN
        tls_sock.settimeout(6.0)

        flags = 0x02  # Clean Session
        if self.lwt_topic:
            flags |= 0x04 | 0x20  # Will Flag + Will Retain (QoS 0)
        if self.username:
            flags |= 0x80
        if self.password:
            flags |= 0x40

        vh = b"\x00\x04MQTT\x04" + bytes([flags]) + struct.pack("!H", 30)
        parts = [_encode_str(self.client_id)]
        if self.lwt_topic:
            parts.append(_encode_str(self.lwt_topic))
            parts.append(_encode_str(self.lwt_payload))
        if self.username:
            parts.append(_encode_str(self.username))
        if self.password:
            parts.append(_encode_str(self.password))
        body = vh + b"".join(parts)
        pkt = b"\x10" + _encode_varint(len(body)) + body
        tls_sock.sendall(pkt)

        res = self._read_packet(tls_sock)
        if not res or (res[0] >> 4) != 2 or len(res[1]) < 2 or res[1][1] != 0:
            rc = res[1][1] if (res and len(res[1]) >= 2) else -1
            tls_sock.close()
            raise ConnectionError(f"EMQX CONNACK rejected (rc={rc})")

        tls_sock.settimeout(1.0)
        self._close_socket()
        self._sock = tls_sock
        self._connected = True
        self._last_ping = time.monotonic()
        self._awaiting_pingresp_since = 0.0
        if self.on_connect:
            self.on_connect()
        return True

    def subscribe(self, topic: str, qos: int = 0) -> bool:
        pid = self._next_id()
        body = struct.pack("!H", pid) + _encode_str(topic) + bytes([qos & 0x01])
        return self._send_raw(b"\x82" + _encode_varint(len(body)) + body)

    def publish(self, topic: str, payload: Any, qos: int = 0, retain: bool = False) -> bool:
        if not self._connected:
            return False
        data = payload.encode("utf-8") if isinstance(payload, str) else (
            payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        hdr = 0x30 | ((qos & 0x01) << 1) | (0x01 if retain else 0x00)
        parts = [_encode_str(topic)]
        if qos & 0x01:
            parts.append(struct.pack("!H", self._next_id()))
        parts.append(bytes(data))
        body = b"".join(parts)
        return self._send_raw(bytes([hdr]) + _encode_varint(len(body)) + body)

    def _run_loop(self) -> None:
        retry_delay = 2.0
        while self._running:
            if not self._connected:
                try:
                    if self._connect_once():
                        retry_delay = 2.0
                        print(f"[MQTT] Da ket noi {self.host}:{self.port} ({self.client_id})")
                    else:
                        time.sleep(retry_delay)
                        retry_delay = min(30.0, retry_delay * 1.5)
                        continue
                except Exception as exc:
                    print(f"[EMQX] Loi ket noi: {exc} — thu lai sau {retry_delay:.0f}s...")
                    self._close_socket()
                    time.sleep(retry_delay)
                    retry_delay = min(30.0, retry_delay * 1.5)
                    continue

            now = time.monotonic()
            if self._awaiting_pingresp_since > 0.0 and (now - self._awaiting_pingresp_since) > 15.0:
                print("[EMQX] Mat phan hoi PINGRESP — dang noi lai...")
                self._close_socket()
                continue

            if now - self._last_ping >= 20.0:
                if not self._send_raw(b"\xc0\x00"):
                    self._close_socket()
                    continue
                self._last_ping = now
                if self._awaiting_pingresp_since <= 0.0:
                    self._awaiting_pingresp_since = now

            sock = self._sock
            if sock is None:
                self._connected = False
                continue
            try:
                pkt = self._read_packet(sock, allow_idle_timeout=True)
                if pkt is None:
                    print("[EMQX] Broker dong ket noi — dang noi lai...")
                    self._close_socket()
                    continue
                type_flags, body = pkt
                ptype = type_flags >> 4
                if ptype == 13:  # PINGRESP
                    self._awaiting_pingresp_since = 0.0
                elif ptype == 3 and len(body) >= 2:  # PUBLISH
                    qos = (type_flags >> 1) & 0x03
                    t_len = struct.unpack("!H", body[:2])[0]
                    cursor = 2 + t_len
                    if cursor <= len(body):
                        topic = body[2:cursor].decode("utf-8", errors="ignore")
                        if qos in (1, 2) and cursor + 2 <= len(body):
                            pid = struct.unpack("!H", body[cursor:cursor + 2])[0]
                            cursor += 2
                            ack_byte = 0x40 if qos == 1 else 0x50
                            self._send_raw(bytes([ack_byte, 0x02]) + struct.pack("!H", pid))
                        payload = body[cursor:]
                        if self.on_message:
                            try:
                                self.on_message(topic, payload)
                            except Exception as cb_exc:
                                print(f"[EMQX] Loi xu ly message ({topic}): {cb_exc}")
            except socket.timeout:
                continue
            except OSError as exc:
                print(f"[EMQX] Mat ket noi ({exc}) — dang noi lai...")
                self._close_socket()
                time.sleep(2.0)


# 3. TRẠNG THÁI HỢP NHẤT & SUPABASE 24/7
class SepcsFusionHub:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.latest_camera: Dict[str, Any] = {}
        self.last_camera_ts: float = 0.0
        self.latest_esp: Dict[str, Any] = {}
        self.last_esp_ts: float = 0.0
        self.esp_lwt: str = "unknown"
        self.last_fsm_state: str = "NORMAL"
        self.last_priority_level: str = "P5"
        self.last_priority_reason: str = ""
        self.last_cam_pccc: bool = False
        self.last_cam_occluded: bool = False
        self.last_db_log_ts: float = 0.0
        self.last_cam_sync_sig: Optional[Tuple[Any, ...]] = None
        self.last_cam_sync_ts: float = 0.0
        self.last_auto_gate_cmd: Optional[str] = None
        self.manual_gate_override_until: float = 0.0
        self.active_sessions: Dict[str, Dict[str, Any]] = {}
        self.db_saved_batches: int = 0
        self.last_align_alert_ts: Dict[str, float] = {}
        self.active_align_alerts: Dict[str, Dict[str, Any]] = {}
        self.latest_slot_snapshots: Dict[str, str] = {}
        self.last_email_sent_ts: Dict[Tuple[str, str], float] = {}
        self._smtp_unconfigured_logged: bool = False
        self._toast_last_ts: Dict[str, float] = {}
        self._toast_prev: Dict[str, Any] = {
            "inited": False,
            "pccc": False,
            "fault": False,
            "warn": False,
            "occluded": False,
            "charging": {},
            "full": {},
            "misaligned": {},
        }
        self.mqtt: Optional[TlsMqttClient] = None
        # Kênh bắt tay LAN UDP trực tiếp Camera AI <-> Hub <-> ESP32 trước khi đẩy 1 gói FUSED lên Web
        self.esp_lan_ip: str = ESP32_LAN_IP
        self.esp_lan_port: int = ESP32_LAN_PORT
        self._udp_sock: Optional[socket.socket] = None
        self._udp_running: bool = False
        self._udp_thread: Optional[threading.Thread] = None
        self._sync_seq: int = 0
        self._pending_sync_events: Dict[int, threading.Event] = {}
        self._pending_sync_replies: Dict[int, Dict[str, Any]] = {}
        self.latest_fused: Optional[Dict[str, Any]] = None
        self.last_handshake_mode: str = "idle"
        self.last_handshake_rtt_ms: Optional[float] = None
        self.direct_edge_ok_count: int = 0
        self.lan_handshake_ok_count: int = 0
        self.mqtt_fallback_count: int = 0
        self.last_master_mqtt_ts: float = 0.0
        self.latest_master_meta: Dict[str, Any] = {}
        self._last_esp_dedup_key: Optional[Tuple[Any, ...]] = None
        self._last_esp_dedup_ts: float = 0.0
        self._bg_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="HubBg")
        self._db_queue: "queue.Queue[Tuple[str, List[Dict[str, Any]]]]" = queue.Queue(maxsize=256)
        self._db_worker_started: bool = False

    def _ensure_db_worker(self) -> None:
        with self.lock:
            if self._db_worker_started:
                return
            self._db_worker_started = True
        threading.Thread(target=self._db_worker_loop, name="HubDbWorker", daemon=True).start()

    def _db_worker_loop(self) -> None:
        while True:
            table, rows = self._db_queue.get()
            try:
                ok = self.supabase_insert(table, rows, _dispatch_email=False)
                if ok and table == "telemetry_logs":
                    with self.lock:
                        self.db_saved_batches += 1
                    print(f"[Supabase Fusion] Da luu {len(rows)} o telemetry_logs")
            except Exception as exc:
                print(f"[HubDbWorker] Loi xu ly {table}: {exc}")
            finally:
                self._db_queue.task_done()

    def enqueue_supabase_insert(self, table: str, rows: List[Dict[str, Any]]) -> bool:
        if not rows:
            return False
        if table == "safety_events":
            for ev in rows:
                if isinstance(ev, dict):
                    self.dispatch_incident_email_async(ev)
        if not SUPABASE_URL or not (SUPABASE_SERVICE_ROLE_KEY or SUPABASE_KEY):
            return False
        self._ensure_db_worker()
        try:
            self._db_queue.put_nowait((table, rows))
            return True
        except queue.Full:
            print(f"[Supabase] Hang doi day, bo qua batch {table}")
            return False

    def start_lan_udp(self, bind_port: int = 0) -> bool:
        if not ENABLE_LAN_EDGE_SYNC:
            return False
        with self.lock:
            if self._udp_sock is not None and self._udp_running:
                return True
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", bind_port))
                sock.settimeout(0.25)
                self._udp_sock = sock
                self._udp_running = True
                self._udp_thread = threading.Thread(target=self._udp_listener_loop, daemon=True)
                self._udp_thread.start()
                return True
            except Exception as exc:
                print(f"[LAN-Edge] Khong mo duoc socket UDP: {exc}")
                self._udp_sock = None
                self._udp_running = False
                return False

    def stop_lan_udp(self) -> None:
        with self.lock:
            self._udp_running = False
            sock = self._udp_sock
            self._udp_sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def _udp_listener_loop(self) -> None:
        while self._udp_running:
            sock = self._udp_sock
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
                data = json.loads(raw.decode("utf-8", errors="ignore"))
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue

            now = time.time()
            seq = _safe_int(data.get("syncSeq"), 0) or 0
            matched_ev: Optional[threading.Event] = None
            with self.lock:
                if addr and addr[0] and addr[0] != "0.0.0.0":
                    self.esp_lan_ip = str(addr[0])
                lan_p = _safe_int(data.get("lanPort"), 0) or 0
                if 1 <= lan_p <= 65535:
                    self.esp_lan_port = lan_p
                data = _expand_esp_status(data, self.latest_esp)
                self.latest_esp = data
                self.last_esp_ts = now
                self.esp_lwt = "online"
                if seq > 0 and seq in self._pending_sync_events:
                    self._pending_sync_replies[seq] = data
                    matched_ev = self._pending_sync_events.get(seq)

            # Đánh thức luồng bắt tay Camera <-> ESP32 ngay (< 0.1 ms), không để chờ Supabase/logging!
            if matched_ev is not None:
                matched_ev.set()

            # Cập nhật lịch sử & nếu là sự kiện tự phát từ ESP32 (không do camera handshake) -> đẩy ngay 1 gói FUSED lên Web!
            self._bg_executor.submit(self._process_lan_esp_event, data, matched_ev is None)

    def _process_lan_esp_event(self, data: Dict[str, Any], is_spontaneous: bool) -> None:
        self._handle_esp_status(data)
        if not is_spontaneous:
            return
        now = time.time()
        with self.lock:
            cam_fresh = (now - self.last_camera_ts) < 12.0
            cam_pub = (
                {
                    k: v
                    for k, v in self.latest_camera.items()
                    if k not in ("slotSnapshots", "snapshotBase64", "imageDataUrl", "edgeHandshake")
                }
                if (cam_fresh and isinstance(self.latest_camera, dict))
                else None
            )
            fused = self._build_fused_payload(
                cam_pub=cam_pub,
                esp_data=data,
                mode="lan_udp_event",
                rtt_ms=self.last_handshake_rtt_ms,
                sync_seq=int(data.get("syncSeq") or 0),
                now=now,
                synced=True,
            )
            self.latest_fused = fused
        if self.mqtt and self.mqtt.connected:
            self.mqtt.publish(f"{TOPIC_PREFIX}/fused", fused, qos=0, retain=False)

    def handshake_esp_over_lan(
        self,
        ctrl_msg: Dict[str, Any],
        timeout_sec: float = LAN_HANDSHAKE_TIMEOUT_SEC,
    ) -> Tuple[bool, Optional[Dict[str, Any]], float, int]:
        """Bắt tay trực tiếp Cloud Hub <-> ESP32 qua LAN UDP trước khi gửi lên Web."""
        if not ENABLE_LAN_EDGE_SYNC:
            return False, None, 0.0, 0
        with self.lock:
            dst_ip = self.esp_lan_ip
            dst_port = self.esp_lan_port
        if not dst_ip or dst_port <= 0:
            return False, None, 0.0, 0
        if not self.start_lan_udp(0):
            return False, None, 0.0, 0

        ev = threading.Event()
        with self.lock:
            self._sync_seq += 1
            seq = self._sync_seq
            self._pending_sync_events[seq] = ev
            self._pending_sync_replies.pop(seq, None)
            sock = self._udp_sock

        if sock is None:
            with self.lock:
                self._pending_sync_events.pop(seq, None)
            return False, None, 0.0, seq

        wire_msg = dict(ctrl_msg)
        wire_msg["syncSeq"] = seq
        raw = json.dumps(wire_msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

        t0 = time.perf_counter()
        try:
            sock.sendto(raw, (dst_ip, dst_port))
        except Exception:
            with self.lock:
                self._pending_sync_events.pop(seq, None)
            return False, None, 0.0, seq

        got = ev.wait(max(0.005, float(timeout_sec)))
        rtt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        with self.lock:
            self._pending_sync_events.pop(seq, None)
            reply = self._pending_sync_replies.pop(seq, None)
            if got and reply is not None:
                self.lan_handshake_ok_count += 1
                self.last_handshake_mode = "lan_udp"
                self.last_handshake_rtt_ms = rtt_ms
        return bool(got and reply is not None), reply, rtt_ms, seq

    def _enrich_esp_with_master_meta(self, esp_data: Optional[Dict[str, Any]], now: float) -> Optional[Dict[str, Any]]:
        """Giu metadata ESP8266 Master khi hop nhat goi UDP tu ESP32 Slave de Web khong bi nhay board/masterIp."""
        if not isinstance(esp_data, dict):
            return esp_data
        if esp_data.get("espNowMaster"):
            return esp_data
        master_fresh = (now - self.last_master_mqtt_ts) < 12.0 and bool(self.latest_master_meta)
        slave_paired = bool(esp_data.get("espNowMasterPaired", False))
        if not master_fresh and not slave_paired:
            return esp_data
        merged = dict(esp_data)
        merged["board"] = "ESP32-SLAVE+ESP8266-MASTER"
        merged["espNowMaster"] = True
        merged["espNowPaired"] = bool(slave_paired or self.latest_master_meta.get("espNowPaired", True))
        for k in ("masterIp", "masterMac", "masterChannel", "masterDisplay", "masterPins"):
            if k not in merged and k in self.latest_master_meta:
                merged[k] = self.latest_master_meta[k]
        return merged

    def _build_fused_payload(
        self,
        cam_pub: Optional[Dict[str, Any]],
        esp_data: Optional[Dict[str, Any]],
        mode: str,
        rtt_ms: Optional[float],
        sync_seq: int,
        now: float,
        synced: bool,
    ) -> Dict[str, Any]:
        enriched_esp = self._enrich_esp_with_master_meta(esp_data, now)
        master_online = (now - self.last_master_mqtt_ts) < 12.0
        return {
            "source": "sepcs-edge-fusion",
            "hubTs": int(now * 1000),
            "handshake": {
                "mode": mode,
                "synced": bool(synced),
                "syncSeq": int(sync_seq),
                "rttMs": rtt_ms,
                "espOnline": bool(enriched_esp is not None and self.esp_lwt == "online"),
                "masterOnline": bool(master_online),
                "camOnline": bool(cam_pub is not None),
            },
            "camera": cam_pub,
            "esp": enriched_esp,
        }

    def _load_slot_points(self, slot_id: str) -> Optional[List[List[float]]]:
        """Đọc 4 đỉnh tọa độ của Slot 1..4 từ slots_config.json để crop phóng to cận cảnh đúng ô."""
        try:
            if not CAM_SLOTS_CFG_PATH.is_file():
                return None
            cfg = json.loads(CAM_SLOTS_CFG_PATH.read_text(encoding="utf-8"))
            idx = {"A01": "Slot 1", "A02": "Slot 2", "A03": "Slot 3", "A04": "Slot 4"}.get(slot_id, "Slot 1")
            pts = (cfg.get(idx) or {}).get("points")
            if isinstance(pts, list) and len(pts) >= 3:
                return pts
        except Exception:
            pass
        return None

    def _crop_and_annotate_slot_zoom(self, frame: Any, slot_id: str, al_code: str) -> Any:
        """Crop & phóng to cận cảnh đúng ô đỗ kèm khung nét đứt vàng/đỏ & nhãn chân ảnh (giống OSD Camera_Vision)."""
        h, w = frame.shape[:2]
        pts = self._load_slot_points(slot_id)
        slot_num = {"A01": 1, "A02": 2, "A03": 3, "A04": 4}.get(slot_id, 1)
        is_tilted = al_code == "TILTED"
        border_bgr = (0, 215, 255) if is_tilted else (40, 40, 240)
        label_txt = (
            f"Slot {slot_num}: [DO CHEO - CAN CHINH THANG]"
            if is_tilted
            else f"Slot {slot_num}: [DO LECH VACH - CHINH LAI]"
        )

        if pts:
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
            x0, x1 = min(xs), max(xs)
            y0, y1 = min(ys), max(ys)
            bw = max(20.0, x1 - x0)
            bh = max(20.0, y1 - y0)
            pad_x = max(20, int(round(bw * 0.16)))
            pad_top = max(20, int(round(bh * 0.14)))
            pad_bot = max(50, int(round(bh * 0.28)))
            cx0 = max(0, int(round(x0)) - pad_x)
            cy0 = max(0, int(round(y0)) - pad_top)
            cx1 = min(w, int(round(x1)) + pad_x)
            cy1 = min(h, int(round(y1)) + pad_bot)
            roi = frame[cy0:cy1, cx0:cx1].copy()
            rh, rw = roi.shape[:2]
            if rh < 4 or rw < 4:
                return frame
            target_w = 280
            scale = float(target_w) / float(max(1, rw))
            new_h = max(60, int(round(rh * scale)))
            zoomed = cv2.resize(roi, (target_w, new_h), interpolation=cv2.INTER_LINEAR)

            # Vẽ viền nét đứt theo đúng 4 đỉnh của ô đã phóng to
            scaled_pts = [(int(round((p[0] - cx0) * scale)), int(round((p[1] - cy0) * scale))) for p in pts]
            n = len(scaled_pts)
            for idx_p in range(n):
                p1 = scaled_pts[idx_p]
                p2 = scaled_pts[(idx_p + 1) % n]
                dist = max(1.0, ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2) ** 0.5)
                steps = max(4, int(dist // 14))
                for k in range(0, steps, 2):
                    t0 = k / float(steps)
                    t1 = min(1.0, (k + 1) / float(steps))
                    a = (int(p1[0] + (p2[0] - p1[0]) * t0), int(p1[1] + (p2[1] - p1[1]) * t0))
                    b = (int(p1[0] + (p2[0] - p1[0]) * t1), int(p1[1] + (p2[1] - p1[1]) * t1))
                    cv2.line(zoomed, a, b, border_bgr, 2, cv2.LINE_AA)

            # Thanh nhãn đen chữ vàng/trắng ngay chân khung (giống OSD chuẩn, gọn trong 280px)
            zh, zw = zoomed.shape[:2]
            bar_h = 26
            cv2.rectangle(zoomed, (0, zh - bar_h), (zw, zh), (16, 16, 18), -1)
            cv2.rectangle(zoomed, (0, zh - bar_h), (zw - 1, zh - 1), border_bgr, 1)
            cv2.putText(
                zoomed,
                label_txt,
                (6, zh - 8),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.37,
                border_bgr if is_tilted else (255, 255, 255),
                1,
                cv2.LINE_AA,
            )
            return zoomed

        # Fallback toàn khung nhẹ nếu chưa có slots_config.json
        target_w = 360
        if w > target_w:
            scale = target_w / float(w)
            frame = cv2.resize(frame, (target_w, max(90, int(h * scale))), interpolation=cv2.INTER_LINEAR)
        fh, fw = frame.shape[:2]
        cv2.rectangle(frame, (0, fh - 26), (fw, fh), (16, 16, 18), -1)
        cv2.rectangle(frame, (1, 1), (fw - 2, fh - 2), border_bgr, 2)
        cv2.putText(frame, label_txt, (8, fh - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)
        return frame

    def _find_best_camera_frame(self) -> Tuple[Optional[Any], str]:
        """CHỈ lấy khung hình sống đang ghi trực tiếp (TUYỆT ĐỐI KHÔNG lấy ảnh cũ/bất kỳ trong snapshots/)."""
        if cv2 is not None and os.environ.get("SEPCS_CAPTURE_WEBCAM", "0").strip() == "1":
            try:
                cap = cv2.VideoCapture(int(os.environ.get("SEPCS_WEBCAM_INDEX", "0")))
                if cap.isOpened():
                    ok, frame = cap.read()
                    cap.release()
                    if ok and frame is not None:
                        return frame, "webcam_live"
                else:
                    cap.release()
            except Exception:
                pass
        return None, "awaiting_live_camera_frame"

    def _prune_alert_snapshots(self, max_files: int = 50) -> None:
        try:
            if not ALERT_SNAP_DIR.is_dir():
                return
            files = sorted(
                ALERT_SNAP_DIR.glob("reject_*.jpg"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for old in files[max_files:]:
                try:
                    old.unlink()
                except OSError:
                    pass
        except Exception:
            pass

    def capture_alignment_photo(
        self,
        slot_id: str,
        alignment: str,
        extra_b64: str = "",
        *,
        user_charge_attempt: bool = True,
    ) -> Dict[str, Any]:
        """Chụp / gắn nhãn cảnh báo lên ảnh camera thật, lưu file & đẩy lên EMQX topic alert_photo (chỉ khi người dùng bấm cấp sạc)."""
        slot_id = _sanitize_slot_id(slot_id)
        now_ts = int(time.time() * 1000)
        ts_str = datetime.datetime.now().strftime("%H:%M:%S %d/%m/%Y")
        al_code = str(alignment or "MISALIGNED").upper()
        if al_code not in ("TILTED", "MISALIGNED"):
            al_code = "MISALIGNED"
        al_vi = "Đỗ chéo" if al_code == "TILTED" else "Đỗ lệch vạch"

        data_url = ""
        src_tag = "camera_vision"
        saved_file = f"reject_{slot_id}_{int(time.time())}.jpg"
        raw_jpg_to_save: Optional[bytes] = None
        raw_b64_to_save = ""

        if not extra_b64:
            with self.lock:
                extra_b64 = self.latest_slot_snapshots.get(slot_id, "")

        if extra_b64 and extra_b64.startswith("data:image/") and "," in extra_b64:
            data_url = extra_b64
            src_tag = "camera_live_zoom"
            raw_b64_to_save = extra_b64.split(",", 1)[1]
        else:
            frame, src_tag = self._find_best_camera_frame()
            if frame is not None and cv2 is not None and not isinstance(frame, (bytes, bytearray)):
                zoomed = self._crop_and_annotate_slot_zoom(frame, slot_id, al_code)
                ok_enc, buf = cv2.imencode(".jpg", zoomed, [int(cv2.IMWRITE_JPEG_QUALITY), 45])
                if ok_enc:
                    raw_jpg_to_save = buf.tobytes()
                    data_url = "data:image/jpeg;base64," + base64.b64encode(raw_jpg_to_save).decode("ascii")
            elif isinstance(frame, (bytes, bytearray)):
                raw_jpg_to_save = bytes(frame)
                data_url = "data:image/jpeg;base64," + base64.b64encode(raw_jpg_to_save).decode("ascii")

        alert_obj = {
            "slotId": slot_id,
            "alignment": al_code,
            "alignmentLabel": al_vi,
            "priorityLevel": "P2",
            "cleared": False,
            "userChargeAttempt": bool(user_charge_attempt),
            "reason": f"[P2] Từ chối cấp nguồn sạc — Ô {slot_id} đang {al_vi.lower()}. Vui lòng đỗ lại đúng giữa vạch sơn.",
            "ts": now_ts,
            "timeText": ts_str,
            "source": src_tag,
            "savedFile": saved_file if data_url else "",
            "imageDataUrl": data_url,
        }
        with self.lock:
            self.active_align_alerts[slot_id] = alert_obj
            self.last_align_alert_ts[slot_id] = time.time()

        # ƯU TIÊN SỐ 1: Đẩy ngay lên EMQX (retain=False để không tự bật lại cảnh báo cũ khi F5 trang Web)!
        if self.mqtt and self.mqtt.connected:
            self.mqtt.publish(f"{TOPIC_PREFIX}/alert_photo", alert_obj, qos=0, retain=False)
            print(f"[AlertPhoto][P2] Gui tuc thi anh phong to {slot_id} ({al_code}, {len(data_url)/1024:.1f} KB)")

        def _persist_bg() -> None:
            saved_path = ""
            try:
                if raw_jpg_to_save is not None:
                    ALERT_SNAP_DIR.mkdir(parents=True, exist_ok=True)
                    p_out = ALERT_SNAP_DIR / saved_file
                    p_out.write_bytes(raw_jpg_to_save)
                    saved_path = str(p_out)
                    self._prune_alert_snapshots(50)
                elif raw_b64_to_save:
                    ALERT_SNAP_DIR.mkdir(parents=True, exist_ok=True)
                    p_out = ALERT_SNAP_DIR / saved_file
                    p_out.write_bytes(base64.b64decode(raw_b64_to_save))
                    saved_path = str(p_out)
                    self._prune_alert_snapshots(50)
            except Exception as exc:
                print(f"[AlertPhoto] Loi luu snapshot {saved_file}: {exc}")
            # Anh do lech chi gui nguoi dung tren Web (alert_photo), KHONG thong bao desktop / email cho admin.
            self.enqueue_supabase_insert(
                "safety_events",
                [
                    {
                        "lot_id": LOT_ID,
                        "slot_id": slot_id,
                        "severity": "WARN",
                        "event_type": "ALIGNMENT_REJECTED",
                        "message": f"[P2][Camera AI] Từ chối cấp sạc ô {slot_id} ({al_vi}) — Đã chụp ảnh yêu cầu đỗ đúng vạch ({saved_file or src_tag})",
                    }
                ],
            )

        self._bg_executor.submit(_persist_bg)
        return alert_obj

    def send_desktop_toast(
        self,
        key: str,
        title: str,
        body: str = "",
        *,
        url: str = "http://127.0.0.1:3001/",
        action_label: str = "Mở SEPCS",
        hero_path: str = "",
        urgent: bool = False,
        force: bool = False,
        cooldown_sec: float = 12.0,
    ) -> bool:
        """Hiển thị thông báo popup góc màn hình gốc của Windows 10/11 (WinRT ToastNotificationManager)."""
        if sys.platform != "win32" or os.environ.get("SEPCS_DISABLE_DESKTOP_TOAST") == "1" or "unittest" in sys.modules:
            return False
        k = str(key or title)[:80]
        now = time.time()
        with self.lock:
            last_t = self._toast_last_ts.get(k, 0.0)
            if not force and (now - last_t) < cooldown_sec:
                return False
            self._toast_last_ts[k] = now

        safe_url = str(url or "http://127.0.0.1:3001/").strip()
        if safe_url.startswith("/") and not safe_url.startswith("//"):
            safe_url = "http://127.0.0.1:3001" + safe_url
        try:
            parsed_u = urllib.parse.urlsplit(safe_url)
            if (
                parsed_u.scheme != "http"
                or parsed_u.hostname not in ("127.0.0.1", "localhost")
                or not parsed_u.port
                or parsed_u.username
                or parsed_u.password
            ):
                safe_url = "http://127.0.0.1:3001/"
        except Exception:
            safe_url = "http://127.0.0.1:3001/"

        root_dir = SCRIPT_DIR.parent
        ico_p = root_dir / "launcher" / "sepcs_icon.ico"
        logo_p = root_dir / "public" / "icon-192.png"
        safe_hero = ""
        if hero_path:
            try:
                hp = pathlib.Path(hero_path).resolve()
                if hp.is_file() and hp.is_relative_to(ALERT_SNAP_DIR.resolve()):
                    safe_hero = str(hp)
            except Exception:
                safe_hero = ""

        payload_obj = {
            "aumid": SEPCS_WIN_AUMID,
            "title": str(title or "SEPCS")[:120],
            "body": str(body or "")[:260],
            "url": safe_url[:200],
            "actionLabel": str(action_label or "")[:40],
            "iconPath": str(ico_p) if ico_p.is_file() else "",
            "logoPath": str(logo_p) if logo_p.is_file() else (str(ico_p) if ico_p.is_file() else ""),
            "heroPath": safe_hero,
            "urgent": bool(urgent),
        }
        b64_payload = base64.b64encode(json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")).decode("ascii")

        def _fire() -> None:
            try:
                env = os.environ.copy()
                env["SEPCS_TOAST_B64"] = b64_payload
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                res = subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-NonInteractive",
                        "-WindowStyle",
                        "Hidden",
                        "-EncodedCommand",
                        _WIN_TOAST_ENC_CMD,
                    ],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    timeout=8,
                    creationflags=flags,
                    check=False,
                )
                if res.returncode != 0:
                    err_txt = (res.stderr or b"").decode("utf-8", errors="ignore").strip().splitlines()
                    msg = err_txt[0][:160] if err_txt else ""
                    print(f"[Toast] PowerShell exit={res.returncode} {msg}")
            except Exception:
                pass

        try:
            self._bg_executor.submit(_fire)
        except Exception:
            return False
        return True

    def _write_cached_slot_toast_jpg(self, slot_id: str) -> str:
        with self.lock:
            b64_url = self.latest_slot_snapshots.get(slot_id, "")
        if not b64_url or "," not in b64_url:
            return ""
        try:
            raw = base64.b64decode(b64_url.split(",", 1)[1])
            if len(raw) < 200:
                return ""
            ALERT_SNAP_DIR.mkdir(parents=True, exist_ok=True)
            out_p = ALERT_SNAP_DIR / f"toast_{slot_id}.jpg"
            out_p.write_bytes(raw)
            return str(out_p)
        except Exception:
            return ""

    def _observe_desktop_toasts(
        self,
        data: Dict[str, Any],
        fsm: str,
        priority_level: str,
        slots: List[Any],
        gas_pct: Optional[int],
    ) -> None:
        cur_pccc = bool(data.get("emergency") or data.get("latched") or fsm == "TRIPPED" or priority_level == "P0")
        faulted = [
            str(s.get("id")) for s in slots
            if isinstance(s, dict) and (s.get("tempOk") is False or s.get("ultraOk") is False)
        ]
        cur_fault = bool(fsm == "FAULT" or priority_level == "P1" or faulted)
        cur_occ = bool(data.get("camFusion") and data.get("camOccluded") is True)
        cur_warn = bool((fsm == "WARNING" or priority_level == "P3") and not cur_pccc)

        to_send: List[Tuple[Tuple[Any, ...], Dict[str, Any]]] = []
        with self.lock:
            st = self._toast_prev
            if not st["inited"]:
                st["inited"] = True
                st["pccc"] = cur_pccc
                st["fault"] = cur_fault
                st["warn"] = cur_warn
                st["occluded"] = cur_occ
                for s in slots:
                    if not isinstance(s, dict) or not s.get("id"):
                        continue
                    sid = str(s["id"])
                    cap = _safe_int(s.get("targetSoc"), 100) or 100
                    soc = _safe_int(s.get("soc"), None)
                    st["charging"][sid] = str(s.get("status") or "").upper() == "CHARGING"
                    st["full"][sid] = bool(s.get("chargeFull") is True or (soc is not None and soc >= cap))
                    st["misaligned"][sid] = bool(
                        str(s.get("status") or "").upper() != "CHARGING"
                        and (s.get("alignBlocked") is True or str(s.get("alignment") or "").upper() in ("MISALIGNED", "TILTED"))
                    )
                return

            if cur_pccc and not st["pccc"]:
                to_send.append((("p0_pccc", "PCCC · Quá nhiệt / Khí gas!", "Đã ngắt Relay tổng, mở Barie thoát hiểm & bật quạt 100%."), {"urgent": True, "url": "http://127.0.0.1:3001/safety", "action_label": "Mở An toàn"}))
            if cur_fault and not st["fault"]:
                fl = ", ".join(faulted) if faulted else "toàn bãi"
                to_send.append((("p1_fault", "Lỗi cảm biến an toàn (P1)", f"Phát hiện lỗi đầu đo tại {fl} — đã khóa bảo vệ."), {"urgent": True}))
            if cur_occ and not st["occluded"]:
                to_send.append((("p2_occluded", "Camera AI bị che khuất", "Giữ nguyên xe đang sạc, tạm chặn cấp sạc mới cho tới khi hết che."), {}))
            if cur_warn and not st["warn"]:
                temp = _safe_float(data.get("temperature"), None)
                if temp is not None and temp >= 40.0:
                    to_send.append((("p3_warn", f"Cảnh báo quá nhiệt {temp:.1f} °C", "Đã bật quạt mức Yếu (80%) và giảm PWM sạc ô nóng còn 50%."), {}))
                else:
                    to_send.append((("p3_warn", f"Cảnh báo khí gas {gas_pct or 0}%", "Phát hiện nồng độ khí cao (mức P3)."), {}))

            for s in slots:
                if not isinstance(s, dict) or not s.get("id"):
                    continue
                sid = str(s["id"])
                status = str(s.get("status") or "").upper()
                cap = _safe_int(s.get("targetSoc"), 100) or 100
                soc = _safe_int(s.get("soc"), None)
                al = str(s.get("alignment") or "").upper()
                chg_now = status == "CHARGING"
                full_now = bool(s.get("chargeFull") is True or (soc is not None and soc >= cap))
                mis_now = bool(status != "CHARGING" and (s.get("alignBlocked") is True or al in ("MISALIGNED", "TILTED")))

                # Thong bao desktop cho admin chi khi co su co; do lech chi hien anh cho nguoi dung tren Web khi chon o.

                st["charging"][sid] = chg_now
                st["full"][sid] = full_now
                st["misaligned"][sid] = mis_now

            st["pccc"] = cur_pccc
            st["fault"] = cur_fault
            st["warn"] = cur_warn
            st["occluded"] = cur_occ

        for args_t, kw_t in to_send:
            snap_sid = kw_t.pop("_snap_sid", "")
            if snap_sid:
                kw_t["hero_path"] = self._write_cached_slot_toast_jpg(snap_sid)
            self.send_desktop_toast(*args_t, **kw_t)

    def clear_alignment_alert(self, slot_id: str) -> None:
        slot_id = _sanitize_slot_id(slot_id)
        with self.lock:
            if slot_id not in self.active_align_alerts:
                return
            self.active_align_alerts.pop(slot_id, None)
        if self.mqtt and self.mqtt.connected:
            self.mqtt.publish(
                f"{TOPIC_PREFIX}/alert_photo",
                {"slotId": slot_id, "cleared": True, "ts": int(time.time() * 1000)},
                qos=0,
                retain=False,
            )
            print(f"[AlertPhoto] Da xoa canh bao do lech cho o {slot_id}")

    def _fetch_alert_email_recipients(self, slot_id: str) -> List[str]:
        """Lấy danh sách email của User/Admin đang bật notify_email=true trên Supabase."""
        recipients: List[str] = []
        seen_lower: set[str] = set()
        if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
            try:
                slot_clean = _sanitize_slot_id(slot_id, allow_all=True)
                url = (
                    f"{SUPABASE_URL}/rest/v1/user_profiles"
                    f"?notify_email=eq.true&select=email,alert_email,watched_slot,role"
                )
                req_headers = {"apikey": SUPABASE_SERVICE_ROLE_KEY}
                if SUPABASE_SERVICE_ROLE_KEY.startswith("eyJ"):
                    req_headers["Authorization"] = f"Bearer {SUPABASE_SERVICE_ROLE_KEY}"
                req = urllib.request.Request(url, method="GET", headers=req_headers)
                with urllib.request.urlopen(req, timeout=5) as resp:
                    rows = json.loads(resp.read().decode("utf-8", errors="ignore"))
                if isinstance(rows, list):
                    for r in rows:
                        if not isinstance(r, dict):
                            continue
                        linked = str(r.get("alert_email") or "").strip()
                        base_em = str(r.get("email") or "").strip()
                        em = linked if _EMAIL_RE.match(linked) else ("" if base_em.lower().endswith("@sepcs.vn") else base_em)
                        ws = str(r.get("watched_slot") or "ALL").upper()
                        if not _EMAIL_RE.match(em):
                            continue
                        if slot_clean == "ALL" or ws == "ALL" or ws == slot_clean:
                            em_low = em.lower()
                            if em_low not in seen_lower:
                                seen_lower.add(em_low)
                                recipients.append(em)
            except Exception as exc:
                print(f"[EmailAlert] Khong doc duoc danh sach email tu Supabase: {exc}")

        if ALERT_EMAIL_FALLBACK:
            for part in ALERT_EMAIL_FALLBACK.split(","):
                em = part.strip()
                if _EMAIL_RE.match(em) and em.lower() not in seen_lower:
                    seen_lower.add(em.lower())
                    recipients.append(em)
        return recipients

    def _send_incident_email_sync(self, event_row: Dict[str, Any], cooldown_key: Tuple[str, str]) -> None:
        if not SMTP_USER or not SMTP_PASS:
            if not self._smtp_unconfigured_logged:
                self._smtp_unconfigured_logged = True
                print("[EmailAlert] Chua cau hinh SMTP_USER / SMTP_PASS trong cloud_hub/.env.local -> tam bo qua gui mail.")
            return

        sev = str(event_row.get("severity") or "WARN").upper().replace("\r", "").replace("\n", "")
        ev_type = str(event_row.get("event_type") or "SAFETY_EVENT").upper().replace("\r", "").replace("\n", "")
        slot_id = _sanitize_slot_id(event_row.get("slot_id") or "ALL", allow_all=True)
        msg_txt = str(event_row.get("message") or "").strip()
        temp_c = event_row.get("temp_c")
        gas_pct = event_row.get("gas_pct")

        recipients = self._fetch_alert_email_recipients(slot_id)
        if not recipients:
            with self.lock:
                self.last_email_sent_ts.pop(cooldown_key, None)
            return

        now_str = datetime.datetime.now().strftime("%H:%M:%S %d/%m/%Y")
        extra_lines = []
        if temp_c is not None:
            extra_lines.append(f"- Nhiệt độ đo được: {temp_c} °C")
        if gas_pct is not None:
            extra_lines.append(f"- Nồng độ khí gas: {gas_pct}%")
        extra_block = ("\n" + "\n".join(extra_lines)) if extra_lines else ""

        try:
            email_msg = EmailMessage()
            email_msg["Subject"] = f"[SEPCS][{sev}] Cảnh báo {ev_type} · Ô {slot_id}"
            email_msg["From"] = SMTP_FROM or (f"SEPCS Safety Alert <{SMTP_USER}>" if "@" in SMTP_USER else "SEPCS Safety Alert <no-reply@sepcs.local>")
            if "@" in SMTP_USER:
                email_msg["To"] = SMTP_USER
            else:
                email_msg["To"] = recipients[0]
            email_msg["Bcc"] = ", ".join(recipients)
            email_msg.set_content(
                f"Hệ thống Giám sát Bãi đỗ & An toàn Sạc EV (SEPCS) vừa ghi nhận sự cố:\n\n"
                f"- Thời gian : {now_str}\n"
                f"- Mức độ    : {sev}\n"
                f"- Loại sự cố: {ev_type}\n"
                f"- Khu vực   : Bãi {LOT_ID} · Ô {slot_id}{extra_block}\n"
                f"- Chi tiết  : {msg_txt}\n\n"
                f"Xem trực tiếp trạng thái bãi đỗ tại: {SEPCS_WEB_URL}\n"
                f"(Bạn có thể bật/tắt hoặc chọn ô nhận thông báo tại nút User trên Web SEPCS.)\n"
            )

            ctx = ssl.create_default_context()
            if SMTP_PORT == 465:
                with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=10, context=ctx) as server:
                    server.login(SMTP_USER, SMTP_PASS)
                    server.send_message(email_msg)
            else:
                with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
                    server.ehlo()
                    if server.has_extn("starttls"):
                        server.starttls(context=ctx)
                    server.login(SMTP_USER, SMTP_PASS)
                    server.send_message(email_msg)
            print(f"[EmailAlert] Da gui email canh bao {ev_type} ({slot_id}) toi {len(recipients)} tai khoan.")
        except Exception as exc:
            with self.lock:
                self.last_email_sent_ts.pop(cooldown_key, None)
            print(f"[EmailAlert] Loi gui email SMTP: {exc}")

    def dispatch_incident_email_async(self, event_row: Dict[str, Any]) -> None:
        sev = str(event_row.get("severity") or "").upper()
        if sev not in ("CRITICAL", "WARN"):
            return
        ev_type = str(event_row.get("event_type") or "SAFETY_EVENT").upper()
        if ev_type == "ALIGNMENT_REJECTED":
            return  # Do lech khong phai su co: khong email admin
        slot_id = _sanitize_slot_id(event_row.get("slot_id") or "ALL", allow_all=True)
        key = (ev_type, slot_id)
        now = time.time()
        with self.lock:
            last_t = self.last_email_sent_ts.get(key, 0.0)
            if (now - last_t) < EMAIL_COOLDOWN_SEC:
                return
            self.last_email_sent_ts[key] = now
            if len(self.last_email_sent_ts) > 64:
                oldest = sorted(self.last_email_sent_ts.items(), key=lambda kv: kv[1])[:16]
                for k_old, _ in oldest:
                    self.last_email_sent_ts.pop(k_old, None)
        self._bg_executor.submit(self._send_incident_email_sync, dict(event_row), key)

    def supabase_insert(self, table: str, rows: List[Dict[str, Any]], *, _dispatch_email: bool = True) -> bool:
        if _dispatch_email and table == "safety_events" and rows:
            for ev in rows:
                if isinstance(ev, dict):
                    self.dispatch_incident_email_async(ev)
        sb_key = SUPABASE_SERVICE_ROLE_KEY or SUPABASE_KEY
        if not SUPABASE_URL or not sb_key or not rows:
            return False
        url = f"{SUPABASE_URL}/rest/v1/{table}"
        headers = {
            "Content-Type": "application/json",
            "apikey": sb_key,
            "Prefer": "return=minimal",
        }
        if sb_key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {sb_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(rows, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers=headers,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return 200 <= resp.status < 300
        except Exception as exc:
            print(f"[Supabase] Loi ghi {table}: {exc}")
            return False

    def ingest_camera(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        details = payload.get("details") or []
        raw_slots = payload.get("slots") or []
        cam_occluded = bool(payload.get("occluded", False))
        cam_occupied = [0, 0, 0, 0]
        cam_cables = [0, 0, 0, 0]
        cam_aligned = [1, 1, 1, 1]
        rejected_slots: List[Tuple[str, str]] = []
        cleared_slots: List[str] = []

        if details:
            for idx in range(min(4, len(details))):
                d = details[idx] or {}
                sid = _sanitize_slot_id(d.get("id") or f"A0{idx + 1}")
                occ = bool(d.get("occupied", False)) and not cam_occluded
                al = str(d.get("alignment", "NONE") or "NONE").upper()
                cb = str(d.get("cableState", "NONE") or "NONE").upper()
                cam_occupied[idx] = 1 if occ else 0
                is_bad_align = occ and al in ("TILTED", "MISALIGNED")
                cam_aligned[idx] = 0 if is_bad_align else 1
                if (not cam_occluded) and cb == "CONNECTED":
                    cam_cables[idx] = 1
                # Khi Camera bi che (occluded=True), KHONG xoa nham canh bao anh do lech dang mo!
                # Luu y: Camera_Vision chi nhan dien sung sac khi xe da ALIGNED (quy tac 3 tang),
                # nen ngay khi phat hien xe do cheo/lech (is_bad_align) -> tu dong chup phong to can canh & khoa sac P2!
                if not cam_occluded:
                    if is_bad_align:
                        rejected_slots.append((sid, al))
                    elif (not occ) or al == "ALIGNED":
                        cleared_slots.append(sid)
        elif raw_slots and not cam_occluded:
            for idx in range(min(4, len(raw_slots))):
                cam_occupied[idx] = 1 if bool(raw_slots[idx]) else 0

        cam_pccc = bool(payload.get("pcccAlarm", False))

        with self.lock:
            self.latest_camera = payload
            self.last_camera_ts = now
            pccc_rising = cam_pccc and not self.last_cam_pccc
            occluded_rising = cam_occluded and not self.last_cam_occluded
            self.last_cam_pccc = cam_pccc
            self.last_cam_occluded = cam_occluded
            sig = (tuple(cam_occupied), tuple(cam_cables), tuple(cam_aligned), cam_occluded, cam_pccc)
            need_esp_sync = (sig != self.last_cam_sync_sig) or ((now - self.last_cam_sync_ts) >= CAM_ESP_SYNC_SEC)
            if need_esp_sync:
                self.last_cam_sync_sig = sig
                self.last_cam_sync_ts = now

        # Lưu cache ảnh cận cảnh từng ô
        slot_snaps_in = payload.get("slotSnapshots")
        if isinstance(slot_snaps_in, dict):
            with self.lock:
                for k, v in slot_snaps_in.items():
                    if isinstance(v, str) and v.startswith("data:image/"):
                        self.latest_slot_snapshots[_sanitize_slot_id(k)] = v

        # Chuẩn bị bản tin nhẹ (< 0.5 KB) của Camera AI (tách ảnh sang /alert_photo và tách gói edgeHandshake)
        cam_pub = {
            k: v
            for k, v in payload.items()
            if k not in ("slotSnapshots", "snapshotBase64", "imageDataUrl", "edgeHandshake")
        }
        cam_pub["hubTs"] = int(now * 1000)

        # Kiểm tra xem Camera_Vision và ESP32 đã chủ động bắt tay trực tiếp tại biên
        edge_hs = payload.get("edgeHandshake")
        pre_synced_edge = (
            isinstance(edge_hs, dict)
            and bool(edge_hs.get("synced"))
            and isinstance(edge_hs.get("espStatus"), dict)
        )

        # Kiểm tra quyết định Barie tự động 2 chiều trước khi bắt tay ESP32
        barrier_info = payload.get("barrier")
        send_auto_gate = False
        desired_gate = ""
        if isinstance(barrier_info, dict) and barrier_info.get("enabled") and not cam_occluded:
            desired_gate = str(barrier_info.get("gateCommand", "") or "").upper()
            if desired_gate in ("OPEN", "CLOSED"):
                with self.lock:
                    if pre_synced_edge:
                        gate_sent_at_edge = str(edge_hs.get("gateSent") or "").upper()
                        if gate_sent_at_edge in ("OPEN", "CLOSED"):
                            self.last_auto_gate_cmd = gate_sent_at_edge
                    elif now >= self.manual_gate_override_until and desired_gate != self.last_auto_gate_cmd:
                        send_auto_gate = True

        # BƯỚC 1: BẮT TAY CAMERA AI <-> ESP32 TRƯỚC KHI ĐẨY LÊN WEB
        lan_synced = False
        synced_esp: Optional[Dict[str, Any]] = None
        hs_rtt_ms: Optional[float] = None
        hs_seq = 0
        hs_mode = "camera_only"

        if pre_synced_edge:
            assert isinstance(edge_hs, dict)
            esp_from_edge = edge_hs["espStatus"]
            lan_synced = True
            synced_esp = esp_from_edge
            raw_rtt = edge_hs.get("rttMs")
            try:
                hs_rtt_ms = round(float(raw_rtt), 2) if raw_rtt is not None else None
            except (TypeError, ValueError):
                hs_rtt_ms = None
            hs_seq = int(edge_hs.get("syncSeq") or esp_from_edge.get("syncSeq") or 0)
            hs_mode = str(edge_hs.get("mode") or "direct_cam_esp_udp")
            edge_ip = str(edge_hs.get("espIp") or esp_from_edge.get("localIp") or "").strip()
            edge_port = int(edge_hs.get("espPort") or esp_from_edge.get("lanPort") or ESP32_LAN_PORT)
            with self.lock:
                if edge_ip and edge_ip != "0.0.0.0" and "." in edge_ip:
                    self.esp_lan_ip = edge_ip
                if 1 <= edge_port <= 65535:
                    self.esp_lan_port = edge_port
                self.latest_esp = _expand_esp_status(esp_from_edge, self.latest_esp)
                self.last_esp_ts = now
                self.esp_lwt = "online"
                self.direct_edge_ok_count += 1
                self.lan_handshake_ok_count += 1
                self.last_handshake_mode = hs_mode
                self.last_handshake_rtt_ms = hs_rtt_ms
            # Cập nhật lịch sử Supabase/phiên sạc nền (không chặn phản hồi HTTP < 2 ms cho Camera_Vision)
            self._bg_executor.submit(self._handle_esp_status, esp_from_edge)
            if need_esp_sync or edge_hs.get("gateSent"):
                rtt_log = f"{hs_rtt_ms:.1f} ms" if hs_rtt_ms is not None else "cached"
                print(
                    f"[Direct-Edge Cam<->ESP32] OK ({rtt_log}, {edge_ip or 'LAN'}) | "
                    f"occ={cam_occupied} cable={cam_cables} aligned={cam_aligned}"
                    + (f" gate={edge_hs.get('gateSent')}" if edge_hs.get("gateSent") else "")
                )

        ctrl_msg = {
            "camOccupied": cam_occupied,
            "camCable": cam_cables,
            "camAligned": cam_aligned,
            "camOccluded": cam_occluded,
            "camPccc": cam_pccc,
        }
        lan_ctrl_msg = dict(ctrl_msg)
        if send_auto_gate and desired_gate in ("OPEN", "CLOSED"):
            lan_ctrl_msg["gate"] = desired_gate
            lan_ctrl_msg["source"] = "camera-auto-barrier"

        # Dự phòng 1 (khi Camera chưa tự bắt tay trực tiếp): Hub bắt tay LAN UDP tới ESP32 (~3-15 ms)
        if (not lan_synced) and (need_esp_sync or send_auto_gate):
            lan_ok, lan_reply, lan_rtt, seq_used = self.handshake_esp_over_lan(lan_ctrl_msg)
            if lan_ok and lan_reply is not None:
                lan_synced = True
                synced_esp = lan_reply
                hs_rtt_ms = lan_rtt
                hs_seq = seq_used
                hs_mode = "lan_udp"
                if send_auto_gate and desired_gate in ("OPEN", "CLOSED"):
                    with self.lock:
                        self.last_auto_gate_cmd = desired_gate
                print(
                    f"[LAN-Handshake Hub<->ESP32] OK in {lan_rtt:.1f} ms | "
                    f"occ={cam_occupied} cable={cam_cables} aligned={cam_aligned}"
                    + (f" gate={desired_gate}" if send_auto_gate else "")
                )

        # Fallback EMQX Cloud nếu ESP32 ở khác mạng LAN / Wokwi / chưa lộ localIp
        mqtt_ok = False
        if not lan_synced and self.mqtt and self.mqtt.connected:
            if need_esp_sync:
                self.mqtt.publish(f"{TOPIC_PREFIX}/control", ctrl_msg, qos=0, retain=False)
                with self.lock:
                    self.mqtt_fallback_count += 1
                    self.last_handshake_mode = "mqtt_fallback"
                hs_mode = "mqtt_fallback"
                print(
                    f"[Fusion Cam->ESP32] occ={cam_occupied} cable={cam_cables} "
                    f"aligned={cam_aligned} occluded={cam_occluded} pccc={cam_pccc}"
                )
            if send_auto_gate and desired_gate in ("OPEN", "CLOSED"):
                gate_pub_ok = self.mqtt.publish(
                    f"{TOPIC_PREFIX}/control",
                    {
                        "gate": desired_gate,
                        "source": "camera-auto-barrier",
                        "direction": str(barrier_info.get("direction", "NONE")),
                        "carZone": str(barrier_info.get("carZone", "NONE")),
                        "statusCode": str(barrier_info.get("statusCode", "")),
                    },
                    qos=0,
                    retain=False,
                )
                if gate_pub_ok:
                    with self.lock:
                        self.last_auto_gate_cmd = desired_gate
                print(
                    f"[Auto-Barrier -> ESP32] gate={desired_gate} "
                    f"dir={barrier_info.get('direction')} zone={barrier_info.get('carZone')} "
                    f"status={barrier_info.get('statusCode')}"
                )

        # BƯỚC 2: ĐÓNG 1 GÓI HỢP NHẤT (FUSED) ĐẨY LÊN WEB & EMQX
        with self.lock:
            esp_for_web = synced_esp if synced_esp is not None else (
                self.latest_esp if (now - self.last_esp_ts) < 12.0 else None
            )
            fused_payload = self._build_fused_payload(
                cam_pub=cam_pub,
                esp_data=esp_for_web,
                mode=hs_mode,
                rtt_ms=hs_rtt_ms,
                sync_seq=hs_seq,
                now=now,
                synced=lan_synced,
            )
            self.latest_fused = fused_payload

        if self.mqtt and self.mqtt.connected:
            # 1. Đẩy 1 gói đồng bộ duy nhất /fused (chứa sẵn Camera + ESP32 đã bắt tay xong + metadata ESP8266 Master)
            mqtt_ok = self.mqtt.publish(f"{TOPIC_PREFIX}/fused", fused_payload, qos=0, retain=False)
            # 2. Giữ tương thích ngược /camera; CHỈ đẩy /status làm dự phòng nếu ESP8266 Master không online (>10s)
            self.mqtt.publish(f"{TOPIC_PREFIX}/camera", cam_pub, qos=0, retain=False)
            with self.lock:
                master_publishing = (now - self.last_master_mqtt_ts) <= 10.0
            if lan_synced and synced_esp is not None and not master_publishing:
                self.mqtt.publish(f"{TOPIC_PREFIX}/status", synced_esp, qos=0, retain=True)

        # 3. CHỈ lưu đệm ảnh cận cảnh
        # Thông báo + ảnh chỉ được đẩy lên Web khi người dùng chủ động bấm cấp sạc
        inline_b64_global = str(payload.get("snapshotBase64") or payload.get("imageDataUrl") or "")
        if inline_b64_global.startswith("data:image/"):
            with self.lock:
                for sid, _al in rejected_slots:
                    if not self.latest_slot_snapshots.get(sid):
                        self.latest_slot_snapshots[sid] = inline_b64_global
        for sid in cleared_slots:
            with self.lock:
                self.latest_slot_snapshots.pop(sid, None)
            self.clear_alignment_alert(sid)

        if occluded_rising:
            print("[Camera AI][P2] Ong kinh Camera bi che (occluded=true) -> Fail-Safe: giu xe dang sac, chan xe moi!")
            self.enqueue_supabase_insert(
                "safety_events",
                [
                    {
                        "lot_id": LOT_ID,
                        "slot_id": "ALL",
                        "severity": "WARN",
                        "event_type": "CAMERA_OCCLUDED",
                        "message": "[P2][Camera_Vision] Ống kính Camera bị che khuất — Kích hoạt Fail-Safe (giữ xe đang sạc, chặn cấp sạc mới)",
                    }
                ],
            )

        if pccc_rising:
            self.enqueue_supabase_insert(
                "safety_events",
                [
                    {
                        "lot_id": LOT_ID,
                        "slot_id": "ALL",
                        "severity": "CRITICAL",
                        "event_type": "PCCC_ALARM",
                        "message": "[P0][Camera_Vision] Kích hoạt báo động PCCC từ Camera AI -> Đã gửi lệnh ngắt khẩn ESP32",
                    }
                ],
            )

        with self.lock:
            hint_ip = self.esp_lan_ip
            hint_port = self.esp_lan_port
            manual_override_rem = round(max(0.0, self.manual_gate_override_until - time.time()), 2)

        return {
            "accepted": True,
            "mqtt": mqtt_ok,
            "lanSynced": lan_synced,
            "handshakeMode": hs_mode,
            "handshakeRttMs": hs_rtt_ms,
            "espLanIp": hint_ip,
            "espLanPort": hint_port,
            "manualGateOverrideSec": manual_override_rem,
            "camOccupied": cam_occupied,
            "camCable": cam_cables,
            "camAligned": cam_aligned,
            "camOccluded": cam_occluded,
            "camPccc": cam_pccc,
            "rejectedSlots": [s for s, _ in rejected_slots],
        }

    def handle_mqtt_message(self, topic: str, payload_bytes: bytes) -> None:
        text = payload_bytes.decode("utf-8", errors="ignore").strip()
        if topic.endswith("/lwt"):
            lwt_val = text.lower()
            with self.lock:
                self.esp_lwt = lwt_val
            print(f"[ESP32 LWT] {lwt_val}")
            if lwt_val == "offline":
                self.enqueue_supabase_insert(
                    "safety_events",
                    [
                        {
                            "lot_id": LOT_ID,
                            "slot_id": "ALL",
                            "severity": "WARN",
                            "event_type": "DEVICE_OFFLINE",
                            "message": "[EMQX] Mất kết nối từ mạch ESP32 (LWT offline)",
                        }
                    ],
                )
            return

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return

        if topic.endswith("/status"):
            self._handle_esp_status(data)
        elif topic.endswith("/control"):
            if data.get("action") == "capture_misaligned":
                sid = _sanitize_slot_id(data.get("slotId") or "A01")
                al = str(data.get("alignment") or "MISALIGNED").upper()
                if al not in ("TILTED", "MISALIGNED"):
                    al = "MISALIGNED"
                now = time.time()
                with self.lock:
                    last_t = self.last_align_alert_ts.get(sid, 0.0)
                    prev_al = (self.active_align_alerts.get(sid) or {}).get("alignment")
                    should_capture = (prev_al != al) or ((now - last_t) >= 2.0)
                if should_capture:
                    self.capture_alignment_photo(sid, al, user_charge_attempt=True)
            # Ghi nhận quyền ưu tiên điều khiển tay Barie từ Web SEPCS (20s) để auto-barrier không đè lệnh người dùng
            gate_cmd_in = str(data.get("gate", "") or "").upper()
            if gate_cmd_in in ("OPEN", "CLOSED") and data.get("source") != "camera-auto-barrier":
                with self.lock:
                    self.manual_gate_override_until = time.time() + 20.0
                    self.last_auto_gate_cmd = gate_cmd_in
            elif str(data.get("gateMode", "") or "").upper() == "AUTO":
                with self.lock:
                    self.manual_gate_override_until = 0.0
                    self.last_auto_gate_cmd = None

    def _handle_esp_status(self, data: Dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        now = time.time()
        fsm = str(data.get("state", "NORMAL")).upper()
        board = str(data.get("board", "ESP32"))
        priority_level = str(data.get("priorityLevel", "P5") or "P5").upper()
        priority_reason = str(data.get("priorityReason", "") or "").strip()
        gas_pct = _safe_int(data.get("gas_pct"), None) if data.get("gas_ok", True) else None
        actuators = data.get("actuators") if isinstance(data.get("actuators"), dict) else {}
        fan_pct = _safe_int(actuators.get("fanLevel"), 0)
        if fan_pct is None:
            fan_pct = 0
        slots = data.get("slots") if isinstance(data.get("slots"), list) else []

        dedup_slots = tuple(
            (
                str(s.get("id") or ""),
                str(s.get("status") or ""),
                _safe_int(s.get("chargePower"), 0),
                bool(s.get("occupied", False)),
            )
            for s in slots[:4]
            if isinstance(s, dict)
        )
        dedup_key = (
            _safe_int(data.get("syncSeq"), 0),
            _safe_int(data.get("uptime_ms"), 0),
            fsm,
            priority_level,
            gas_pct,
            dedup_slots,
        )

        local_ip_in = str(data.get("localIp") or "").strip()
        lan_port_in = _safe_int(data.get("lanPort"), 0) or 0
        closed_sessions: List[Dict[str, Any]] = []
        should_log_telemetry = False
        with self.lock:
            if (
                self._last_esp_dedup_key == dedup_key
                and (now - self._last_esp_dedup_ts) < 0.6
            ):
                return
            self._last_esp_dedup_key = dedup_key
            self._last_esp_dedup_ts = now

            if local_ip_in and local_ip_in != "0.0.0.0" and "." in local_ip_in:
                if self.esp_lan_ip != local_ip_in:
                    print(f"[LAN-Edge] Tu dong phat hien IP ESP32 tren Wi-Fi LAN: {local_ip_in}:{lan_port_in or self.esp_lan_port}")
                self.esp_lan_ip = local_ip_in
            if 1 <= lan_port_in <= 65535:
                self.esp_lan_port = lan_port_in
            if data.get("espNowMaster"):
                self.last_master_mqtt_ts = now
                self.latest_master_meta = {
                    "espNowMaster": True,
                    "espNowPaired": bool(data.get("espNowPaired", True)),
                    "masterIp": str(data.get("masterIp") or ""),
                    "masterMac": str(data.get("masterMac") or ""),
                    "masterChannel": _safe_int(data.get("masterChannel"), 0) or 0,
                    "masterDisplay": str(data.get("masterDisplay") or "NONE"),
                    "masterPins": str(data.get("masterPins") or ""),
                }
            self.latest_esp = self._enrich_esp_with_master_meta(data, now) or data
            self.last_esp_ts = now
            self.esp_lwt = "online"
            if data.get("edgePaired") and str(data.get("edgePeer") or "").lower() == "camera_vision":
                self.last_handshake_mode = "direct_cam_esp_udp"
            cam_fresh = (now - self.last_camera_ts) < 12.0
            esp_cam_fused = bool(data.get("camFusion", False))
            cam_details = (self.latest_camera.get("details") or []) if cam_fresh else []
            prev_fsm = self.last_fsm_state
            prev_prio = self.last_priority_level
            self.last_fsm_state = fsm
            self.last_priority_level = priority_level
            self.last_priority_reason = priority_reason

            # Theo dõi mở/đóng phiên sạc (active_sessions được bảo vệ trong self.lock)
            for idx, s in enumerate(slots):
                if not isinstance(s, dict):
                    continue
                sid = _sanitize_slot_id(s.get("id") or f"A0{idx + 1}")
                chg_pwr = _safe_int(s.get("chargePower"), 0) or 0
                is_charging = str(s.get("status", "EMPTY")).upper() == "CHARGING" and chg_pwr > 0
                if is_charging and sid not in self.active_sessions:
                    self.active_sessions[sid] = {
                        "started_at": now,
                        "start_soc": _safe_int(s.get("soc"), None),
                        "energy_start": _safe_float(s.get("energy_kwh_total"), None),
                    }
                elif (not is_charging) and sid in self.active_sessions:
                    sess = self.active_sessions.pop(sid)
                    energy_start = sess.get("energy_start")
                    energy_end = _safe_float(s.get("energy_kwh_total"), None)
                    kwh = round(energy_end - energy_start, 3) if energy_start is not None and energy_end is not None and math.isfinite(energy_start) and math.isfinite(energy_end) and energy_start >= 0 and energy_end >= energy_start else None
                    stop_reason = session_stop_reason(fsm, s)
                    started_iso = datetime.datetime.fromtimestamp(sess["started_at"], tz=datetime.timezone.utc).isoformat()
                    ended_iso = datetime.datetime.fromtimestamp(now, tz=datetime.timezone.utc).isoformat()
                    start_soc = sess.get("start_soc")
                    if start_soc is not None and not 0 <= start_soc <= 100:
                        start_soc = None
                    end_soc = _safe_int(s.get("soc"), None)
                    if end_soc is not None and not 0 <= end_soc <= 100:
                        end_soc = None
                    target_soc = _safe_int(s.get("targetSoc"), None)
                    if target_soc is not None and not 1 <= target_soc <= 100:
                        target_soc = None
                    closed_sessions.append(
                        {
                            "lot_id": LOT_ID,
                            "slot_id": sid,
                            "started_at": started_iso,
                            "ended_at": ended_iso,
                            "start_soc": start_soc,
                            "end_soc": end_soc,
                            "target_soc": target_soc,
                            "energy_kwh": kwh,
                            "measurement_source": "telemetry",
                            "stop_reason": stop_reason,
                        }
                    )

            if now - self.last_db_log_ts >= LOG_INTERVAL_SEC:
                self.last_db_log_ts = now
                should_log_telemetry = True

        if priority_level != prev_prio:
            print(f"[ESP32 Priority] {prev_prio} -> {priority_level}: {priority_reason or fsm}")

        self._observe_desktop_toasts(data, fsm, priority_level, slots, gas_pct)

        # 1. Ghi sự kiện an toàn tức thì khi chuyển trạng thái
        if fsm != prev_fsm and fsm in ("TRIPPED", "FAULT", "WARNING", "STOPPED", "NORMAL"):
            sev = "CRITICAL" if fsm in ("TRIPPED", "FAULT") else ("WARN" if fsm in ("WARNING", "STOPPED") else "INFO")
            active_temps: List[float] = []
            for s in slots:
                if isinstance(s, dict) and s.get("tempActive", True):
                    tc = _safe_float(s.get("tempC"), None)
                    if tc is not None:
                        active_temps.append(tc)
            reason_suffix = f" — {priority_reason}" if priority_reason else ""
            # Nguyen nhan ngat P0 (tripSources tu ESP32 -> ESP8266 -> MQTT): bit1 thu cong, 2 camera, 4 nhiet, 8 khi gas
            trip_mask = int(_safe_float(data.get("tripSources"), 0) or 0)
            trip_names = [
                name
                for bit, name in ((1, "Ngat khan thu cong"), (2, "Camera AI bao chay/khoi"), (4, "Qua nhiet/tang nhiet nhanh"), (8, "Khi gas nguy hiem"))
                if trip_mask & bit
            ]
            trip_suffix = f" | tripSources={trip_mask} ({' + '.join(trip_names)})" if trip_names else ""
            self.enqueue_supabase_insert(
                "safety_events",
                [
                    {
                        "lot_id": LOT_ID,
                        "slot_id": "ALL",
                        "severity": sev,
                        "event_type": fsm,
                        "temp_c": max(active_temps) if active_temps else None,
                        "gas_pct": gas_pct,
                        "message": f"[{priority_level}][Fusion {board}] {prev_fsm} -> {fsm}{reason_suffix}{trip_suffix}",
                    }
                ],
            )

        # 2. Ghi các phiên sạc vừa kết thúc
        for sess_row in closed_sessions:
            self.enqueue_supabase_insert("charging_sessions", [sess_row])
            print(f"[Session] Luu phien sac {sess_row['slot_id']} ({sess_row['stop_reason']}, {sess_row['energy_kwh']} kWh)")

        # 3. Lưu log hợp nhất (Camera AI + ESP32) theo chu kỳ LOG_INTERVAL_SEC
        if not should_log_telemetry:
            return

        rows = []
        is_fused = cam_fresh or esp_cam_fused
        for idx, s in enumerate(slots):
            if not isinstance(s, dict):
                continue
            cam_d = cam_details[idx] if idx < len(cam_details) else {}
            temp_active = s.get("tempActive", s.get("tempC") is not None)
            esp_align = s.get("alignment") or (
                "MISALIGNED" if s.get("alignBlocked") else ("ALIGNED" if s.get("occupied") else "NONE")
            )
            rows.append(
                {
                    "lot_id": LOT_ID,
                    "board": f"{board}+CAM" if is_fused else board,
                    "slot_id": _sanitize_slot_id(s.get("id") or f"A0{idx + 1}"),
                    "occupancy": str(s.get("status", "EMPTY") or "EMPTY"),
                    "alignment": str(cam_d.get("alignment") or esp_align),
                    "cable_state": str(cam_d.get("cableState") or s.get("cable", "NONE")),
                    "temp_c": _safe_float(s.get("tempC"), None) if temp_active else None,
                    "gas_pct": gas_pct,
                    "dist_cm": _safe_float(s.get("distCm"), None) if s.get("ultraOk", True) else None,
                    "fan_pct": fan_pct,
                    "fsm_state": fsm,
                    "source": "fusion" if is_fused else "mqtt",
                }
            )
        if rows:
            self.enqueue_supabase_insert("telemetry_logs", rows)

    def health_snapshot(self) -> Dict[str, Any]:
        now = time.time()
        with self.lock:
            esp_fresh = (now - self.last_esp_ts) < 10.0
            esp_cam_fused = esp_fresh and bool(self.latest_esp.get("camFusion", False))
            master_age = round(now - self.last_master_mqtt_ts, 1) if self.last_master_mqtt_ts > 0 else None
            master_online = bool(master_age is not None and master_age < 12.0)
            master_paired = bool(
                (master_online and self.latest_master_meta.get("espNowPaired", True))
                or (esp_fresh and self.latest_esp.get("espNowMasterPaired", False))
            )
            return {
                "ok": True,
                "emqxConnected": bool(self.mqtt and self.mqtt.connected),
                "emqxHost": f"{EMQX_HOST}:{EMQX_PORT}",
                "topicPrefix": TOPIC_PREFIX,
                "espLwt": self.esp_lwt,
                "espFresh": esp_fresh,
                "cameraFresh": (now - self.last_camera_ts) < 12.0 or esp_cam_fused,
                "camOccluded": self.last_cam_occluded or (esp_fresh and bool(self.latest_esp.get("camOccluded", False))),
                "priorityLevel": self.last_priority_level,
                "priorityReason": self.last_priority_reason,
                "supabaseConfigured": bool(SUPABASE_URL and SUPABASE_KEY),
                "dbSavedBatches": self.db_saved_batches,
                "esp8266Master": {
                    "online": master_online,
                    "paired": master_paired,
                    "masterIp": str(self.latest_master_meta.get("masterIp") or ""),
                    "masterMac": str(self.latest_master_meta.get("masterMac") or ""),
                    "channel": int(self.latest_master_meta.get("masterChannel") or 0),
                    "display": str(self.latest_master_meta.get("masterDisplay") or "NONE"),
                    "pins": str(self.latest_master_meta.get("masterPins") or ""),
                    "lastRxAgeSec": master_age,
                },
                "edgeHandshake": {
                    "enabled": ENABLE_LAN_EDGE_SYNC,
                    "edgePaired": esp_fresh and bool(self.latest_esp.get("edgePaired", False)),
                    "espLanIp": self.esp_lan_ip,
                    "espLanPort": self.esp_lan_port,
                    "mode": self.last_handshake_mode,
                    "lastRttMs": self.last_handshake_rtt_ms,
                    "directCamEspCount": self.direct_edge_ok_count,
                    "lanSuccessCount": self.lan_handshake_ok_count,
                    "mqttFallbackCount": self.mqtt_fallback_count,
                },
            }


HUB = SepcsFusionHub()


# 4. HTTP SERVER (:18891 — CAMERA AI + WEB SEPCS)
class HubRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def setup(self) -> None:
        super().setup()
        try:
            self.connection.settimeout(15.0)
        except Exception:
            pass

    def log_message(self, fmt: str, *args: Any) -> None:
        # Giữ console gọn, chỉ log các sự kiện chính
        pass

    def _send_cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("X-Content-Type-Options", "nosniff")

    def _send_json(self, code: int, obj: Any, force_close: bool = False) -> None:
        body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        self._send_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if force_close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        path = urllib.parse.unquote(self.path.split("?", 1)[0])
        if EV_DEVICE_TOKEN:
            auth_hdr = str(self.headers.get("Authorization") or "").strip()
            expected_hdr = f"Bearer {EV_DEVICE_TOKEN}"
            if not hmac.compare_digest(auth_hdr, expected_hdr):
                self._send_json(401, {"accepted": False, "error": "Unauthorized device token"})
                return
        raw_len_hdr = self.headers.get("Content-Length", "0")
        try:
            length = int(str(raw_len_hdr or "0").strip())
        except ValueError:
            self._send_json(400, {"accepted": False, "error": "Invalid Content-Length"}, force_close=True)
            return
        if length < 0:
            self._send_json(400, {"accepted": False, "error": "Negative Content-Length"}, force_close=True)
            return
        if length > 1048576:
            self._send_json(413, {"accepted": False, "error": "Payload too large (max 1 MiB)"}, force_close=True)
            return
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8", errors="ignore"))
        except json.JSONDecodeError:
            self._send_json(400, {"accepted": False, "error": "Invalid JSON"})
            return
        if not isinstance(data, dict):
            self._send_json(400, {"accepted": False, "error": "JSON body must be an object"})
            return

        if path == "/api/camera-slots":
            res = HUB.ingest_camera(data)
            self._send_json(200, res)
            return
        if path == "/api/camera-snapshot":
            sid = _sanitize_slot_id(data.get("slotId") or "A01")
            if bool(data.get("cleared", False)):
                with HUB.lock:
                    HUB.latest_slot_snapshots.pop(sid, None)
                HUB.clear_alignment_alert(sid)
                self._send_json(200, {"ok": True, "cleared": True, "slotId": sid})
                return
            al = str(data.get("alignment") or "MISALIGNED").upper()
            if al not in ("TILTED", "MISALIGNED"):
                al = "MISALIGNED"
            extra_b64 = str(data.get("imageDataUrl") or data.get("snapshotBase64") or "")
            if extra_b64.startswith("data:image/"):
                with HUB.lock:
                    HUB.latest_slot_snapshots[sid] = extra_b64
            # Ảnh gửi thụ động từ Camera_Vision chỉ lưu đệm trong RAM
            # Chỉ khi người dùng chủ động bấm cấp sạc
            if not bool(data.get("userChargeAttempt", False)):
                self._send_json(200, {"ok": True, "cached": True, "slotId": sid})
                return
            now = time.time()
            with HUB.lock:
                last_t = HUB.last_align_alert_ts.get(sid, 0.0)
                prev_al_obj = HUB.active_align_alerts.get(sid)
                if prev_al_obj is not None and prev_al_obj.get("alignment") == al and (now - last_t) < 2.0:
                    self._send_json(200, {"ok": True, "throttled": True, "alert": prev_al_obj})
                    return
            alert_obj = HUB.capture_alignment_photo(sid, al, extra_b64, user_charge_attempt=True)
            self._send_json(200, {"ok": True, "alert": alert_obj})
            return

        if path == "/api/desktop-notify":
            peer = str((self.client_address or ("", 0))[0] or "")
            if peer not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                self._send_json(403, {"ok": False, "error": "Loopback only"})
                return
            title = str(data.get("title") or "").strip()[:120]
            if not title:
                self._send_json(400, {"ok": False, "error": "Missing title"})
                return
            sent = HUB.send_desktop_toast(
                str(data.get("key") or title)[:80],
                title,
                str(data.get("body") or "")[:260],
                url=str(data.get("url") or "http://127.0.0.1:3001/"),
                action_label=str(data.get("actionLabel") or "Mở SEPCS")[:40],
                urgent=(str(data.get("severity") or "") == "err"),
                force=bool(data.get("force", False)),
            )
            self._send_json(200, {"ok": True, "sent": sent})
            return

        self._send_json(404, {"error": "Not found"})

    def _strip_cam_payload(self, cam: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(cam, dict) or not cam:
            return {"source": "camera-vision", "slots": [0, 0, 0, 0], "details": []}
        return {
            k: v
            for k, v in cam.items()
            if k not in ("slotSnapshots", "snapshotBase64", "imageDataUrl", "edgeHandshake")
        }

    def _serve_get_or_head(self, send_body: bool) -> None:
        path = urllib.parse.unquote(self.path.split("?", 1)[0])
        if path == "/api/hub/health":
            self._send_json(200, HUB.health_snapshot())
            return
        if path == "/api/camera-slots":
            with HUB.lock:
                payload = self._strip_cam_payload(HUB.latest_camera)
            self._send_json(200, payload)
            return
        if path == "/api/fused-state":
            with HUB.lock:
                payload = HUB.latest_fused or {
                    "source": "sepcs-edge-fusion",
                    "hubTs": int(time.time() * 1000),
                    "handshake": {"mode": HUB.last_handshake_mode, "synced": False, "rttMs": HUB.last_handshake_rtt_ms},
                    "camera": self._strip_cam_payload(HUB.latest_camera) if HUB.latest_camera else None,
                    "esp": HUB.latest_esp,
                }
            self._send_json(200, payload)
            return

        if path.startswith("/api/"):
            self._send_json(404, {"error": "Not found"})
            return
        if path in ("", "/", "/index.html", "/front_end", "/front_end/", "/sepcs.html"):
            # Node serves the React application
            port = os.environ.get("PORT", "3001")
            target = os.environ.get("SEPCS_WEB_APP_URL", f"http://127.0.0.1:{port}").rstrip("/") + "/"
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send_json(404, {"error": "Web assets are served by the Node application"})

    def do_HEAD(self) -> None:
        self._serve_get_or_head(send_body=False)

    def do_GET(self) -> None:
        self._serve_get_or_head(send_body=True)


def main() -> None:
    print("==========================================================================")
    print("  SEPCS HUB: Camera AI <-> ESP32 Slave <-> ESP8266 Master <-> EMQX/Web")
    print("==========================================================================")
    print(f"  HTTP (Camera & Web) : http://127.0.0.1:{HTTP_PORT}/")
    print(f"  Camera Endpoint     : POST http://127.0.0.1:{HTTP_PORT}/api/camera-slots")
    print(f"  MQTT Broker         : {EMQX_HOST}:{EMQX_PORT} ({'TLS' if EMQX_TLS else 'TCP noi bo, khong TLS'}, user={EMQX_USER})")
    print(f"  Supabase DB         : {SUPABASE_URL} ({'OK' if SUPABASE_KEY else 'CHUA CO KEY'})")
    print("=================================================================")

    if not EMQX_PASS:
        print("[CANH BAO] Chua co EMQX_PASS — chi nhan HTTP cuc bo, chua day len EMQX!")
    else:
        def _on_conn() -> None:
            assert HUB.mqtt is not None
            HUB.mqtt.publish(f"{TOPIC_PREFIX}/hub_lwt", "online", qos=0, retain=True)
            # Xóa gói retained /alert_photo cũ
            HUB.mqtt.publish(
                f"{TOPIC_PREFIX}/alert_photo",
                {"cleared": True, "ts": int(time.time() * 1000)},
                qos=0,
                retain=True,
            )
            HUB.mqtt.subscribe(f"{TOPIC_PREFIX}/status", qos=0)
            HUB.mqtt.subscribe(f"{TOPIC_PREFIX}/lwt", qos=0)
            HUB.mqtt.subscribe(f"{TOPIC_PREFIX}/control", qos=0)

        HUB.mqtt = TlsMqttClient(
            host=EMQX_HOST,
            port=EMQX_PORT,
            username=EMQX_USER,
            password=EMQX_PASS,
            client_id=f"sepcs-hub-{int(time.time()) & 0xffff:x}-{secrets.token_hex(2)}",
            lwt_topic=f"{TOPIC_PREFIX}/hub_lwt",
            lwt_payload="offline",
            on_connect=_on_conn,
            on_message=HUB.handle_mqtt_message,
            use_tls=EMQX_TLS,
        )
        HUB.mqtt.start()

    HUB.start_lan_udp(0)
    server = QuietHTTPServer((HTTP_HOST, HTTP_PORT), HubRequestHandler)
    print(f"[HUB] San sang! Hay mo Camera_Vision va Web SEPCS http://127.0.0.1:{HTTP_PORT}/")
    print(f"[HUB] LAN Edge Fusion: {'BAT' if ENABLE_LAN_EDGE_SYNC else 'TAT'} (ESP32 LAN={HUB.esp_lan_ip or 'tu dong phat hien qua /status'}:{HUB.esp_lan_port})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[HUB] Dang dung...")
    finally:
        HUB.stop_lan_udp()
        if HUB.mqtt:
            try:
                HUB.mqtt.publish(f"{TOPIC_PREFIX}/hub_lwt", "offline", qos=0, retain=True)
                time.sleep(0.15)
            except Exception:
                pass
            HUB.mqtt.stop()
        server.server_close()


if __name__ == "__main__":
    main()
