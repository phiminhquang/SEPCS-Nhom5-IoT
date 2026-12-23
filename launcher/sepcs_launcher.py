#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SEPCS Local Control Center v2.0 — Launcher
======================================================================
Ứng dụng điều khiển hợp nhất cho toàn bộ hệ thống SEPCS chạy LOCAL ngay trên máy
(KHÔNG cần deploy lên Vercel):
  1. Web App Local & Hub  (cloud_hub/sepcs_cloud_hub.py — API Python tại
     http://127.0.0.1:18891/ và LAN http://<IP>:18891/, đồng bộ EMQX & Supabase)
  2. Camera Vision AI     (camera_vision/app.py --auto-connect — EZVIZ 1080p, ONNX,
     bắt tay trực tiếp ESP32 qua LAN UDP & liên kết Local Hub :18891)
  3. ESP32 Phần Cứng      (Tự nhận cổng USB COM, cấu hình nhanh Wi-Fi trong esp32/esp_slave,
     nạp firmware 1 nút qua Arduino CLI, theo dõi 4 ô A01–A04 & cảm biến trực tiếp)

Chạy nhanh:
  - Nhấp đúp       : launcher/START_SEPCS.bat (hoặc lối tắt Desktop SEPCS Control Center)
  - Dừng khẩn cấp  : launcher/STOP_SEPCS.bat
  - Tạo lối tắt    : python launcher/sepcs_launcher.py --create-shortcut
  - Kiểm tra nhanh : python launcher/sepcs_launcher.py --check
  - Dừng qua CLI   : python launcher/sepcs_launcher.py --stop-all
"""

from __future__ import annotations

import argparse
from collections import deque
import datetime
import importlib.util
import json
import os
import pathlib
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple


# 1. ĐƯỜNG DẪN & HẰNG SỐ HỆ THỐNG
LAUNCHER_VERSION = "3.0"
IS_FROZEN = bool(getattr(sys, "frozen", False))
EXE_NAME = "SEPCS_Control_Center.exe"
_FALLBACK_PROJECT_ROOT = pathlib.Path(r"D:\Iot_va_Ung_dung\Project")


def _resolve_roots() -> Tuple[pathlib.Path, pathlib.Path]:
    """Tự xác định thư mục launcher/ và thư mục gốc dự án cho cả bản .py lẫn bản .exe đóng gói."""
    if IS_FROZEN:
        exe_dir = pathlib.Path(sys.executable).resolve().parent
        if (exe_dir / "cloud_hub").is_dir() and (exe_dir / "camera_vision").is_dir():
            return exe_dir / "launcher", exe_dir
        if (exe_dir.parent / "cloud_hub").is_dir() and (exe_dir.parent / "camera_vision").is_dir():
            return exe_dir, exe_dir.parent
        env_root = os.environ.get("SEPCS_PROJECT_ROOT", "").strip()
        if env_root:
            p = pathlib.Path(env_root)
            if (p / "cloud_hub").is_dir():
                return p / "launcher", p
        if (_FALLBACK_PROJECT_ROOT / "cloud_hub").is_dir():
            return _FALLBACK_PROJECT_ROOT / "launcher", _FALLBACK_PROJECT_ROOT
        return exe_dir, exe_dir
    launcher_dir = pathlib.Path(__file__).resolve().parent
    return launcher_dir, launcher_dir.parent


def _resolve_icon_file(launcher_dir: pathlib.Path) -> pathlib.Path:
    direct = launcher_dir / "sepcs_icon.ico"
    if direct.is_file():
        return direct
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = pathlib.Path(meipass) / "sepcs_icon.ico"
        if bundled.is_file():
            return bundled
    return direct


LAUNCHER_DIR, PROJECT_ROOT = _resolve_roots()
CLOUD_HUB_DIR = PROJECT_ROOT / "cloud_hub"
CLOUD_HUB_SCRIPT = CLOUD_HUB_DIR / "sepcs_cloud_hub.py"
CLOUD_HUB_ENV = CLOUD_HUB_DIR / ".env.local"
CAMERA_DIR = PROJECT_ROOT / "camera_vision"
CAMERA_SCRIPT = CAMERA_DIR / "app.py"
CAMERA_CONFIG_FILE = CAMERA_DIR / "config" / "camera_config.json"
WEB_APP_INDEX = PROJECT_ROOT / "index.html"
NODE_SERVER_SCRIPT = PROJECT_ROOT / "server.js"
NODE_DIST_INDEX = PROJECT_ROOT / "dist" / "index.html"
ROOT_ENV_FILE = PROJECT_ROOT / ".env"
WEB_PANEL_SCRIPT = LAUNCHER_DIR / "web_panel.py"
WEBVIEW_DATA_DIR = LAUNCHER_DIR / "webview_data"
FIRMWARE_DIR = PROJECT_ROOT / "firmware" / "esp32" / "esp_slave"   # 21/12: tu firmware/board
BOARD_INO = FIRMWARE_DIR / "esp_slave.ino"
BOARD_SECRETS = FIRMWARE_DIR / "Secrets.h"
ESP8266_DIR = PROJECT_ROOT / "firmware" / "esp8266" / "esp_master"   # 21/12: tu firmware/esp8266_display
ESP8266_INO = ESP8266_DIR / "esp_master.ino"
ESP8266_SECRETS = ESP8266_DIR / "Secrets.h"
ARDUINO_CLI_CONFIG = pathlib.Path.home() / ".arduinoIDE" / "arduino-cli.yaml"
ICON_FILE = _resolve_icon_file(LAUNCHER_DIR)
PREFS_FILE = LAUNCHER_DIR / "launcher_config.json"
LOG_DIR = LAUNCHER_DIR / "logs"
LOG_FILE = LOG_DIR / "sepcs_latest.log"
LOG_PREV_FILE = LOG_DIR / "sepcs_prev.log"

SINGLE_INSTANCE_HOST = "127.0.0.1"
SINGLE_INSTANCE_PORT = 18899
ESP32_FQBN = "esp32:esp32:esp32"
ESP8266_FQBN = "esp8266:esp8266:nodemcuv2"
ESP8266_UPLOAD_FQBN = "esp8266:esp8266:nodemcuv2:baud=115200"

DEFAULT_PREFS: Dict[str, Any] = {
    "open_web": True,
    "auto_cam": True,
    "stop_on_close": True,
    "watchdog_enabled": True,
    "log_filter": "Tất cả",
    "embed_windows": True,
}

LOG_FILTERS = ("Tất cả", "WEB", "HUB", "CAM", "ESP32", "LỖI")
NAV_TABS = ("Điều khiển", "Web App", "Camera AI")


# 2. TIỆN ÍCH CẤU HÌNH, MẠNG & PHẦN CỨNG
def _no_window_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def load_launcher_prefs() -> Dict[str, Any]:
    prefs = dict(DEFAULT_PREFS)
    if PREFS_FILE.is_file():
        try:
            raw = json.loads(PREFS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in DEFAULT_PREFS.items():
                    if k in raw and isinstance(raw[k], type(v)):
                        prefs[k] = raw[k]
                if prefs.get("log_filter") not in LOG_FILTERS:
                    prefs["log_filter"] = "Tất cả"
        except Exception:
            pass
    return prefs


def save_launcher_prefs(prefs: Dict[str, Any]) -> None:
    try:
        clean = {k: prefs.get(k, v) for k, v in DEFAULT_PREFS.items()}
        PREFS_FILE.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def detect_lan_ip() -> str:
    """Lấy IPv4 LAN hiện tại của máy tính (hỗ trợ tự cập nhật khi đổi Wi-Fi)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.6)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass
    return "127.0.0.1"


def _read_node_port() -> int:
    env_port = os.environ.get("PORT", "").strip()
    if env_port.isdigit():
        return int(env_port)
    if ROOT_ENV_FILE.is_file():
        try:
            for raw in ROOT_ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "PORT":
                    val = v.strip().strip('"').strip("'")
                    if val.isdigit():
                        return int(val)
        except Exception:
            pass
    return 3001


def load_hub_settings() -> Dict[str, Any]:
    """Đọc cổng Node Web (:3001) từ .env và Python Hub (:18891) từ cloud_hub/.env.local."""
    port = 18891
    cloud_url = "https://sepcs.vercel.app/"
    if CLOUD_HUB_ENV.is_file():
        try:
            for raw in CLOUD_HUB_ENV.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k == "SEPCS_HTTP_PORT" and v.isdigit():
                    port = int(v)
                elif k == "SEPCS_WEB_URL" and v:
                    cloud_url = v
        except Exception:
            pass
    node_port = _read_node_port()
    lan_ip = detect_lan_ip()
    node_local_url = f"http://127.0.0.1:{node_port}/"
    node_lan_url = f"http://{lan_ip}:{node_port}/"
    hub_local_url = f"http://127.0.0.1:{port}/"
    return {
        "http_port": port,
        "node_port": node_port,
        "lan_ip": lan_ip,
        "local_web_url": node_local_url,
        "lan_web_url": node_lan_url,
        "node_local_url": node_local_url,
        "node_lan_url": node_lan_url,
        "node_health_url": f"http://127.0.0.1:{node_port}/api/health",
        "hub_local_url": hub_local_url,
        "cloud_web_url": cloud_url,
        "health_url": f"http://127.0.0.1:{port}/api/hub/health",
        "fused_url": f"http://127.0.0.1:{port}/api/fused-state",
    }


def load_camera_config_summary() -> Dict[str, Any]:
    """Đọc cấu hình camera không chứa thông tin nhạy cảm (chỉ lấy profile, IP, cổng RTSP)."""
    summary: Dict[str, Any] = {
        "profile": "Mặc định",
        "camera_ip": "",
        "rtsp_port": 554,
        "source_mode": "rtsp",
    }
    if not CAMERA_CONFIG_FILE.is_file():
        return summary
    try:
        raw = json.loads(CAMERA_CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            summary["profile"] = str(raw.get("active_ip_profile") or "Mặc định")   # 21/12: Hotspot / Nhà / Trường (bo tang)
            summary["camera_ip"] = str(raw.get("camera_ip") or "").strip()
            port_raw = str(raw.get("rtsp_port") or "554").strip()
            summary["rtsp_port"] = int(port_raw) if port_raw.isdigit() else 554
            summary["source_mode"] = str(raw.get("source_mode") or "rtsp")
    except Exception:
        pass
    return summary


def resolve_python_exe() -> str:
    """Ưu tiên Python 3.11 đã cài đầy đủ cv2/customtkinter/onnxruntime; luôn trả python.exe thật kể cả khi chạy từ .exe."""
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates: List[str] = []
    if not IS_FROZEN and sys.executable:
        exe_path = pathlib.Path(sys.executable)
        if exe_path.name.lower() == "pythonw.exe":
            py_console = exe_path.with_name("python.exe")
            if py_console.is_file():
                candidates.append(str(py_console))
        candidates.append(str(exe_path))
    if local_app:
        for ver in ("Python311", "Python312", "Python310", "Python313"):
            p = pathlib.Path(local_app) / "Programs" / "Python" / ver / "python.exe"
            if p.is_file():
                candidates.append(str(p))
    found_path = shutil.which("python")
    if found_path and "windowsapps" not in found_path.lower():
        candidates.append(found_path)
    for fallback in (r"C:\Python311\python.exe", r"C:\Python312\python.exe", found_path or ""):
        if fallback:
            candidates.append(fallback)
    for c in candidates:
        if c and pathlib.Path(c).is_file():
            return c
    return "python"


def find_packaged_exe() -> Optional[pathlib.Path]:
    """Tìm file SEPCS_Control_Center.exe đã đóng gói (ưu tiên ở thư mục gốc dự án)."""
    for cand in (PROJECT_ROOT / EXE_NAME, LAUNCHER_DIR / EXE_NAME):
        if cand.is_file():
            return cand
    if IS_FROZEN and sys.executable and pathlib.Path(sys.executable).is_file():
        return pathlib.Path(sys.executable).resolve()
    return None


def resolve_node_exe() -> Optional[str]:
    """Tìm node.exe (ưu tiên PATH và thư mục cài đặt chuẩn của Node.js)."""
    candidates: List[str] = []
    found = shutil.which("node")
    if found:
        candidates.append(found)
    for pf in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
        if pf:
            candidates.append(str(pathlib.Path(pf) / "nodejs" / "node.exe"))
    for c in candidates:
        if c and pathlib.Path(c).is_file():
            return c
    return None


def find_listening_pids(port: int, process_name_prefix: str = "") -> List[int]:
    """Tìm PID đang listen trên cổng TCP cục bộ (chính xác hơn khớp chuỗi command line)."""
    pids: List[int] = []
    if sys.platform != "win32" or not port:
        return pids
    try:
        ps_cmd = (
            f"Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue | "
            "Select-Object -ExpandProperty OwningProcess -Unique"
        )
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            text=True,
            errors="replace",
            timeout=5,
            creationflags=_no_window_flags(),
        ).strip()
        if not out:
            return pids
        for line in out.splitlines():
            s = line.strip()
            if not s.isdigit():
                continue
            pid = int(s)
            if process_name_prefix:
                name_out = subprocess.check_output(
                    ["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {pid} -ErrorAction SilentlyContinue).ProcessName"],
                    text=True,
                    errors="replace",
                    timeout=3,
                    creationflags=_no_window_flags(),
                ).strip().lower()
                if not name_out.startswith(process_name_prefix.lower()):
                    continue
            if pid not in pids:
                pids.append(pid)
    except Exception:
        pass
    return pids


def resolve_pythonw_exe() -> str:
    py = pathlib.Path(resolve_python_exe())
    pyw = py.with_name("pythonw.exe")
    return str(pyw) if pyw.is_file() else str(py)


def find_arduino_cli() -> Optional[str]:
    """Tìm arduino-cli.exe đi kèm Arduino IDE hoặc trong PATH."""
    local_app = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", "")
    candidates = [
        pathlib.Path(local_app) / "Programs" / "Arduino IDE" / "resources" / "app" / "lib" / "backend" / "resources" / "arduino-cli.exe"
        if local_app
        else None,
        pathlib.Path(prog_files) / "Arduino IDE" / "resources" / "app" / "lib" / "backend" / "resources" / "arduino-cli.exe"
        if prog_files
        else None,
    ]
    for p in candidates:
        if p and p.is_file():
            return str(p)
    found = shutil.which("arduino-cli")
    return found if found else None


def detect_esp_com_ports() -> List[Dict[str, Any]]:
    """Tự động phát hiện các cổng COM USB trên Windows (ưu tiên chip UART ESP32: CP210x/CH340/FTDI/JTAG)."""
    ports: List[Dict[str, Any]] = []
    if sys.platform != "win32":
        return ports
    try:
        ps_cmd = (
            "Get-CimInstance Win32_PnPEntity -Filter \"Name like '%(COM%'\" | "
            "Select-Object Name, Status | ConvertTo-Json -Compress"
        )
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            text=True,
            errors="replace",
            timeout=5,
            creationflags=_no_window_flags(),
        ).strip()
        if not out:
            return ports
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        esp_hints = ("cp210", "ch340", "ch910", "silicon labs", "usb-serial", "uart", "ftdi", "esp32", "jtag")
        seen = set()
        for item in data:
            name = str(item.get("Name") or "")
            m = re.search(r"\((COM\d+)\)", name, flags=re.IGNORECASE)
            if not m:
                continue
            port = m.group(1).upper()
            if port in seen:
                continue
            seen.add(port)
            low = name.lower()
            likely_esp = any(h in low for h in esp_hints)
            ports.append({"port": port, "name": name, "likely_esp": likely_esp})
        ports.sort(key=lambda x: (not x["likely_esp"], int(x["port"][3:])))
    except Exception:
        pass
    return ports


_SECRET_WIFI_MAP = {
    "WIFI_SSID": "SEPCS_SECRET_WIFI_SSID",
    "WIFI_PASS": "SEPCS_SECRET_WIFI_PASS",
    "WIFI_ALT_SSID": "SEPCS_SECRET_WIFI_ALT_SSID",
    "WIFI_ALT_PASS": "SEPCS_SECRET_WIFI_ALT_PASS",
    "WIFI_HOTSPOT_SSID": "SEPCS_SECRET_WIFI_HOTSPOT_SSID",
}


def read_board_wifi_config() -> Dict[str, str]:
    """Đọc 4 biến Wi-Fi chính/dự phòng từ firmware/esp32/esp_slave/Secrets.h (dự phòng file .ino chính)."""
    result = {k: "" for k in _SECRET_WIFI_MAP}
    if BOARD_SECRETS.is_file():
        try:
            text = BOARD_SECRETS.read_text(encoding="utf-8", errors="ignore")
            found_any = False
            for key, macro in _SECRET_WIFI_MAP.items():
                m = re.search(
                    rf'^\s*#define\s+{macro}\s+"((?:\\.|[^"\\])*)"',
                    text,
                    flags=re.MULTILINE,
                )
                if m:
                    result[key] = m.group(1).replace(r'\"', '"').replace(r"\\", "\\")
                    found_any = True
            if found_any:
                return result
        except Exception:
            pass
    if BOARD_INO.is_file():
        try:
            text = BOARD_INO.read_text(encoding="utf-8", errors="ignore")
            for key in result:
                m = re.search(
                    rf'^\s*const\s+char\*\s+{key}\s*=\s*"((?:\\.|[^"\\])*)"\s*;',
                    text,
                    flags=re.MULTILINE,
                )
                if m:
                    result[key] = m.group(1).replace(r'\"', '"').replace(r"\\", "\\")
        except Exception:
            pass
    return result


def _escape_c_string(value: str) -> str:
    clean = value.replace("\r", "").replace("\n", "")
    return clean.replace("\\", r"\\").replace('"', r'\"')


def _arduino_cli_cmd(cli: str, *args: str) -> List[str]:
    """Tự gắn --config-file của Arduino IDE nếu có để nhận đủ thư viện (PubSubClient, U8g2, ESP32Servo)."""
    cmd = [cli]
    if ARDUINO_CLI_CONFIG.is_file():
        cmd.extend(["--config-file", str(ARDUINO_CLI_CONFIG)])
    cmd.extend(args)
    return cmd


def _pick_default_com_port(ports: List[Dict[str, Any]], target: str) -> Optional[Dict[str, Any]]:
    """Chọn cổng COM mặc định thông minh khi cắm cùng lúc ESP8266 Master & ESP32 Slave."""
    if not ports:
        return None
    if len(ports) == 1:
        return ports[0]
    ch340_ports = [p for p in ports if any(k in str(p.get("name", "")).lower() for k in ("ch340", "ch910"))]
    cp210_ports = [p for p in ports if any(k in str(p.get("name", "")).lower() for k in ("cp210", "silicon labs"))]
    if target == "esp8266":
        if ch340_ports:
            return ch340_ports[0]
        return ports[0]
    # target == "esp32": nếu có 1 CH340 + 1 CP210x thì lấy CP210x; nếu cả 2 cùng CP210x thì lấy cổng còn lại (ports[-1])
    if ch340_ports and cp210_ports:
        return cp210_ports[0]
    return ports[-1]


def _update_wifi_in_secrets_header(header_path: pathlib.Path, updates: Dict[str, str]) -> Tuple[bool, str]:
    """Cập nhật #define SEPCS_SECRET_WIFI_* trong Secrets.h (giữ nguyên MQTT/Supabase keys, không chạm file .ino)."""
    header_path.parent.mkdir(parents=True, exist_ok=True)
    text = header_path.read_text(encoding="utf-8", errors="ignore") if header_path.is_file() else "#pragma once\n"
    updated_text = text
    appended: List[str] = []
    for key, escaped_val in updates.items():
        macro = _SECRET_WIFI_MAP[key]
        pattern = re.compile(
            rf'^(\s*#define\s+{macro}\s+")((?:\\.|[^"\\])*)(".*)$',
            flags=re.MULTILINE,
        )
        updated_text, count = pattern.subn(
            lambda m, v=escaped_val: f"{m.group(1)}{v}{m.group(3)}", updated_text, count=1
        )
        if count == 0:
            appended.append(f'#define {macro} "{escaped_val}"')
    if appended:
        if updated_text and not updated_text.endswith("\n"):
            updated_text += "\n"
        updated_text += "\n".join(appended) + "\n"
    header_path.write_text(updated_text, encoding="utf-8")
    return True, f"OK ({header_path.parent.name}/{header_path.name})"


def update_board_wifi_config(
    ssid: str,
    password: str,
    alt_ssid: str,
    alt_pass: str,
) -> Tuple[bool, str]:
    """Cập nhật đồng bộ 4 biến Wi-Fi trong Secrets.h cho CẢ ESP32 Slave VÀ ESP8266 Master."""
    if not FIRMWARE_DIR.is_dir():
        return False, f"Không tìm thấy thư mục {FIRMWARE_DIR}"
    if not ssid.strip():
        return False, "Tên Wi-Fi ưu tiên #1 (WIFI_SSID) không được để trống."
    try:
        updates = {
            "WIFI_SSID": _escape_c_string(ssid.strip()),
            "WIFI_PASS": _escape_c_string(password),
            "WIFI_ALT_SSID": _escape_c_string(alt_ssid.strip()),
            "WIFI_ALT_PASS": _escape_c_string(alt_pass),
        }
        _update_wifi_in_secrets_header(BOARD_SECRETS, updates)
        synced = ["esp32/esp_slave/Secrets.h"]
        if ESP8266_DIR.is_dir():
            _update_wifi_in_secrets_header(ESP8266_SECRETS, updates)
            synced.append("esp8266/esp_master/Secrets.h")
        return True, f"Đã đồng bộ Wi-Fi vào {' & '.join(synced)} (không sửa file .ino tracked)."
    except Exception as exc:
        return False, f"Lỗi ghi Secrets.h: {exc}"


# ---------------------------------------------------------------------------
# Form Wi-Fi 5 mang: moi thao tac ghi di qua scripts/wifi_config_tool.py (1 nguon duy nhat)
# ---------------------------------------------------------------------------
WIFI_TOOL_SCRIPT = PROJECT_ROOT / "scripts" / "wifi_config_tool.py"

# ---------------------------------------------------------------------------
# 22/12/2026: Broker MQTT noi bo (Mosquitto) thay EMQX Cloud
# ---------------------------------------------------------------------------
BROKER_DIR = PROJECT_ROOT / "broker"
BROKER_CONF = BROKER_DIR / "mosquitto.conf"
MQTT_SETUP_SCRIPT = PROJECT_ROOT / "scripts" / "mqtt_local_setup.py"
MOSQUITTO_EXE = pathlib.Path(os.environ.get("MOSQUITTO_DIR", r"C:\Program Files\mosquitto")) / "mosquitto.exe"
MQTT_LOCAL_PORT = 1883


def hub_uses_local_broker(env_file: pathlib.Path = CLOUD_HUB_DIR / ".env.local") -> bool:
    """Hub dang tro vao broker noi bo (EMQX_HOST = 127.0.0.1 / localhost)?"""
    try:
        text = env_file.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    m = re.search(r"^\s*EMQX_HOST\s*=\s*['\"]?([^'\"\s]+)", text, flags=re.MULTILINE)
    return bool(m) and m.group(1) in ("127.0.0.1", "localhost")


def tcp_port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def find_project_broker_pids() -> List[int]:
    """PID mosquitto.exe do SEPCS bat (dong lenh '-c mosquitto.conf'); KHONG dung toi dich vu Windows (-run)."""
    if sys.platform != "win32":
        return []
    ps_cmd = ("Get-CimInstance Win32_Process -Filter \"Name='mosquitto.exe'\" | "
              "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress")
    try:
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps_cmd], text=True,
                                      errors="replace", timeout=6, creationflags=_no_window_flags()).strip()
    except Exception:
        return []
    if not out:
        return []
    data = json.loads(out)
    if isinstance(data, dict):
        data = [data]
    return [int(d.get("ProcessId") or 0) for d in data
            if "mosquitto.conf" in str(d.get("CommandLine") or "") and int(d.get("ProcessId") or 0)]
WIFI_SLOT_LABELS = ["Ô 0 · Wi-Fi nhà", "Ô 1 · iotnhom5", "Ô 2 · Trường T3", "Ô 3 · Trường T4", "Ô 4 · Hotspot máy tính"]


def run_wifi_tool(python_exe: str, args: List[str], stdin_text: Optional[str] = None, timeout: float = 60.0) -> Tuple[int, str]:
    """Chay cong cu Wi-Fi qua tien trinh rieng (exe dong goi van dung duoc). Tra (ma thoat, stdout)."""
    try:
        r = subprocess.run(
            [python_exe, "-X", "utf8", str(WIFI_TOOL_SCRIPT), *args],
            input=stdin_text, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, cwd=str(PROJECT_ROOT), creationflags=_no_window_flags(),
        )
        return r.returncode, r.stdout or ""
    except Exception as exc:
        return 99, json.dumps({"ok": False, "errors": [f"Không chạy được công cụ Wi-Fi: {exc}"]})


def _last_json(text: str) -> Dict[str, Any]:
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except Exception:
                break
    return {}


def wifi_form_load(python_exe: str) -> List[Dict[str, Any]]:
    _, out = run_wifi_tool(python_exe, ["form-load"])
    profs = _last_json(out).get("profiles", [])
    return profs if len(profs) == len(WIFI_SLOT_LABELS) else [
        {"slot": i, "ssid": "", "password": ""} for i in range(len(WIFI_SLOT_LABELS))]


def wifi_form_save(python_exe: str, profiles: List[Dict[str, Any]]) -> Dict[str, Any]:
    _, out = run_wifi_tool(python_exe, ["form-save"], stdin_text=json.dumps({"profiles": profiles}, ensure_ascii=False))
    res = _last_json(out)
    return res if "ok" in res else {"ok": False, "errors": ["Công cụ Wi-Fi không trả kết quả."], "changed": {}}


def wifi_hotspot_info(python_exe: str) -> Dict[str, Any]:
    _, out = run_wifi_tool(python_exe, ["hotspot-info"])
    return _last_json(out) or {"available": False}


def board_wifi_label(wifi_cfg: Dict[str, str], hotspot: Optional[Dict[str, Any]], esp_ip: str = "") -> str:
    """Mo ta mang Wi-Fi board THUC TE dang/se dung (khong phai o 0 trong Secrets.h).
    Firmware uu tien hotspot may tinh (o 4) khi thay song, con lai chon mang da biet manh nhat."""
    hs_fw = (wifi_cfg or {}).get("WIFI_HOTSPOT_SSID", "")
    hs = hotspot or {}
    hs_on = str(hs.get("state", "")) == "On" and bool(hs.get("ssid"))
    if esp_ip.startswith("192.168.137."):
        return f"Wi-Fi hotspot '{hs_fw or hs.get('ssid') or 'máy tính'}'"
    if esp_ip:
        return f"Wi-Fi LAN {esp_ip.rsplit('.', 1)[0]}.x"
    if hs_on and hs_fw and hs.get("ssid") == hs_fw:
        return f"Wi-Fi hotspot '{hs_fw}' (ưu tiên)"
    if hs_on and hs_fw:
        return f"Hotspot '{hs.get('ssid')}' ≠ firmware '{hs_fw}' (cần đồng bộ)"
    return "Wi-Fi: tự chọn mạng mạnh nhất (5 mạng đã nạp)"


def wifi_check(python_exe: str) -> Tuple[bool, List[str]]:
    code, out = run_wifi_tool(python_exe, ["check"], timeout=90.0)
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    return code == 0, lines


# ---------------------------------------------------------------------------
# Trang thai thanh phan hien tren Launcher (ham thuan, co test rieng)
# ---------------------------------------------------------------------------
STATE_RUNNING = "ĐANG CHẠY"        # tien trinh song + lien ket phu thuoc da thong
STATE_CONNECTING = "ĐANG KẾT NỐI"  # tien trinh song, dang cho lien ket (MQTT / EMQX / ESP / du lieu camera)
STATE_INIT = "KHỞI TẠO"            # vua bat, chua tra loi health trong thoi gian cho khoi dong
STATE_LOST = "MẤT KẾT NỐI"         # tung chay roi nhung nay khong tra loi / mat lien ket qua lau
STATE_OFF = "ĐÃ TẮT"               # chua bat

STATE_COLORS = {
    STATE_RUNNING: ("#064E3B", "#6EE7B7"),
    STATE_CONNECTING: ("#1E3A8A", "#93C5FD"),
    STATE_INIT: ("#713F12", "#FDE047"),
    STATE_LOST: ("#7F1D1D", "#FCA5A5"),
    STATE_OFF: ("#1E293B", "#94A3B8"),
}

STARTUP_GRACE_S = 25.0   # thoi gian cho phep 1 thanh phan khoi dong truoc khi coi la mat ket noi
LINK_GRACE_S = 20.0      # thoi gian cho lien ket phu thuoc truoc khi bao mat ket noi


def component_state(
    process_alive: bool,
    healthy: bool,
    linked: bool,
    was_running: bool,
    alive_since_s: Optional[float],
    unlinked_for_s: Optional[float] = None,
) -> str:
    """Xac dinh trang thai 1 thanh phan.

    process_alive: tien trinh dang song (hoac thiet bi dang duoc theo doi)
    healthy: tra loi health / co du lieu moi
    linked: lien ket phu thuoc da thong (MQTT, EMQX, du lieu camera...)
    was_running: da tung o trang thai DANG CHAY trong phien nay
    alive_since_s: so giay tu luc thay tien trinh song ma chua healthy (None = khong ro)
    unlinked_for_s: so giay healthy nhung chua co lien ket
    """
    if healthy and linked:
        return STATE_RUNNING
    if healthy:
        if was_running and unlinked_for_s is not None and unlinked_for_s >= LINK_GRACE_S:
            return STATE_LOST
        return STATE_CONNECTING
    if process_alive:
        if was_running:
            return STATE_LOST
        if alive_since_s is not None and alive_since_s >= STARTUP_GRACE_S:
            return STATE_LOST
        return STATE_INIT
    return STATE_LOST if was_running else STATE_OFF


def overall_state(states: List[str], starting: bool = False, flashing: bool = False) -> Tuple[str, str]:
    """Nhan tong hop: tra ve (nhan, khoa mau trong STATE_COLORS)."""
    if flashing:
        return "ĐANG NẠP ESP32...", STATE_INIT
    if starting:
        return "ĐANG KHỞI ĐỘNG...", STATE_INIT
    if all(s == STATE_RUNNING for s in states):
        return "HỆ THỐNG OK", STATE_RUNNING
    if any(s == STATE_LOST for s in states):
        return "CÓ THÀNH PHẦN MẤT KẾT NỐI", STATE_LOST
    if all(s == STATE_OFF for s in states):
        return "ĐÃ TẮT", STATE_OFF
    if any(s in (STATE_INIT, STATE_CONNECTING) for s in states):
        return "ĐANG KẾT NỐI...", STATE_CONNECTING
    return "CHẠY 1 PHẦN", STATE_CONNECTING


def check_tcp_reachable(host: str, port: int, timeout: float = 0.9) -> Tuple[bool, Optional[float]]:
    if not host or not port:
        return False, None
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True, round((time.perf_counter() - t0) * 1000.0, 1)
    except Exception:
        return False, None


def query_json_url(url: str, timeout: float = 1.1) -> Optional[Dict[str, Any]]:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                return data if isinstance(data, dict) else None
    except Exception:
        return None
    return None


def verify_local_web_ready(local_url: str, timeout: float = 1.1) -> bool:
    try:
        req = urllib.request.Request(local_url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def find_running_python_pids(match_substr: str, include_launcher: bool = False) -> List[int]:
    """Tìm PID các tiến trình python đang chạy script khớp tên (Windows PowerShell CIM)."""
    pids: List[int] = []
    if sys.platform != "win32":
        return pids
    my_pid = os.getpid()
    try:
        ps_cmd = (
            "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
            "Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress"
        )
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            text=True,
            errors="replace",
            timeout=5,
            creationflags=_no_window_flags(),
        ).strip()
        if not out:
            return pids
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        needle = match_substr.lower()
        for item in data:
            pid = item.get("ProcessId")
            cmdline = str(item.get("CommandLine") or "").lower()
            if not pid or int(pid) == my_pid:
                continue
            if needle not in cmdline or "jedi" in cmdline:
                continue
            if not include_launcher and "sepcs_launcher" in cmdline:
                continue
            pids.append(int(pid))
    except Exception:
        pass
    return pids


def terminate_pid_tree(pid: int) -> None:
    if not pid:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                check=False,
                timeout=6,
                creationflags=_no_window_flags(),
            )
        else:
            os.kill(pid, 15)
    except Exception:
        pass


def create_desktop_shortcut() -> Tuple[bool, str]:
    """Tạo lối tắt SEPCS Control Center.lnk trên Desktop Windows (ưu tiên trỏ thẳng tới SEPCS_Control_Center.exe)."""
    if sys.platform != "win32":
        return False, "Tính năng tạo lối tắt Desktop hiện chỉ hỗ trợ Windows."
    packaged_exe = find_packaged_exe()
    if packaged_exe is not None:
        target_path = str(packaged_exe.resolve())
        args_str = "--auto-start"
        work_dir = str(packaged_exe.resolve().parent)
        icon_path = f"{target_path},0"
    else:
        target_path = resolve_pythonw_exe()
        script_path = str((LAUNCHER_DIR / "sepcs_launcher.py").resolve())
        args_str = f'"{script_path}" --auto-start'
        work_dir = str(LAUNCHER_DIR)
        icon_path = f"{ICON_FILE.resolve()},0" if ICON_FILE.is_file() else ""

    def _ps_quote(s: str) -> str:
        return "'" + s.replace("'", "''") + "'"

    icon_stmt = f"$sc.IconLocation = {_ps_quote(icon_path)}; " if icon_path else ""
    ps_script = (
        "$desktop = [Environment]::GetFolderPath('Desktop'); "
        "$lnkPath = Join-Path $desktop 'SEPCS Control Center.lnk'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($lnkPath); "
        f"$sc.TargetPath = {_ps_quote(target_path)}; "
        f"$sc.Arguments = {_ps_quote(args_str)}; "
        f"$sc.WorkingDirectory = {_ps_quote(work_dir)}; "
        "$sc.Description = 'SEPCS Local Control Center - Launcher'; "
        + icon_stmt
        + "$sc.Save(); Write-Output $lnkPath"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_script],
            text=True,
            errors="replace",
            timeout=10,
            creationflags=_no_window_flags(),
        ).strip()
        return True, out or "SEPCS Control Center.lnk"
    except Exception as exc:
        return False, str(exc)


def run_preflight_check() -> Dict[str, Any]:
    """Tự kiểm tra toàn diện hệ thống SEPCS Local (Python, thư viện, Hub, Web, Camera, ESP32, Arduino CLI)."""
    cfg = load_hub_settings()
    cam_cfg = load_camera_config_summary()
    wifi_cfg = read_board_wifi_config()

    libs_required = ("customtkinter", "PIL", "cv2", "onnxruntime", "numpy")
    py_exe = resolve_python_exe()
    if IS_FROZEN:
        libs_status = {name: False for name in libs_required}
        try:
            probe = (
                "import importlib.util, json; "
                "libs=('customtkinter','PIL','cv2','onnxruntime','numpy'); "
                "print(json.dumps({k: importlib.util.find_spec(k) is not None for k in libs}))"
            )
            out = subprocess.check_output(
                [py_exe, "-c", probe],
                text=True,
                errors="replace",
                timeout=5,
                creationflags=_no_window_flags(),
            ).strip()
            parsed = json.loads(out)
            if isinstance(parsed, dict):
                libs_status = {k: bool(parsed.get(k)) for k in libs_required}
        except Exception:
            pass
    else:
        libs_status = {name: (importlib.util.find_spec(name) is not None) for name in libs_required}

    health = query_json_url(cfg["health_url"], timeout=0.9)
    node_health = query_json_url(cfg["node_health_url"], timeout=0.9)
    node_exe = resolve_node_exe()
    web_ok = bool(node_health and node_health.get("ok")) or verify_local_web_ready(cfg["local_web_url"], timeout=0.9)
    cam_pids = find_running_python_pids("app.py")
    hub_pids = find_running_python_pids("sepcs_cloud_hub.py")
    node_pids = find_listening_pids(cfg["node_port"], "node")
    com_ports = detect_esp_com_ports()
    arduino_cli = find_arduino_cli()

    cam_ip = cam_cfg["camera_ip"]
    cam_rtsp_ok, cam_rtsp_ms = check_tcp_reachable(cam_ip, cam_cfg["rtsp_port"], timeout=0.9) if cam_ip else (False, None)

    emqx_host = ""
    emqx_port = 8883
    if health and health.get("emqxHost") and ":" in str(health.get("emqxHost")):
        h_part, p_part = str(health["emqxHost"]).rsplit(":", 1)
        emqx_host = h_part
        if p_part.isdigit():
            emqx_port = int(p_part)
    else:
        emqx_host = "m116b616.ala.asia-southeast1.emqxsl.com"
    emqx_tcp_ok, emqx_tcp_ms = check_tcp_reachable(emqx_host, emqx_port, timeout=1.2)

    edge = (health or {}).get("edgeHandshake") or {}
    return {
        "version": LAUNCHER_VERSION,
        "mode": "LOCAL",
        "packagedExe": str(find_packaged_exe()) if find_packaged_exe() else None,
        "runningFrozen": IS_FROZEN,
        "projectRoot": str(PROJECT_ROOT),
        "pythonExe": py_exe,
        "nodeExe": node_exe,
        "libraries": {
            **libs_status,
            "webview": (importlib.util.find_spec("webview") is not None) if not IS_FROZEN else True,
        },
        "files": {
            "nodeServer": NODE_SERVER_SCRIPT.is_file(),
            "nodeDist": NODE_DIST_INDEX.is_file(),
            "webPanel": WEB_PANEL_SCRIPT.is_file(),
            "cloudHub": CLOUD_HUB_SCRIPT.is_file(),
            "cameraApp": CAMERA_SCRIPT.is_file(),
            "webAppIndex": WEB_APP_INDEX.is_file(),
            "boardIno": BOARD_INO.is_file(),
            "esp8266Ino": ESP8266_INO.is_file(),
            "icon": ICON_FILE.is_file(),
        },
        "web": {
            "online": bool(node_health and node_health.get("ok")),
            "port": cfg["node_port"],
            "pids": node_pids,
            "mqttConnected": bool((node_health or {}).get("mqttConnected")),
            "databaseConfigured": bool((node_health or {}).get("databaseConfigured")),
            "distBuilt": NODE_DIST_INDEX.is_file(),
        },
        "network": {
            "httpPort": cfg["http_port"],
            "lanIp": cfg["lan_ip"],
            "localWebUrl": cfg["local_web_url"],
            "lanWebUrl": cfg["lan_web_url"],
            "emqxTcpReachable": emqx_tcp_ok,
            "emqxTcpMs": emqx_tcp_ms,
        },
        "hub": {
            "online": bool(health and health.get("ok")),
            "localWebReady": web_ok,
            "pids": hub_pids,
            "emqxConnected": bool((health or {}).get("emqxConnected")),
            "supabaseConfigured": bool((health or {}).get("supabaseConfigured")),
            "dbSavedBatches": int((health or {}).get("dbSavedBatches") or 0),
            "priorityLevel": (health or {}).get("priorityLevel"),
        },
        "camera": {
            "profile": cam_cfg["profile"],
            "ip": cam_ip,
            "rtspPort": cam_cfg["rtsp_port"],
            "rtspReachable": cam_rtsp_ok,
            "rtspLatencyMs": cam_rtsp_ms,
            "pids": cam_pids,
            "cameraFresh": bool((health or {}).get("cameraFresh")),
        },
        "esp32": {
            "espFresh": bool((health or {}).get("espFresh")) and str((health or {}).get("espLwt") or "").lower() != "offline",
            "espLwt": (health or {}).get("espLwt"),
            "espLanIp": edge.get("espLanIp"),
            "edgePaired": bool(edge.get("edgePaired")),
            "lastRttMs": edge.get("lastRttMs"),
            "wifiPrimarySsid": wifi_cfg["WIFI_SSID"],
            "wifiAltSsid": wifi_cfg["WIFI_ALT_SSID"],
            "wifiHotspotSsid": wifi_cfg.get("WIFI_HOTSPOT_SSID", ""),
            "usbComPorts": com_ports,
            "arduinoCli": arduino_cli,
        },
        "esp8266Master": (health or {}).get("esp8266Master") or {
            "online": False,
            "paired": False,
            "masterIp": "",
            "channel": 0,
            "display": "NONE",
            "pins": "",
        },
    }


# 3. SINGLE-INSTANCE IPC & FILE LOGGER
def try_signal_existing_instance(command: str = "SHOW", timeout: float = 0.45) -> bool:
    """Nếu đã có cửa sổ SEPCS Control Center đang mở, gửi lệnh (SHOW / QUIT) thay vì mở cửa sổ trùng."""
    try:
        with socket.create_connection((SINGLE_INSTANCE_HOST, SINGLE_INSTANCE_PORT), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall((command.strip() + "\n").encode("utf-8"))
            resp = sock.recv(64).decode("utf-8", errors="ignore").strip()
            return resp.startswith("OK")
    except Exception:
        return False


class SingleInstanceServer:
    """Lắng nghe IPC nội bộ 127.0.0.1:18899 để đưa cửa sổ lên trước hoặc đóng êm khi nhận lệnh."""

    def __init__(self, on_command: Callable[[str], None]) -> None:
        self._on_command = on_command
        self._sock: Optional[socket.socket] = None
        self._stop = threading.Event()

    def start(self) -> bool:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((SINGLE_INSTANCE_HOST, SINGLE_INSTANCE_PORT))
            sock.listen(5)
            sock.settimeout(0.5)
            self._sock = sock
            threading.Thread(target=self._serve, daemon=True).start()
            return True
        except Exception:
            return False

    def _serve(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                with conn:
                    conn.settimeout(0.5)
                    cmd = conn.recv(128).decode("utf-8", errors="ignore").strip()
                    conn.sendall(b"OK\n")
                    if cmd:
                        self._on_command(cmd)
            except Exception:
                pass

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None


class RotatingLogWriter:
    """Ghi nhật ký UTF-8 ra launcher/logs/sepcs_latest.log (tự xoay vòng khi > 1.5 MB)."""

    MAX_BYTES = 1_500_000

    def __init__(self) -> None:
        self._lock = threading.Lock()
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            if LOG_FILE.is_file() and LOG_FILE.stat().st_size > self.MAX_BYTES:
                if LOG_PREV_FILE.is_file():
                    LOG_PREV_FILE.unlink()
                LOG_FILE.replace(LOG_PREV_FILE)
        except Exception:
            pass

    def write_line(self, line: str) -> None:
        with self._lock:
            try:
                with LOG_FILE.open("a", encoding="utf-8", errors="replace") as f:
                    f.write(line + "\n")
            except Exception:
                pass


# 3B. WIN32 WINDOW DOCKER (1 CỬA SỔ DUY NHẤT)
class Win32WindowDocker:
    """Ghép/tách cửa sổ con Windows (WebView2, Camera AI) theo kiểu frameless owned overlay.

    Không dùng SetParent/WS_CHILD hay AttachThreadInput xuyên tiến trình vì tk86t.dll
    (Camera AI) sẽ crash 0xC0000005 khi TkTopLevel bị ép làm WS_CHILD của cửa sổ tiến trình khác,
    và WebView2 WinForms dễ treo/lệch tọa độ. Thay vào đó đặt GWLP_HWNDPARENT (owner) +
    WS_POPUP + WS_EX_TOOLWINDOW và đồng bộ tọa độ màn hình bất đồng bộ (SWP_ASYNCWINDOWPOS).
    """

    GWL_STYLE = -16
    GWL_EXSTYLE = -20
    GWLP_HWNDPARENT = -8
    GA_ROOT = 2
    WS_CHILD = 0x40000000
    WS_VISIBLE = 0x10000000
    WS_CLIPSIBLINGS = 0x04000000
    WS_CLIPCHILDREN = 0x02000000
    WS_POPUP = 0x80000000
    WS_CAPTION = 0x00C00000
    WS_BORDER = 0x00800000
    WS_DLGFRAME = 0x00400000
    WS_SYSMENU = 0x00080000
    WS_THICKFRAME = 0x00040000
    WS_MINIMIZEBOX = 0x00020000
    WS_MAXIMIZEBOX = 0x00010000
    WS_OVERLAPPEDWINDOW = 0x00CF0000
    WS_EX_DLGMODALFRAME = 0x00000001
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_WINDOWEDGE = 0x00000100
    WS_EX_APPWINDOW = 0x00040000
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    SWP_FRAMECHANGED = 0x0020
    SWP_SHOWWINDOW = 0x0040
    SWP_HIDEWINDOW = 0x0080
    SWP_NOOWNERZORDER = 0x0200
    SWP_ASYNCWINDOWPOS = 0x4000
    SW_HIDE = 0
    SW_SHOWNOACTIVATE = 4

    def __init__(self) -> None:
        self.available = sys.platform == "win32"
        self._saved_styles: Dict[int, Tuple[int, int, int]] = {}
        self._docked_owner: Dict[int, int] = {}
        self._last_rect: Dict[int, Tuple[int, int, int, int]] = {}
        self._u32: Any = None
        if self.available:
            import ctypes
            from ctypes import wintypes

            self._ctypes = ctypes
            self._wintypes = wintypes
            u32 = ctypes.windll.user32
            ptr_t = ctypes.c_ssize_t
            get_long = getattr(u32, "GetWindowLongPtrW", u32.GetWindowLongW)
            set_long = getattr(u32, "SetWindowLongPtrW", u32.SetWindowLongW)
            get_long.argtypes = [wintypes.HWND, ctypes.c_int]
            get_long.restype = ptr_t
            set_long.argtypes = [wintypes.HWND, ctypes.c_int, ptr_t]
            set_long.restype = ptr_t
            u32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            u32.GetAncestor.restype = wintypes.HWND
            u32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            u32.GetClientRect.restype = wintypes.BOOL
            u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            u32.GetWindowRect.restype = wintypes.BOOL
            u32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
            u32.ClientToScreen.restype = wintypes.BOOL
            u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
            u32.SetWindowPos.restype = wintypes.BOOL
            u32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
            u32.ShowWindowAsync.restype = wintypes.BOOL
            u32.IsWindow.argtypes = [wintypes.HWND]
            u32.IsWindow.restype = wintypes.BOOL
            u32.IsWindowVisible.argtypes = [wintypes.HWND]
            u32.IsWindowVisible.restype = wintypes.BOOL
            u32.IsIconic.argtypes = [wintypes.HWND]
            u32.IsIconic.restype = wintypes.BOOL
            u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            u32.GetWindowThreadProcessId.restype = wintypes.DWORD
            u32.SetForegroundWindow.argtypes = [wintypes.HWND]
            u32.SetForegroundWindow.restype = wintypes.BOOL
            u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            u32.GetWindowTextLengthW.restype = ctypes.c_int
            u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            u32.GetWindowTextW.restype = ctypes.c_int
            self._u32 = u32
            self._get_long = get_long
            self._set_long = set_long

    def is_valid(self, hwnd: Optional[int]) -> bool:
        return bool(self.available and hwnd and self._u32.IsWindow(int(hwnd)))

    def is_docked(self, hwnd: Optional[int]) -> bool:
        return bool(hwnd and int(hwnd) in self._docked_owner and self.is_valid(hwnd))

    def _root_of(self, host_hwnd: int) -> int:
        root = int(self._u32.GetAncestor(int(host_hwnd), self.GA_ROOT) or 0)
        return root or int(host_hwnd)

    def _host_screen_rect(self, host_hwnd: int) -> Optional[Tuple[int, int, int, int]]:
        ph = int(host_hwnd)
        owner = self._root_of(ph)
        if not self._u32.IsWindowVisible(owner) or self._u32.IsIconic(owner):
            return None
        if not self._u32.IsWindowVisible(ph):
            return None
        cr = self._wintypes.RECT()
        if not self._u32.GetClientRect(ph, self._ctypes.byref(cr)):
            return None
        w, h = int(cr.right - cr.left), int(cr.bottom - cr.top)
        if w < 120 or h < 80:
            return None
        pt = self._wintypes.POINT(0, 0)
        if not self._u32.ClientToScreen(ph, self._ctypes.byref(pt)):
            return None
        return (int(pt.x), int(pt.y), w, h)

    def dock(self, hwnd: int, host_hwnd: int, visible: bool = True) -> bool:
        if not self.is_valid(hwnd) or not self.is_valid(host_hwnd):
            return False
        ch, ph = int(hwnd), int(host_hwnd)
        owner = self._root_of(ph)
        style = int(self._get_long(ch, self.GWL_STYLE))
        ex_style = int(self._get_long(ch, self.GWL_EXSTYLE))
        orig_owner = int(self._get_long(ch, self.GWLP_HWNDPARENT))
        if ch not in self._saved_styles:
            self._saved_styles[ch] = (style, ex_style, orig_owner)
        strip_mask = (
            self.WS_CHILD | self.WS_CAPTION | self.WS_BORDER | self.WS_DLGFRAME
            | self.WS_SYSMENU | self.WS_THICKFRAME | self.WS_MINIMIZEBOX | self.WS_MAXIMIZEBOX
        )
        new_style = (style & ~strip_mask) | self.WS_POPUP | self.WS_CLIPSIBLINGS | self.WS_CLIPCHILDREN
        new_ex = (ex_style & ~(self.WS_EX_APPWINDOW | self.WS_EX_WINDOWEDGE | self.WS_EX_DLGMODALFRAME)) | self.WS_EX_TOOLWINDOW
        # Hide asynchronously while changing frame style so the taskbar drops it immediately.
        self._u32.ShowWindowAsync(ch, self.SW_HIDE)
        self._set_long(ch, self.GWL_STYLE, new_style)
        self._set_long(ch, self.GWL_EXSTYLE, new_ex)
        self._set_long(ch, self.GWLP_HWNDPARENT, owner)
        self._docked_owner[ch] = owner
        self._last_rect.pop(ch, None)
        rect = self._host_screen_rect(ph) if visible else None
        if visible and rect is not None:
            sx, sy, w, h = rect
            self._last_rect[ch] = rect
            self._u32.SetWindowPos(
                ch, 0, sx, sy, w, h,
                self.SWP_NOACTIVATE | self.SWP_NOOWNERZORDER
                | self.SWP_FRAMECHANGED | self.SWP_SHOWWINDOW | self.SWP_ASYNCWINDOWPOS,
            )
        else:
            self._u32.SetWindowPos(
                ch, 0, 0, 0, 0, 0,
                self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_NOZORDER | self.SWP_NOACTIVATE
                | self.SWP_NOOWNERZORDER | self.SWP_FRAMECHANGED | self.SWP_HIDEWINDOW | self.SWP_ASYNCWINDOWPOS,
            )
        return True

    def resize(self, hwnd: Optional[int], host_hwnd: Optional[int], force: bool = False) -> None:
        if not self.is_valid(hwnd) or not self.is_valid(host_hwnd):
            return
        ch, ph = int(hwnd), int(host_hwnd)  # type: ignore[arg-type]
        if ch not in self._docked_owner:
            return
        rect = self._host_screen_rect(ph)
        if rect is None:
            if self._u32.IsWindowVisible(ch):
                self._u32.ShowWindowAsync(ch, self.SW_HIDE)
            return
        if not force and self._last_rect.get(ch) == rect and self._u32.IsWindowVisible(ch):
            cr = self._wintypes.RECT()
            if self._u32.GetWindowRect(ch, self._ctypes.byref(cr)):
                if (cr.left, cr.top, cr.right - cr.left, cr.bottom - cr.top) == rect:
                    return
        sx, sy, w, h = rect
        self._last_rect[ch] = rect
        flags = self.SWP_NOZORDER | self.SWP_NOACTIVATE | self.SWP_NOOWNERZORDER | self.SWP_ASYNCWINDOWPOS
        if not self._u32.IsWindowVisible(ch):
            flags |= self.SWP_SHOWWINDOW
        self._u32.SetWindowPos(ch, 0, sx, sy, w, h, flags)

    def set_visible(self, hwnd: Optional[int], visible: bool, host_hwnd: Optional[int] = None) -> None:
        if not self.is_valid(hwnd):
            return
        ch = int(hwnd)  # type: ignore[arg-type]
        if visible and host_hwnd and self.is_valid(host_hwnd):
            rect = self._host_screen_rect(int(host_hwnd))
            if rect is None:
                self._u32.ShowWindowAsync(ch, self.SW_HIDE)
                return
            sx, sy, w, h = rect
            self._last_rect[ch] = rect
            self._u32.SetWindowPos(
                ch, 0, sx, sy, w, h,
                self.SWP_NOZORDER | self.SWP_NOACTIVATE | self.SWP_NOOWNERZORDER
                | self.SWP_SHOWWINDOW | self.SWP_ASYNCWINDOWPOS,
            )
        else:
            if self._u32.IsWindowVisible(ch):
                self._u32.ShowWindowAsync(ch, self.SW_HIDE)

    def focus_child(self, hwnd: Optional[int]) -> None:
        if not self.is_valid(hwnd):
            return
        try:
            self._u32.SetForegroundWindow(int(hwnd))  # type: ignore[arg-type]
        except Exception:
            pass

    def undock(self, hwnd: Optional[int], rect: Tuple[int, int, int, int] = (70, 45, 1280, 800)) -> bool:
        if not self.is_valid(hwnd):
            return False
        ch = int(hwnd)  # type: ignore[arg-type]
        orig_style, orig_ex, orig_owner = self._saved_styles.pop(ch, (self.WS_OVERLAPPEDWINDOW, self.WS_EX_APPWINDOW, 0))
        self._docked_owner.pop(ch, None)
        self._last_rect.pop(ch, None)
        orig_style = (orig_style & ~(self.WS_CHILD | self.WS_POPUP)) | self.WS_OVERLAPPEDWINDOW | self.WS_VISIBLE
        orig_ex = (orig_ex & ~self.WS_EX_TOOLWINDOW) | self.WS_EX_APPWINDOW
        self._set_long(ch, self.GWLP_HWNDPARENT, orig_owner)
        self._set_long(ch, self.GWL_STYLE, orig_style)
        self._set_long(ch, self.GWL_EXSTYLE, orig_ex)
        x, y, w, h = rect
        self._u32.SetWindowPos(
            ch, 0, x, y, w, h,
            self.SWP_NOZORDER | self.SWP_FRAMECHANGED | self.SWP_SHOWWINDOW | self.SWP_ASYNCWINDOWPOS,
        )
        return True

    def find_hwnd_by_pid(self, pid: int, title_contains: str = "") -> Optional[int]:
        if not self.available or not pid:
            return None
        ctypes = self._ctypes
        wintypes = self._wintypes
        found: List[int] = []
        needle = title_contains.lower()
        cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(h: int, _lp: int) -> bool:
            wpid = wintypes.DWORD(0)
            self._u32.GetWindowThreadProcessId(h, ctypes.byref(wpid))
            if int(wpid.value) != int(pid):
                return True
            ln = int(self._u32.GetWindowTextLengthW(h))
            if ln <= 0:
                return True
            buf = ctypes.create_unicode_buffer(ln + 1)
            self._u32.GetWindowTextW(h, buf, ln + 1)
            if needle and needle not in buf.value.lower():
                return True
            found.append(int(h))
            return False

        self._u32.EnumWindows(cb_type(_cb), 0)
        return found[0] if found else None


# 4. TRÌNH ĐIỀU PHỐI LIÊN KẾT TOÀN BỘ LOCAL
class SepcsProcessManager:
    """Khởi động, giám sát, tự khôi phục và nạp ESP32 cho toàn bộ hệ thống SEPCS Local."""

    def __init__(self, log_cb: Callable[[str], None]) -> None:
        self.cfg = load_hub_settings()
        self.cam_cfg = load_camera_config_summary()
        self.python_exe = resolve_python_exe()
        self.node_exe = resolve_node_exe()
        self.log = log_cb
        self.lock = threading.Lock()

        self.web_proc: Optional[subprocess.Popen] = None
        self.hub_proc: Optional[subprocess.Popen] = None
        self.broker_proc: Optional[subprocess.Popen] = None
        self.cam_proc: Optional[subprocess.Popen] = None
        self.web_external: bool = False
        self.hub_external: bool = False
        self.starting_all: bool = False
        self.user_stopped: set = set()   # thanh phan nguoi dung chu dong tat -> hien DA TAT, khong bao MAT KET NOI
        self.stopping_all: bool = False
        self.flashing_esp: bool = False

        # Trạng thái Watchdog: chỉ tự khôi phục khi người dùng đã bật phiên chạy
        self.watchdog_armed_web: bool = False
        self.watchdog_armed_hub: bool = False
        self.watchdog_armed_cam: bool = False
        self._watchdog_restarts: Dict[str, int] = {"web": 0, "hub": 0, "cam": 0}
        self._watchdog_last_ts: Dict[str, float] = {"web": 0.0, "hub": 0.0, "cam": 0.0}

    def refresh_network_config(self, announce_change: bool = True) -> bool:
        """Cập nhật IP LAN mới nhất (khi người dùng chuyển mạng Nhà / Trường / Hotspot )."""
        old_ip = self.cfg.get("lan_ip")
        new_cfg = load_hub_settings()
        self.cfg = new_cfg
        self.cam_cfg = load_camera_config_summary()
        changed = old_ip != new_cfg.get("lan_ip")
        if changed and announce_change:
            self.log(
                f"[SYS] Phát hiện đổi mạng Wi-Fi: {old_ip} -> {new_cfg['lan_ip']}  |  Link ĐT mới: {new_cfg['lan_web_url']}"
            )
        return changed

    def _pipe_reader(
        self,
        proc: subprocess.Popen,
        tag: str,
        on_cam_hwnd: Optional[Callable[[int], None]] = None,
    ) -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            for raw in iter(stream.readline, ""):
                if not raw:
                    break
                text = raw.rstrip("\r\n")
                if not text:
                    continue
                if on_cam_hwnd is not None and text.startswith("SEPCS_CAM_HWND:"):
                    val = text.split(":", 1)[1].strip()
                    if val.isdigit():
                        try:
                            on_cam_hwnd(int(val))
                        except Exception:
                            pass
                    continue
                if text.startswith(f"[{tag}]"):
                    self.log(text)
                else:
                    self.log(f"[{tag}] {text}")
        except Exception:
            pass

    def is_web_process_alive(self) -> bool:
        with self.lock:
            return self.web_proc is not None and self.web_proc.poll() is None

    def start_web(self, force_restart: bool = False) -> bool:
        self.user_stopped.discard("web")
        if not NODE_SERVER_SCRIPT.is_file():
            self.log(f"[LOI] [WEB] Không tìm thấy file {NODE_SERVER_SCRIPT}")
            return False

        self.refresh_network_config(announce_change=False)
        if force_restart:
            self.stop_web(disarm_watchdog=False)
            time.sleep(0.35)

        health = query_json_url(self.cfg["node_health_url"], timeout=0.9)
        if health and health.get("ok"):
            if not self.is_web_process_alive():
                self.web_external = True
                self.log(
                    f"[WEB] Node Web Server đang chạy sẵn tại {self.cfg['node_local_url']} (tái sử dụng)."
                )
            else:
                self.log("[WEB] Node Web Server đang chạy ổn định.")
            self.watchdog_armed_web = True
            self._watchdog_restarts["web"] = 0
            return True

        self.node_exe = resolve_node_exe()
        if not self.node_exe:
            self.log("[LOI] [WEB] Không tìm thấy node.exe (cần Node.js 22 trở lên).")
            return False
        if not NODE_DIST_INDEX.is_file():
            self.log("[CANH BAO] [WEB] Chưa thấy dist/index.html — hãy chạy 'yarn build' trong thư mục Project.")

        self.web_external = False
        self.log(f"[WEB] Đang khởi động Node Express MVC ({self.cfg['node_local_url']})...")
        env = os.environ.copy()
        node_dir = str(pathlib.Path(self.node_exe).parent)
        if node_dir.lower() not in env.get("PATH", "").lower():
            env["PATH"] = node_dir + os.pathsep + env.get("PATH", "")
        try:
            proc = subprocess.Popen(
                [self.node_exe, str(NODE_SERVER_SCRIPT)],
                cwd=str(PROJECT_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=_no_window_flags(),
            )
        except Exception as exc:
            self.log(f"[LOI] [WEB] Không thể chạy Node server: {exc}")
            return False

        with self.lock:
            self.web_proc = proc
        threading.Thread(target=self._pipe_reader, args=(proc, "WEB"), daemon=True).start()

        deadline = time.time() + 10.0
        while time.time() < deadline:
            if proc.poll() is not None:
                self.log(f"[LOI] [WEB] Node server thoát sớm (mã {proc.returncode}).")
                return False
            h = query_json_url(self.cfg["node_health_url"], timeout=0.6)
            if h and h.get("ok"):
                self.watchdog_armed_web = True
                self._watchdog_restarts["web"] = 0
                mqtt_txt = "MQTT OK" if h.get("mqttConnected") else "MQTT chờ"
                self.log(
                    f"[WEB] Sẵn sàng! {self.cfg['node_local_url']}  |  LAN: {self.cfg['node_lan_url']}  ({mqtt_txt})"
                )
                return True
            time.sleep(0.25)

        self.log("[CANH BAO] [WEB] Node server đã chạy nhưng quá thời gian chờ /api/health.")
        return proc.poll() is None

    def stop_web(self, disarm_watchdog: bool = True) -> None:
        self.user_stopped.add("web")
        if disarm_watchdog:
            self.watchdog_armed_web = False
        with self.lock:
            proc = self.web_proc
            self.web_proc = None
        if proc is not None and proc.poll() is None:
            self.log(f"[WEB] Đang dừng Node Web Server (PID {proc.pid})...")
            terminate_pid_tree(proc.pid)
        for pid in find_listening_pids(self.cfg["node_port"], "node"):
            self.log(f"[WEB] Đang dừng tiến trình Node ngoài trên :{self.cfg['node_port']} (PID {pid})...")
            terminate_pid_tree(pid)
        self.web_external = False
        self.log("[WEB] Đã dừng Node Web Server.")

    def is_hub_process_alive(self) -> bool:
        with self.lock:
            return self.hub_proc is not None and self.hub_proc.poll() is None

    def is_cam_process_alive(self) -> bool:
        with self.lock:
            return self.cam_proc is not None and self.cam_proc.poll() is None

    def start_hub(self, force_restart: bool = False) -> bool:
        self.user_stopped.discard("hub")
        if not CLOUD_HUB_SCRIPT.is_file():
            self.log(f"[LOI] Không tìm thấy file Local Hub: {CLOUD_HUB_SCRIPT}")
            return False

        self.refresh_network_config(announce_change=False)

        if force_restart:
            self.stop_hub(disarm_watchdog=False)
            time.sleep(0.35)

        health = query_json_url(self.cfg["health_url"], timeout=0.9)
        if health and health.get("ok"):
            if not self.is_hub_process_alive():
                self.hub_external = True
                self.log(
                    f"[HUB] Python Local Hub đang chạy sẵn tại {self.cfg['hub_local_url']} (tái sử dụng)."
                )
            else:
                self.log("[HUB] Local Web Server & Hub đang chạy ổn định.")
            self.watchdog_armed_hub = True
            self._watchdog_restarts["hub"] = 0
            return True

        self.hub_external = False
        self.log(
            f"[HUB] Đang khởi động Local Web Server + Hub (API Python tại {self.cfg['hub_local_url']})..."
        )
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["SEPCS_WEB_URL"] = self.cfg["node_local_url"]
        try:
            proc = subprocess.Popen(
                [self.python_exe, "-u", str(CLOUD_HUB_SCRIPT)],
                cwd=str(CLOUD_HUB_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=_no_window_flags(),
            )
        except Exception as exc:
            self.log(f"[LOI] Không thể chạy Local Hub: {exc}")
            return False

        with self.lock:
            self.hub_proc = proc
        threading.Thread(target=self._pipe_reader, args=(proc, "HUB"), daemon=True).start()

        deadline = time.time() + 9.0
        while time.time() < deadline:
            if proc.poll() is not None:
                self.log(f"[LOI] Local Hub thoát sớm (mã {proc.returncode}). Xem nhật ký ở trên.")
                return False
            if query_json_url(self.cfg["health_url"], timeout=0.6):
                self.watchdog_armed_hub = True
                self._watchdog_restarts["hub"] = 0
                self.log(
                    f"[HUB] Sẵn sàng! API Python: {self.cfg['hub_local_url']}  |  Web Node: {self.cfg['node_local_url']}"
                )
                return True
            time.sleep(0.25)

        self.log("[CANH BAO] Local Hub đã chạy nhưng quá thời gian chờ phản hồi /api/hub/health.")
        return proc.poll() is None

    def start_broker(self) -> bool:
        """Bat Mosquitto noi bo (cwd=broker/) neu Hub dang cau hinh broker noi bo. True = cong 1883 san sang."""
        if not hub_uses_local_broker():
            return True  # dang dung broker cloud -> khong can
        if tcp_port_open(MQTT_LOCAL_PORT):
            self.log(f"[MQTT] Broker noi bo da chay san tai :{MQTT_LOCAL_PORT}.")
            return True
        if not MOSQUITTO_EXE.is_file():
            self.log(f"[LOI] Chua cai Mosquitto ({MOSQUITTO_EXE}). Cai: winget install -e --id EclipseFoundation.Mosquitto")
            return False
        if not (BROKER_DIR / "passwd").is_file() and MQTT_SETUP_SCRIPT.is_file():
            self.log("[MQTT] Chua co tai khoan broker -> tao bang scripts/mqtt_local_setup.py ...")
            subprocess.run([self.python_exe, "-X", "utf8", str(MQTT_SETUP_SCRIPT), "apply"], cwd=str(PROJECT_ROOT),
                           capture_output=True, text=True, timeout=60, creationflags=_no_window_flags())
        try:
            proc = subprocess.Popen([str(MOSQUITTO_EXE), "-c", BROKER_CONF.name], cwd=str(BROKER_DIR),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                    errors="replace", bufsize=1, creationflags=_no_window_flags())
        except Exception as exc:
            self.log(f"[LOI] Khong chay duoc Mosquitto: {exc}")
            return False
        with self.lock:
            self.broker_proc = proc
        threading.Thread(target=self._pipe_reader, args=(proc, "MQTT"), daemon=True).start()
        deadline = time.time() + 5.0
        while time.time() < deadline:
            if proc.poll() is not None:
                self.log(f"[LOI] Mosquitto thoat som (ma {proc.returncode}) - cong {MQTT_LOCAL_PORT} bi chiem?")
                return False
            if tcp_port_open(MQTT_LOCAL_PORT):
                self.log(f"[MQTT] Broker noi bo san sang: 127.0.0.1:{MQTT_LOCAL_PORT} | hotspot 192.168.137.1:{MQTT_LOCAL_PORT} (PID {proc.pid})")
                return True
            time.sleep(0.2)
        self.log("[CANH BAO] Mosquitto da chay nhung chua mo cong 1883.")
        return proc.poll() is None

    def stop_broker(self) -> None:
        with self.lock:
            proc = self.broker_proc
            self.broker_proc = None
        pids = set(find_project_broker_pids())
        if proc is not None and proc.poll() is None:
            pids.add(proc.pid)
        for pid in pids:
            terminate_pid_tree(pid)
        if pids:
            self.log("[MQTT] Da dung broker noi bo.")

    def stop_hub(self, disarm_watchdog: bool = True) -> None:
        self.user_stopped.add("hub")
        if disarm_watchdog:
            self.watchdog_armed_hub = False
        with self.lock:
            proc = self.hub_proc
            self.hub_proc = None
        if proc is not None and proc.poll() is None:
            self.log(f"[HUB] Đang dừng Local Hub (PID {proc.pid})...")
            terminate_pid_tree(proc.pid)
        ext_pids = find_running_python_pids("sepcs_cloud_hub.py")
        for pid in ext_pids:
            self.log(f"[HUB] Đang dừng tiến trình Local Hub ngoài (PID {pid})...")
            terminate_pid_tree(pid)
        self.hub_external = False
        self.log("[HUB] Đã dừng Local Web Server & Hub.")

    def start_camera(
        self,
        auto_connect: bool = True,
        clean_restart: bool = False,
        embedded: bool = False,
        on_hwnd: Optional[Callable[[int], None]] = None,
    ) -> bool:
        self.user_stopped.discard("cam")
        if not CAMERA_SCRIPT.is_file():
            self.log(f"[LOI] Không tìm thấy file Camera Vision: {CAMERA_SCRIPT}")
            return False

        self.cam_cfg = load_camera_config_summary()
        existing_pids = find_running_python_pids("app.py")
        if self.is_cam_process_alive():
            if not clean_restart:
                self.watchdog_armed_cam = True
                self._watchdog_restarts["cam"] = 0
                self.log("[CAM] Camera Vision AI đang chạy sẵn — giữ nguyên phiên hiện tại.")
                return True
        elif existing_pids and not clean_restart:
            self.watchdog_armed_cam = True
            self._watchdog_restarts["cam"] = 0
            self.log(
                f"[CAM] Camera Vision AI đang chạy sẵn (PID {existing_pids[0]}) — tiếp tục liên kết."
            )
            return True

        if clean_restart:
            old_pids = list(existing_pids)
            with self.lock:
                if self.cam_proc is not None and self.cam_proc.poll() is None:
                    if self.cam_proc.pid not in old_pids:
                        old_pids.append(self.cam_proc.pid)
                    self.cam_proc = None
            if old_pids:
                self.log(f"[CAM] Đóng {len(old_pids)} cửa sổ Camera Vision cũ để khởi động lại sạch...")
                for pid in old_pids:
                    terminate_pid_tree(pid)
                time.sleep(0.45)

        cmd = [self.python_exe, "-u", str(CAMERA_SCRIPT)]
        if auto_connect:
            cmd.append("--auto-connect")
        if embedded and sys.platform == "win32":
            cmd.append("--embedded")

        prof = self.cam_cfg.get("profile") or "Mặc định"
        cam_ip = self.cam_cfg.get("camera_ip") or "chưa cấu hình IP"
        self.log(
            f"[CAM] Đang mở Camera Vision AI [{prof} • {cam_ip}] (liên kết Hub :{self.cfg['http_port']} + ESP32 LAN UDP)..."
        )
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["SEPCS_HUB_URL"] = f"http://127.0.0.1:{self.cfg['http_port']}"
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(CAMERA_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=_no_window_flags(),
            )
        except Exception as exc:
            self.log(f"[LOI] Không thể chạy Camera Vision: {exc}")
            return False

        with self.lock:
            self.cam_proc = proc
        threading.Thread(
            target=self._pipe_reader, args=(proc, "CAM", on_hwnd), daemon=True
        ).start()
        time.sleep(0.65)
        if proc.poll() is not None:
            self.log(f"[LOI] Camera Vision thoát sớm (mã {proc.returncode}).")
            return False
        self.watchdog_armed_cam = True
        self._watchdog_restarts["cam"] = 0
        self.log(f"[CAM] Camera Vision AI sẵn sàng (PID {proc.pid}) — tự khóa 4 ô & kết nối ESP32!")
        return True

    def stop_camera(self, disarm_watchdog: bool = True) -> None:
        self.user_stopped.add("cam")
        if disarm_watchdog:
            self.watchdog_armed_cam = False
        with self.lock:
            proc = self.cam_proc
            self.cam_proc = None
        if proc is not None and proc.poll() is None:
            self.log(f"[CAM] Đang đóng Camera Vision AI (PID {proc.pid})...")
            terminate_pid_tree(proc.pid)
        ext_pids = find_running_python_pids("app.py")
        for pid in ext_pids:
            self.log(f"[CAM] Đang đóng tiến trình Camera Vision ngoài (PID {pid})...")
            terminate_pid_tree(pid)
        self.log("[CAM] Đã dừng Camera Vision AI.")

    def open_web_local(self) -> None:
        url = os.environ.get("SEPCS_WEB_APP_URL", self.cfg["node_local_url"])
        self.log(f"[WEB] Đang mở Web App LOCAL trên trình duyệt: {url}")
        try:
            webbrowser.open_new_tab(url)
        except Exception as exc:
            self.log(f"[LOI] Không mở được trình duyệt: {exc}")

    def open_web_lan(self) -> None:
        self.refresh_network_config(announce_change=False)
        url = self.cfg["node_lan_url"]
        self.log(f"[WEB] Đang mở Web App theo IP LAN Wi-Fi: {url}")
        try:
            webbrowser.open_new_tab(url)
        except Exception as exc:
            self.log(f"[LOI] Không mở được trình duyệt: {exc}")

    def flash_esp32(self, port: Optional[str] = None) -> bool:
        """Biên dịch và nạp firmware/esp32/esp_slave (esp_slave.ino + các module) thẳng vào ESP32 Slave qua Arduino CLI."""
        if self.flashing_esp:
            self.log("[ESP32] Đang có tiến trình nạp mạch khác, vui lòng đợi hoàn tất...")
            return False
        self.flashing_esp = True
        try:
            cli = find_arduino_cli()
            if not cli:
                self.log("[LOI] [ESP32] Không tìm thấy arduino-cli.exe (hãy cài Arduino IDE 2.x hoặc thêm arduino-cli vào PATH).")
                return False
            if not BOARD_INO.is_file():
                self.log(f"[LOI] [ESP32] Không tìm thấy file firmware: {BOARD_INO}")
                return False

            target_port = (port or "").strip().upper()
            if not target_port:
                ports = detect_esp_com_ports()
                picked = _pick_default_com_port(ports, "esp32")
                if not picked:
                    self.log("[LOI] [ESP32] Chưa phát hiện mạch ESP32 qua cáp USB (không thấy cổng COM). Hãy cắm cáp dữ liệu USB rồi thử lại.")
                    return False
                target_port = picked["port"]
                self.log(f"[ESP32] Tự chọn cổng USB cho ESP32 Slave: {target_port} ({picked['name']})")

            wifi_cfg = read_board_wifi_config()
            self.log("──────────────────────────────────────────────────────────────")
            self.log(
                f"[ESP32] Bắt đầu biên dịch & nạp esp_slave.ino (ESP32 Slave) -> {target_port} "
                f"(Wi-Fi #1: '{wifi_cfg['WIFI_SSID']}' | #2: '{wifi_cfg['WIFI_ALT_SSID']}')"
            )

            compile_cmd = _arduino_cli_cmd(cli, "compile", "--fqbn", ESP32_FQBN, str(FIRMWARE_DIR))
            self.log("[ESP32] Bước 1/2: Đang biên dịch firmware ESP32 Slave...")
            if not self._run_streamed_cmd(compile_cmd, "ESP32"):
                self.log("[LOI] [ESP32] Biên dịch thất bại — hủy nạp.")
                return False

            upload_cmd = _arduino_cli_cmd(cli, "upload", "-p", target_port, "--fqbn", ESP32_FQBN, str(FIRMWARE_DIR))
            self.log(f"[ESP32] Bước 2/2: Đang nạp xuống {target_port} (không rút cáp USB)...")
            if not self._run_streamed_cmd(upload_cmd, "ESP32"):
                self.log(
                    f"[LOI] [ESP32] Nạp vào {target_port} thất bại. Kiểm tra xem Arduino Serial Monitor có đang chiếm cổng {target_port} không."
                )
                return False

            self.log(
                f"[ESP32] NẠP FIRMWARE THÀNH CÔNG vào {target_port}! ESP32 Slave đang khởi động lại và ghép cặp ESP8266 Master..."
            )
            return True
        finally:
            self.flashing_esp = False

    def flash_esp8266(self, port: Optional[str] = None) -> bool:
        """Biên dịch và nạp firmware/esp8266/esp_master (esp_master.ino + các module) vào ESP8266 Master Gateway."""
        if self.flashing_esp:
            self.log("[ESP8266] Đang có tiến trình nạp mạch khác, vui lòng đợi hoàn tất...")
            return False
        self.flashing_esp = True
        try:
            cli = find_arduino_cli()
            if not cli:
                self.log("[LOI] [ESP8266] Không tìm thấy arduino-cli.exe.")
                return False
            if not ESP8266_INO.is_file():
                self.log(f"[LOI] [ESP8266] Không tìm thấy file firmware: {ESP8266_INO}")
                return False

            target_port = (port or "").strip().upper()
            if not target_port:
                ports = detect_esp_com_ports()
                picked = _pick_default_com_port(ports, "esp8266")
                if not picked:
                    self.log("[LOI] [ESP8266] Chưa phát hiện mạch ESP8266 qua cáp USB (không thấy cổng COM).")
                    return False
                target_port = picked["port"]
                self.log(f"[ESP8266] Tự chọn cổng USB cho ESP8266 Master: {target_port} ({picked['name']})")

            wifi_cfg = read_board_wifi_config()
            self.log("──────────────────────────────────────────────────────────────")
            self.log(
                f"[ESP8266] Bắt đầu biên dịch & nạp esp_master.ino (Master + OLED) -> {target_port} "
                f"(Wi-Fi #1: '{wifi_cfg['WIFI_SSID']}')"
            )

            compile_cmd = _arduino_cli_cmd(cli, "compile", "--fqbn", ESP8266_FQBN, str(ESP8266_DIR))
            self.log("[ESP8266] Bước 1/2: Đang biên dịch firmware ESP8266 Master...")
            if not self._run_streamed_cmd(compile_cmd, "ESP8266"):
                self.log("[LOI] [ESP8266] Biên dịch thất bại — hủy nạp.")
                return False

            upload_cmd = _arduino_cli_cmd(cli, "upload", "-p", target_port, "--fqbn", ESP8266_UPLOAD_FQBN, str(ESP8266_DIR))
            self.log(f"[ESP8266] Bước 2/2: Đang nạp xuống {target_port} (không rút cáp USB)...")
            if not self._run_streamed_cmd(upload_cmd, "ESP8266"):
                self.log(
                    f"[LOI] [ESP8266] Nạp vào {target_port} thất bại. Kiểm tra cổng COM / Serial Monitor."
                )
                return False

            self.log(
                f"[ESP8266] NẠP FIRMWARE THÀNH CÔNG vào {target_port}! ESP8266 Master đang khởi động OLED & kết nối ESP32..."
            )
            return True
        finally:
            self.flashing_esp = False

    def _run_streamed_cmd(self, cmd: List[str], tag: str) -> bool:
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(PROJECT_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=_no_window_flags(),
            )
            assert proc.stdout is not None
            for raw in iter(proc.stdout.readline, ""):
                line = raw.rstrip("\r\n")
                if line:
                    self.log(f"[{tag}] {line}")
            proc.wait()
            return proc.returncode == 0
        except Exception as exc:
            self.log(f"[LOI] [{tag}] Lỗi thực thi lệnh: {exc}")
            return False

    def start_all(
        self,
        open_browser: bool = True,
        auto_connect_cam: bool = True,
        embedded_cam: bool = False,
        on_cam_hwnd: Optional[Callable[[int], None]] = None,
        on_web_ready: Optional[Callable[[], None]] = None,
    ) -> None:
        if self.starting_all:
            return
        self.starting_all = True
        try:
            self.refresh_network_config(announce_change=False)
            self.log("══════════════════════════════════════════════════════════════")
            self.log("KHỞI ĐỘNG & LIÊN KẾT TOÀN BỘ SEPCS (NODE + HUB + CAMERA AI)")
            self.log("══════════════════════════════════════════════════════════════")
            self.sync_wifi_hotspot_async()
            self.start_broker()
            web_ok = self.start_web(force_restart=False)
            hub_ok = self.start_hub(force_restart=False)
            cam_ok = self.start_camera(
                auto_connect=auto_connect_cam,
                clean_restart=False,
                embedded=embedded_cam,
                on_hwnd=on_cam_hwnd,
            )
            if open_browser and web_ok:
                if on_web_ready is not None:
                    on_web_ready()
                else:
                    self.open_web_local()
            if web_ok and hub_ok and cam_ok:
                self.log(
                    f"HOÀN TẤT! Web ({self.cfg['node_local_url']}) + Hub (:{self.cfg['http_port']}) + Camera AI + ESP32 đã liên kết!"
                )
            else:
                self.log("[CANH BAO] Một số thành phần gặp lỗi — xem chi tiết ở Nhật ký bên dưới.")
        finally:
            self.starting_all = False

    def sync_wifi_hotspot_async(self) -> None:
        """21/12: Doc hotspot Windows (ten + mat khau) va so voi firmware ESP32/ESP8266 (Secrets.h o 4).
        Khac -> tu ghi Secrets.h 2 board + bien dich lai (chay nen, khong chan khoi dong). Khong in mat khau.
        Viec nap len board van lam tay (scripts/flash_boards.ps1) khi cam USB."""
        script = PROJECT_ROOT / "scripts" / "wifi_config_tool.py"
        if sys.platform != "win32" or not script.is_file() or getattr(self, "_wifi_sync_running", False):
            return
        self._wifi_sync_running = True

        def _run() -> None:
            try:
                env = os.environ.copy()
                env["PYTHONIOENCODING"] = "utf-8"
                proc = subprocess.Popen(
                    [self.python_exe, "-X", "utf8", "-u", str(script), "sync-hotspot"],
                    cwd=str(PROJECT_ROOT),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    creationflags=_no_window_flags(),
                )
                self._pipe_reader(proc, "WIFI")
                proc.wait(timeout=1500)
            except Exception as exc:
                self.log(f"[WIFI] Không chạy được đồng bộ hotspot: {exc}")
            finally:
                self._wifi_sync_running = False

        threading.Thread(target=_run, daemon=True).start()

    def stop_all(self) -> None:
        if self.stopping_all:
            return
        self.stopping_all = True
        try:
            self.watchdog_armed_web = False
            self.watchdog_armed_hub = False
            self.watchdog_armed_cam = False
            self.log("Đang dừng toàn bộ tiến trình SEPCS Local...")
            self.stop_camera(disarm_watchdog=True)
            self.stop_hub(disarm_watchdog=True)
            self.stop_web(disarm_watchdog=True)
            self.stop_broker()
            self.log("Đã dừng sạch toàn bộ hệ thống.")
        finally:
            self.stopping_all = False

    def watchdog_tick(
        self,
        enabled: bool,
        hub_up: bool,
        cam_up: bool,
        auto_connect_cam: bool,
        web_up: bool = True,
        embedded_cam: bool = False,
        on_cam_hwnd: Optional[Callable[[int], None]] = None,
    ) -> None:
        """Tự khôi phục nếu Node Web, Hub hoặc Camera bị thoát bất ngờ khi chế độ Watchdog bật."""
        if not enabled or self.starting_all or self.stopping_all:
            return
        now = time.time()
        if self.watchdog_armed_web and not web_up and not self.is_web_process_alive():
            if self._watchdog_restarts["web"] < 3 and (now - self._watchdog_last_ts["web"]) > 15.0:
                self._watchdog_restarts["web"] += 1
                self._watchdog_last_ts["web"] = now
                self.log(
                    f"[CANH BAO] [SYS] Watchdog phát hiện Node Web ngừng đột ngột — tự khởi động lại (lần {self._watchdog_restarts['web']}/3)..."
                )
                threading.Thread(target=lambda: self.start_web(force_restart=False), daemon=True).start()
        if self.watchdog_armed_hub and not hub_up and not self.is_hub_process_alive():
            if self._watchdog_restarts["hub"] < 3 and (now - self._watchdog_last_ts["hub"]) > 15.0:
                self._watchdog_restarts["hub"] += 1
                self._watchdog_last_ts["hub"] = now
                self.log(
                    f"[CANH BAO] [SYS] Watchdog phát hiện Local Hub ngừng đột ngột — tự khởi động lại (lần {self._watchdog_restarts['hub']}/3)..."
                )
                threading.Thread(target=lambda: self.start_hub(force_restart=False), daemon=True).start()
        if self.watchdog_armed_cam and not cam_up and not self.is_cam_process_alive():
            if self._watchdog_restarts["cam"] < 3 and (now - self._watchdog_last_ts["cam"]) > 15.0:
                self._watchdog_restarts["cam"] += 1
                self._watchdog_last_ts["cam"] = now
                self.log(
                    f"[CANH BAO] [SYS] Watchdog phát hiện Camera Vision đã tắt — tự mở lại (lần {self._watchdog_restarts['cam']}/3)..."
                )
                threading.Thread(
                    target=lambda: self.start_camera(
                        auto_connect=auto_connect_cam,
                        clean_restart=False,
                        embedded=embedded_cam,
                        on_hwnd=on_cam_hwnd,
                    ),
                    daemon=True,
                ).start()


# 5. GIAO DIỆN SEPCS CONTROL CENTER V2.0
def _classify_log_line(line: str) -> Tuple[str, str]:
    """Trả về (tag_màu, nhóm_bộ_lọc) cho 1 dòng log."""
    up = line.upper()
    if "[LOI]" in up or "ERROR" in up or "TRACEBACK" in up or "EXCEPTION" in up or "❌" in line:
        return "error", "LỖI"
    if "[CANH BAO]" in up or "WARNING" in up or "⚠️" in line:
        return "warn", "LỖI"
    if "[ESP32]" in up or "[ESP8266]" in up or "[FLASH]" in up:
        group = "ESP32"
        tag = "ok" if ("✅" in line or "THÀNH CÔNG" in up) else "esp"
        return tag, group
    if "[CAM]" in up:
        tag = "ok" if ("✅" in line or "SẴN SÀNG" in up) else "cam"
        return tag, "CAM"
    if "[WEB]" in up:
        tag = "ok" if ("✅" in line or "SẴN SÀNG" in up) else "hub"
        return tag, "WEB"
    if "[HUB]" in up:
        tag = "ok" if ("✅" in line or "SẴN SÀNG" in up) else "hub"
        return tag, "HUB"
    if "✅" in line or "✔" in line or "HOÀN TẤT" in up:
        return "ok", "SYS"
    return "sys", "SYS"


def run_gui(auto_start: bool = False, cli_no_browser: bool = False) -> int:
    ipc_cmd = "SHOW_AUTOSTART" if auto_start else "SHOW"
    if try_signal_existing_instance(ipc_cmd):
        return 0

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SEPCS.LocalControlCenter.3.0")
        except Exception:
            pass

    import tkinter as tk
    import customtkinter as ctk

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("dark-blue")

    class SepcsLauncherApp(ctk.CTk):
        def __init__(self) -> None:
            super().__init__()
            self.title("SEPCS Control Center")
            self.minsize(980, 660)
            self._init_window_geometry(1360, 840)
            self.configure(fg_color="#0B1120")

            if ICON_FILE.is_file():
                try:
                    self.iconbitmap(str(ICON_FILE))
                except Exception:
                    pass

            self.prefs = load_launcher_prefs()
            self._log_writer = RotatingLogWriter()
            self._log_queue: "queue.Queue[str]" = queue.Queue()
            self._log_history: Deque[Tuple[str, str, str]] = deque(maxlen=1500)
            self._active_log_filter = str(self.prefs.get("log_filter") or "Tất cả")

            self.mgr = SepcsProcessManager(self.enqueue_log)
            self._docker = Win32WindowDocker()
            self._closing = False
            self._active_tab = "Điều khiển"
            self._web_health_cache: Optional[Dict[str, Any]] = None
            self._health_cache: Optional[Dict[str, Any]] = None
            self._fused_cache: Optional[Dict[str, Any]] = None
            self._cam_pid_alive_external = False
            self._cam_external_pids: List[int] = []
            self._last_cam_attach_try = 0.0
            self._com_ports_cache: List[Dict[str, Any]] = []
            self._wifi_cfg_cache: Dict[str, str] = read_board_wifi_config()
            self._hotspot_cache: Optional[Dict[str, Any]] = None
            self._last_hotspot_refresh = 0.0
            self._last_net_refresh = time.time()
            self._last_com_refresh = 0.0
            self._wifi_dialog: Optional[Any] = None

            # Embedded child window handles (WebView2 & Camera AI)
            self._web_panel_proc: Optional[subprocess.Popen] = None
            self._web_panel_hwnd: Optional[int] = None
            self._web_panel_wf_visible: Optional[bool] = None
            self._web_panel_detached: bool = False
            self._web_panel_error: str = ""
            self._web_last_url: str = self.mgr.cfg["node_local_url"]
            self._web_was_up: bool = False
            self._pos_notify_after: Optional[str] = None
            self._sync_vis_after: Optional[str] = None
            self._overlay_guard_after: Optional[str] = None
            self._cam_hwnd: Optional[int] = None
            self._cam_detached: bool = False

            self._ipc = SingleInstanceServer(self._on_ipc_command)
            self._ipc.start()

            self._build_ui(cli_no_browser=cli_no_browser)
            self.protocol("WM_DELETE_WINDOW", self._on_close)

            self.after(120, self._drain_logs)
            threading.Thread(target=self._poll_status_loop, daemon=True).start()
            self.after(500, self._refresh_status_ui)

            self.enqueue_log(f"[INIT] SEPCS Control Center v{LAUNCHER_VERSION} | Thư mục: {PROJECT_ROOT}")
            self.enqueue_log(
                f"[INIT] Web App Node  : {self.mgr.cfg['node_local_url']}  |  LAN Wi-Fi: {self.mgr.cfg['node_lan_url']}  |  Hub: :{self.mgr.cfg['http_port']}"
            )
            self.enqueue_log(
                f"[INIT] Wi-Fi ESP     : 5 mạng trong Secrets.h, ưu tiên hotspot '{self._wifi_cfg_cache.get('WIFI_HOTSPOT_SSID') or '—'}' khi có sóng"
            )
            self.enqueue_log(
                f"[INIT] File nhật ký  : {LOG_FILE}"
            )

            self.bind("<Control-Key-1>", lambda _e: self._switch_tab("Điều khiển"))
            self.bind("<Control-Key-2>", lambda _e: self._switch_tab("Web App"))
            self.bind("<Control-Key-3>", lambda _e: self._switch_tab("Camera AI"))
            self.bind("<Map>", self._on_root_map)
            self.bind("<Unmap>", self._on_root_unmap)
            self.bind("<Configure>", self._on_root_configure)

            if auto_start:
                self.after(420, self._handle_start_all)

        def _init_window_geometry(self, target_w: int, target_h: int) -> None:
            try:
                scaling = float(self._get_window_scaling()) or 1.0
            except Exception:
                scaling = 1.0
            avail_x, avail_y = 0, 0
            avail_w = int(self.winfo_screenwidth() * scaling)
            avail_h = int(self.winfo_screenheight() * scaling)
            if sys.platform == "win32":
                try:
                    import ctypes
                    from ctypes import wintypes

                    rect = wintypes.RECT()
                    if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                        avail_x, avail_y = rect.left, rect.top
                        avail_w = max(980, rect.right - rect.left)
                        avail_h = max(660, rect.bottom - rect.top)
                except Exception:
                    pass
            w_log = min(target_w, max(980, int((avail_w - 28) / scaling)))
            h_log = min(target_h, max(660, int((avail_h - 28) / scaling)))
            x = avail_x + max(0, (avail_w - int(w_log * scaling)) // 2)
            y = avail_y + max(0, (avail_h - int(h_log * scaling)) // 2)
            self.geometry(f"{w_log}x{h_log}+{x}+{y}")

        # IPC (Single Instance)
        def _on_ipc_command(self, cmd: str) -> None:
            if cmd == "QUIT":
                self.after(0, lambda: self._on_close(force_stop=True))
                return
            self.after(0, lambda: self._bring_to_front(trigger_autostart=(cmd == "SHOW_AUTOSTART")))

        def _bring_to_front(self, trigger_autostart: bool = False) -> None:
            try:
                self.deiconify()
                self.state("normal")
                self.lift()
                self.attributes("-topmost", True)
                self.after(180, lambda: self.attributes("-topmost", False))
                self.focus_force()
            except Exception:
                pass
            self.enqueue_log("[SYS] Cửa sổ SEPCS Control Center đang chạy sẵn — đã đưa lên phía trước.")
            if trigger_autostart:
                web_up = bool(self._web_health_cache and self._web_health_cache.get("ok"))
                hub_up = bool(self._health_cache and self._health_cache.get("ok"))
                cam_up = self.mgr.is_cam_process_alive() or self._cam_pid_alive_external
                if not (web_up and hub_up and cam_up):
                    self._handle_start_all()

        # UI BUILD
        def _build_ui(self, cli_no_browser: bool = False) -> None:
            # 0. UNIFIED TOP NAV BAR (ALWAYS VISIBLE)
            topbar = ctk.CTkFrame(
                self, fg_color="#0F172A", corner_radius=0, border_width=0, height=50
            )
            topbar.pack(fill="x", side="top")
            topbar.pack_propagate(False)

            ctk.CTkLabel(
                topbar,
                text="SEPCS",
                font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
                text_color="#F8FAFC",
            ).pack(side="left", padx=(16, 14))

            self.seg_nav = ctk.CTkSegmentedButton(
                topbar,
                values=list(NAV_TABS),
                command=self._switch_tab,
                height=32,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                fg_color="#1E293B",
                selected_color="#10B981",
                selected_hover_color="#059669",
                unselected_color="#1E293B",
                unselected_hover_color="#334155",
                text_color="#E2E8F0",
            )
            self.seg_nav.set("Điều khiển")
            self.seg_nav.pack(side="left", pady=9)

            self.lbl_overall = ctk.CTkLabel(
                topbar,
                text="CHỜ KHỞI ĐỘNG",
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                fg_color="#1E293B",
                text_color="#CBD5E1",
                corner_radius=8,
                padx=11,
                pady=5,
            )
            self.lbl_overall.pack(side="right", padx=(8, 14))

            self.lbl_nav_dots = ctk.CTkLabel(
                topbar,
                text="WEB --  •  HUB --  •  CAM --  •  ESP --",
                font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
                text_color="#94A3B8",
            )
            self.lbl_nav_dots.pack(side="right", padx=(0, 6))

            ctk.CTkFrame(self, fg_color="#1E293B", height=1, corner_radius=0).pack(fill="x")

            # TAB CONTAINER
            self.tab_container = ctk.CTkFrame(self, fg_color="#0B1120", corner_radius=0)
            self.tab_container.pack(fill="both", expand=True)

            self.tab_control = ctk.CTkFrame(self.tab_container, fg_color="#0B1120", corner_radius=0)
            self.tab_web = ctk.CTkFrame(self.tab_container, fg_color="#0B1120", corner_radius=0)
            self.tab_cam = ctk.CTkFrame(self.tab_container, fg_color="#0B1120", corner_radius=0)
            self._tab_frames = {
                "Điều khiển": self.tab_control,
                "Web App": self.tab_web,
                "Camera AI": self.tab_cam,
            }

            self._build_control_tab(self.tab_control, cli_no_browser=cli_no_browser)
            self._build_web_tab(self.tab_web)
            self._build_camera_tab(self.tab_cam)
            self.tab_control.pack(fill="both", expand=True)

        def _build_control_tab(self, parent: Any, cli_no_browser: bool = False) -> None:
            # 1. HEADER
            header = ctk.CTkFrame(
                parent, fg_color="#111827", corner_radius=12, border_width=1, border_color="#1F2937"
            )
            header.pack(fill="x", padx=14, pady=(10, 7))

            left_h = ctk.CTkFrame(header, fg_color="transparent")
            left_h.pack(side="left", padx=14, pady=8)
            ctk.CTkLabel(
                left_h,
                text="ĐIỀU KHIỂN HỆ THỐNG SEPCS",
                font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
                text_color="#F8FAFC",
            ).pack(anchor="w")
            self.lbl_subtitle = ctk.CTkLabel(
                left_h,
                text=f"Web {self.mgr.cfg['node_local_url']}  •  LAN {self.mgr.cfg['node_lan_url']}  •  Hub :{self.mgr.cfg['http_port']}",
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color="#94A3B8",
            )
            self.lbl_subtitle.pack(anchor="w", pady=(1, 0))

            right_h = ctk.CTkFrame(header, fg_color="transparent")
            right_h.pack(side="right", padx=12, pady=8)

            for label, cmd, tip_color in (
                ("Lối tắt", self._handle_create_shortcut, "#1E293B"),
                ("Mạng", self._handle_refresh_network, "#1E293B"),
                ("Kiểm tra", self._handle_preflight_check, "#1E3A5F"),
            ):
                ctk.CTkButton(
                    right_h,
                    text=label,
                    width=84,
                    height=28,
                    font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                    fg_color=tip_color,
                    hover_color="#334155",
                    text_color="#E2E8F0",
                    corner_radius=7,
                    command=cmd,
                ).pack(side="right", padx=(5, 0))

            # 2. MASTER 1-BUTTON ACTION BAR
            action_card = ctk.CTkFrame(
                parent, fg_color="#111827", corner_radius=12, border_width=1, border_color="#1F2937"
            )
            action_card.pack(fill="x", padx=14, pady=(0, 7))

            btn_row = ctk.CTkFrame(action_card, fg_color="transparent")
            btn_row.pack(fill="x", padx=12, pady=(9, 6))

            self.btn_start_all = ctk.CTkButton(
                btn_row,
                text="KHỞI ĐỘNG HỆ THỐNG",
                height=42,
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                fg_color="#10B981",
                hover_color="#059669",
                text_color="#042F2E",
                corner_radius=10,
                command=self._handle_start_all,
            )
            self.btn_start_all.pack(side="left", fill="x", expand=True, padx=(0, 10))

            self.btn_stop_all = ctk.CTkButton(
                btn_row,
                text="DỪNG TẤT CẢ",
                width=165,
                height=42,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                fg_color="#DC2626",
                hover_color="#B91C1C",
                text_color="#FFFFFF",
                corner_radius=10,
                command=self._handle_stop_all,
            )
            self.btn_stop_all.pack(side="right")

            opts_row = ctk.CTkFrame(action_card, fg_color="transparent")
            opts_row.pack(fill="x", padx=14, pady=(0, 8))

            init_open_web = False if cli_no_browser else bool(self.prefs["open_web"])
            self.var_open_web = ctk.BooleanVar(value=init_open_web)
            self.var_auto_cam = ctk.BooleanVar(value=bool(self.prefs["auto_cam"]))
            self.var_watchdog = ctk.BooleanVar(value=bool(self.prefs["watchdog_enabled"]))
            self.var_stop_on_close = ctk.BooleanVar(value=bool(self.prefs["stop_on_close"]))
            self.var_embed = ctk.BooleanVar(value=bool(self.prefs.get("embed_windows", True)))

            for text, var in (
                ("Tự mở tab Web App", self.var_open_web),
                ("Tự kết nối Camera EZVIZ", self.var_auto_cam),
                ("Mở Web & Camera trong cửa sổ này", self.var_embed),
                ("Tự khởi động lại khi lỗi", self.var_watchdog),
                ("Dừng hệ thống khi đóng", self.var_stop_on_close),
            ):
                ctk.CTkCheckBox(
                    opts_row,
                    text=text,
                    variable=var,
                    command=self._persist_prefs,
                    font=ctk.CTkFont(size=12),
                    text_color="#CBD5E1",
                    checkbox_width=17,
                    checkbox_height=17,
                ).pack(side="left", padx=(0, 14))

            # 3. LIVE 4-SLOT & SAFETY TELEMETRY STRIP
            telem_card = ctk.CTkFrame(
                parent, fg_color="#0F172A", corner_radius=12, border_width=1, border_color="#1E293B"
            )
            telem_card.pack(fill="x", padx=14, pady=(0, 7))

            telem_top = ctk.CTkFrame(telem_card, fg_color="transparent")
            telem_top.pack(fill="x", padx=12, pady=(8, 5))

            ctk.CTkLabel(
                telem_top,
                text="GIÁM SÁT NHANH 4 Ô SẠC & AN TOÀN PCCC",
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                text_color="#94A3B8",
            ).pack(side="left")

            self.lbl_telem_source = ctk.CTkLabel(
                telem_top,
                text="Chưa có dữ liệu trực tiếp từ ESP32",
                font=ctk.CTkFont(size=11, weight="bold"),
                text_color="#94A3B8",
            )
            self.lbl_telem_source.pack(side="right")

            telem_body = ctk.CTkFrame(telem_card, fg_color="transparent")
            telem_body.pack(fill="x", padx=12, pady=(0, 9))

            slots_wrap = ctk.CTkFrame(telem_body, fg_color="transparent")
            slots_wrap.pack(side="left", fill="x", expand=True)

            self.slot_widgets: Dict[str, Tuple[Any, Any, Any]] = {}
            for sid in ("A01", "A02", "A03", "A04"):
                tile = ctk.CTkFrame(
                    slots_wrap,
                    fg_color="#111827",
                    corner_radius=8,
                    border_width=1,
                    border_color="#1F2937",
                    width=105,
                    height=54,
                )
                tile.pack(side="left", fill="x", expand=True, padx=(0, 6))
                tile.pack_propagate(False)
                lbl_id = ctk.CTkLabel(
                    tile,
                    text=f"{sid} • CHỜ",
                    font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                    text_color="#94A3B8",
                )
                lbl_id.pack(anchor="w", padx=8, pady=(5, 0))
                lbl_sub = ctk.CTkLabel(
                    tile,
                    text="-- °C  |  -- cm",
                    font=ctk.CTkFont(family="Consolas", size=10),
                    text_color="#64748B",
                )
                lbl_sub.pack(anchor="w", padx=8, pady=(1, 4))
                self.slot_widgets[sid] = (tile, lbl_id, lbl_sub)

            env_wrap = ctk.CTkFrame(
                telem_body,
                fg_color="#111827",
                corner_radius=8,
                border_width=1,
                border_color="#1F2937",
            )
            env_wrap.pack(side="right", padx=(4, 0))

            self.lbl_env_line1 = ctk.CTkLabel(
                env_wrap,
                text="Nhiệt --°C   •   Gas --%   •   Quạt --%",
                font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
                text_color="#94A3B8",
            )
            self.lbl_env_line1.pack(anchor="w", padx=10, pady=(6, 1))
            self.lbl_env_line2 = ctk.CTkLabel(
                env_wrap,
                text="Barie: --   •   Relay: --   •   Mức: --",
                font=ctk.CTkFont(family="Consolas", size=11),
                text_color="#64748B",
            )
            self.lbl_env_line2.pack(anchor="w", padx=10, pady=(1, 6))

            # 4. SERVICE CARDS
            cards = ctk.CTkFrame(parent, fg_color="transparent")
            cards.pack(fill="x", padx=14, pady=(0, 6))

            # Card 1: Node Web Server (Express MVC + React)
            self.lbl_web_status, self.lbl_web_detail = self._create_service_row(
                cards,
                title=f"1. Web App (:{self.mgr.cfg['node_port']} • MQTT)",
                detail="Đang kiểm tra máy chủ Web...",
                buttons=[
                    ("Xem Web", "#10B981", lambda: self._open_or_start_web_tab()),
                    ("Mở ngoài", "#0EA5E9", self.mgr.open_web_local),
                    ("Khởi động lại", "#334155", lambda: self._run_bg(self._restart_web_and_reload)),
                    ("Tắt", "#7F1D1D", lambda: self._run_bg(lambda: self.mgr.stop_web(disarm_watchdog=True))),
                ],
            )

            # Card 2: Python Local Hub
            self.lbl_hub_status, self.lbl_hub_detail = self._create_service_row(
                cards,
                title=f"2. Hub đồng bộ (:{self.mgr.cfg['http_port']} • Camera • EMQX • Supabase)",
                detail="Đang kiểm tra Hub...",
                buttons=[
                    ("Bật", "#2563EB", lambda: self._run_bg(lambda: self.mgr.start_hub(force_restart=False))),
                    ("Khởi động lại", "#334155", lambda: self._run_bg(lambda: self.mgr.start_hub(force_restart=True))),
                    ("Tắt", "#7F1D1D", lambda: self._run_bg(lambda: self.mgr.stop_hub(disarm_watchdog=True))),
                ],
            )

            # Card 3: Camera Vision AI
            self.lbl_cam_status, self.lbl_cam_detail = self._create_service_row(
                cards,
                title="3. Camera AI (EZVIZ 1080p • ESP32 LAN)",
                detail="Camera chưa khởi động.",
                buttons=[
                    ("Xem Cam", "#2563EB", lambda: self._open_or_start_cam_tab()),
                    ("Khởi động lại", "#334155", lambda: self._run_bg(lambda: self._start_camera_managed(clean_restart=True))),
                    ("Tắt", "#7F1D1D", lambda: self._run_bg(self._stop_camera_managed)),
                ],
            )

            # Card 4: ESP32 Slave + ESP8266 Master Hardware & LAN Access
            self.lbl_esp_status, self.lbl_esp_detail, card4_btns = self._create_service_row(
                cards,
                title="4. ESP32 & ESP8266 (OLED • EMQX • LAN)",
                detail=f"Link ĐT cùng Wi-Fi: {self.mgr.cfg['node_lan_url']}",
                buttons=[
                    ("Wi-Fi", "#0F766E", self._open_wifi_modal),
                    ("Nạp ESP32", "#B45309", self._handle_flash_esp32),
                    ("Nạp 8266", "#9A3412", self._handle_flash_esp8266),
                    ("Mở LAN", "#1D4ED8", self.mgr.open_web_lan),
                    ("Copy LAN", "#334155", self._copy_lan_url),
                ],
                return_buttons=True,
            )
            self.btn_flash_esp = card4_btns[1]
            self.btn_flash_8266 = card4_btns[2]

            # 5. COLOR-CODED FILTERABLE LIVE LOG PANEL
            log_frame = ctk.CTkFrame(
                parent, fg_color="#0F172A", corner_radius=12, border_width=1, border_color="#1E293B"
            )
            log_frame.pack(fill="both", expand=True, padx=14, pady=(0, 10))

            log_hdr = ctk.CTkFrame(log_frame, fg_color="transparent")
            log_hdr.pack(fill="x", padx=12, pady=(8, 4))

            ctk.CTkLabel(
                log_hdr,
                text="Nhật ký trực tiếp",
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color="#94A3B8",
            ).pack(side="left", padx=(0, 10))

            self.seg_filter = ctk.CTkSegmentedButton(
                log_hdr,
                values=list(LOG_FILTERS),
                command=self._on_filter_change,
                height=24,
                font=ctk.CTkFont(size=11, weight="bold"),
                fg_color="#1E293B",
                selected_color="#2563EB",
                selected_hover_color="#1D4ED8",
                unselected_color="#1E293B",
                unselected_hover_color="#334155",
            )
            self.seg_filter.set(self._active_log_filter)
            self.seg_filter.pack(side="left")

            ctk.CTkButton(
                log_hdr,
                text="Xóa",
                width=58,
                height=24,
                font=ctk.CTkFont(size=11),
                fg_color="#1E293B",
                hover_color="#334155",
                command=self._clear_logs,
            ).pack(side="right", padx=(6, 0))

            ctk.CTkButton(
                log_hdr,
                text="Mở file log",
                width=96,
                height=24,
                font=ctk.CTkFont(size=11),
                fg_color="#1E293B",
                hover_color="#334155",
                command=self._open_log_file,
            ).pack(side="right")

            self.txt_logs = ctk.CTkTextbox(
                log_frame,
                font=ctk.CTkFont(family="Consolas", size=11),
                fg_color="#020617",
                text_color="#E2E8F0",
                border_width=0,
                wrap="word",
            )
            self.txt_logs.pack(fill="both", expand=True, padx=10, pady=(0, 10))
            self._configure_log_tags()
            self.txt_logs.configure(state="disabled")

        def _build_web_tab(self, parent: Any) -> None:
            bar = ctk.CTkFrame(parent, fg_color="#111827", corner_radius=0, height=40)
            bar.pack(fill="x")
            bar.pack_propagate(False)

            for txt, w, cmd in (
                ("←", 34, lambda: self._send_web_cmd("back")),
                ("→", 34, lambda: self._send_web_cmd("forward")),
                ("↻", 34, self._reload_web_panel),
                ("Trang chủ", 82, lambda: self._navigate_web_panel(self.mgr.cfg["node_local_url"])),
            ):
                ctk.CTkButton(
                    bar, text=txt, width=w, height=28, fg_color="#1E293B", hover_color="#334155",
                    font=ctk.CTkFont(size=12, weight="bold"), corner_radius=6, command=cmd,
                ).pack(side="left", padx=(6 if txt == "←" else 4, 0), pady=6)

            self.ent_web_url = ctk.CTkEntry(
                bar, height=28, fg_color="#020617", border_color="#1F2937",
                font=ctk.CTkFont(family="Consolas", size=11), text_color="#E2E8F0",
            )
            self.ent_web_url.insert(0, self.mgr.cfg["node_local_url"])
            self.ent_web_url.bind("<Return>", lambda _e: self._navigate_web_panel(self.ent_web_url.get()))
            self.ent_web_url.pack(side="left", fill="x", expand=True, padx=8, pady=6)

            self.btn_web_detach = ctk.CTkButton(
                bar, text="Tách cửa sổ", width=96, height=28, fg_color="#334155", hover_color="#475569",
                font=ctk.CTkFont(size=11, weight="bold"), corner_radius=6, command=self._toggle_web_detach,
            )
            self.btn_web_detach.pack(side="right", padx=(4, 8), pady=6)

            ctk.CTkButton(
                bar, text="Mở trình duyệt ngoài", width=138, height=28, fg_color="#0EA5E9", hover_color="#0284C7",
                font=ctk.CTkFont(size=11, weight="bold"), corner_radius=6, command=self.mgr.open_web_local,
            ).pack(side="right", padx=(4, 0), pady=6)

            # Plain tk.Frame so CustomTkinter's canvas never overlaps the reparented WebView2 HWND.
            self.web_host = tk.Frame(parent, bg="#0B1120", highlightthickness=0, bd=0)
            self.web_host.pack(fill="both", expand=True)
            self.web_host.bind("<Configure>", lambda _e: self._sync_web_geometry())
            self.web_host.bind("<Button-1>", lambda _e: self._docker.focus_child(self._web_panel_hwnd))

            self.web_placeholder = ctk.CTkFrame(self.web_host, fg_color="transparent")
            self.lbl_web_ph = ctk.CTkLabel(
                self.web_placeholder,
                text="Web App SEPCS chưa sẵn sàng.",
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                text_color="#CBD5E1",
            )
            self.lbl_web_ph.pack(pady=(0, 6))
            self.lbl_web_ph_sub = ctk.CTkLabel(
                self.web_placeholder,
                text="Bấm nút bên dưới để bật máy chủ Web (:3001) và tải giao diện.",
                font=ctk.CTkFont(size=12),
                text_color="#94A3B8",
            )
            self.lbl_web_ph_sub.pack(pady=(0, 14))
            ph_btns = ctk.CTkFrame(self.web_placeholder, fg_color="transparent")
            ph_btns.pack()
            self.btn_web_ph_primary = ctk.CTkButton(
                ph_btns, text="Bật & Tải Web App", width=160, height=34,
                fg_color="#10B981", hover_color="#059669", text_color="#042F2E",
                font=ctk.CTkFont(size=12, weight="bold"), command=self._handle_web_placeholder_action,
            )
            self.btn_web_ph_primary.pack(side="left", padx=4)
            ctk.CTkButton(
                ph_btns, text="Mở trình duyệt ngoài", width=150, height=34,
                fg_color="#1E293B", hover_color="#334155",
                font=ctk.CTkFont(size=12, weight="bold"), command=self.mgr.open_web_local,
            ).pack(side="left", padx=4)
            self.web_placeholder.place(relx=0.5, rely=0.5, anchor="center")

        def _build_camera_tab(self, parent: Any) -> None:
            bar = ctk.CTkFrame(parent, fg_color="#111827", corner_radius=0, height=40)
            bar.pack(fill="x")
            bar.pack_propagate(False)

            self.lbl_cam_tab_status = ctk.CTkLabel(
                bar,
                text="Camera Vision AI • Đang tắt",
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color="#CBD5E1",
            )
            self.lbl_cam_tab_status.pack(side="left", padx=12)

            ctk.CTkButton(
                bar, text="Dừng Camera", width=98, height=28, fg_color="#7F1D1D", hover_color="#991B1B",
                font=ctk.CTkFont(size=11, weight="bold"), corner_radius=6,
                command=lambda: self._run_bg(self._stop_camera_managed),
            ).pack(side="right", padx=(4, 8), pady=6)

            self.btn_cam_detach = ctk.CTkButton(
                bar, text="Tách cửa sổ", width=96, height=28, fg_color="#334155", hover_color="#475569",
                font=ctk.CTkFont(size=11, weight="bold"), corner_radius=6, command=self._toggle_cam_detach,
            )
            self.btn_cam_detach.pack(side="right", padx=(4, 0), pady=6)

            ctk.CTkButton(
                bar, text="Khởi động lại", width=102, height=28, fg_color="#1E293B", hover_color="#334155",
                font=ctk.CTkFont(size=11, weight="bold"), corner_radius=6,
                command=lambda: self._run_bg(lambda: self._start_camera_managed(clean_restart=True)),
            ).pack(side="right", padx=(4, 0), pady=6)

            ctk.CTkButton(
                bar, text="Bật Camera", width=96, height=28, fg_color="#2563EB", hover_color="#1D4ED8",
                font=ctk.CTkFont(size=11, weight="bold"), corner_radius=6,
                command=lambda: self._run_bg(lambda: self._start_camera_managed(clean_restart=False)),
            ).pack(side="right", padx=(4, 0), pady=6)

            self.cam_host = tk.Frame(parent, bg="#0B1120", highlightthickness=0, bd=0)
            self.cam_host.pack(fill="both", expand=True)
            self.cam_host.bind("<Configure>", lambda _e: self._sync_cam_geometry())
            self.cam_host.bind("<Button-1>", lambda _e: self._docker.focus_child(self._cam_hwnd))

            self.cam_placeholder = ctk.CTkFrame(self.cam_host, fg_color="transparent")
            self.lbl_cam_ph = ctk.CTkLabel(
                self.cam_placeholder,
                text="Camera Vision AI đang tắt.",
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                text_color="#CBD5E1",
            )
            self.lbl_cam_ph.pack(pady=(0, 6))
            self.lbl_cam_ph_sub = ctk.CTkLabel(
                self.cam_placeholder,
                text="Bấm Bật Camera AI để khởi chạy và ghép trực tiếp vào cửa sổ này.",
                font=ctk.CTkFont(size=12),
                text_color="#94A3B8",
            )
            self.lbl_cam_ph_sub.pack(pady=(0, 14))
            self.btn_cam_ph_primary = ctk.CTkButton(
                self.cam_placeholder, text="Bật Camera AI", width=160, height=34,
                fg_color="#2563EB", hover_color="#1D4ED8",
                font=ctk.CTkFont(size=12, weight="bold"), command=self._handle_cam_placeholder_action,
            )
            self.btn_cam_ph_primary.pack()
            self.cam_placeholder.place(relx=0.5, rely=0.5, anchor="center")

        # TAB SWITCHING & EMBEDDED PANELS
        def report_callback_exception(self, exc: Any, val: Any, tb: Any) -> None:
            import traceback
            msg = "".join(traceback.format_exception_only(exc, val)).strip()
            try:
                self.enqueue_log(f"[LOI] [UI] {msg}")
            except Exception:
                pass
            traceback.print_exception(exc, val, tb)

        def _schedule_sync_visibility(self, delay_ms: int = 30) -> None:
            if self._closing:
                return
            if self._sync_vis_after is not None:
                try:
                    self.after_cancel(self._sync_vis_after)
                except Exception:
                    pass
            self._sync_vis_after = self.after(delay_ms, self._sync_embedded_visibility)

        def _start_overlay_guard(self) -> None:
            if self._closing or self._overlay_guard_after is not None:
                return
            if self._active_tab in ("Web App", "Camera AI"):
                self._overlay_guard_after = self.after(180, self._overlay_guard_tick)

        def _stop_overlay_guard(self) -> None:
            if self._overlay_guard_after is not None:
                try:
                    self.after_cancel(self._overlay_guard_after)
                except Exception:
                    pass
                self._overlay_guard_after = None

        def _overlay_guard_tick(self) -> None:
            self._overlay_guard_after = None
            if self._closing or self._active_tab not in ("Web App", "Camera AI"):
                return
            self._sync_web_geometry()
            self._sync_cam_geometry()
            self._overlay_guard_after = self.after(180, self._overlay_guard_tick)

        def _on_root_map(self, event: Any) -> None:
            if event.widget is not self or self._closing:
                return
            self._schedule_sync_visibility(60)
            self._start_overlay_guard()

        def _on_root_unmap(self, event: Any) -> None:
            if event.widget is not self or self._closing:
                return
            self._stop_overlay_guard()
            if not self._web_panel_detached and self._docker.is_docked(self._web_panel_hwnd):
                self._docker.set_visible(self._web_panel_hwnd, False)
            if not self._cam_detached and self._docker.is_docked(self._cam_hwnd):
                self._docker.set_visible(self._cam_hwnd, False)

        def _switch_tab(self, tab_name: str) -> None:
            if tab_name not in self._tab_frames or self._closing:
                return
            # Hide inactive overlays asynchronously BEFORE pack_forget() so they never flash over the next tab.
            if tab_name != "Web App" and not self._web_panel_detached and self._docker.is_docked(self._web_panel_hwnd):
                self._sync_web_panel_wf_visible(False)
                self._docker.set_visible(self._web_panel_hwnd, False)
            if tab_name != "Camera AI" and not self._cam_detached and self._docker.is_docked(self._cam_hwnd):
                self._docker.set_visible(self._cam_hwnd, False)
            self._active_tab = tab_name
            try:
                if self.seg_nav.get() != tab_name:
                    self.seg_nav.set(tab_name)
            except Exception:
                pass
            for name, frame in self._tab_frames.items():
                if name == tab_name:
                    frame.pack(fill="both", expand=True)
                else:
                    frame.pack_forget()
            self.update_idletasks()
            if tab_name == "Web App":
                web_up = bool(self._web_health_cache and self._web_health_cache.get("ok")) or self.mgr.is_web_process_alive()
                if web_up and self.var_embed.get() and not self._web_panel_detached:
                    self._ensure_web_panel()
                self._start_overlay_guard()
            elif tab_name == "Camera AI":
                if self.var_embed.get() and not self._cam_detached:
                    self._try_attach_existing_camera()
                self._start_overlay_guard()
            else:
                self._stop_overlay_guard()
            self._schedule_sync_visibility(40)

        def _on_root_configure(self, event: Any) -> None:
            if event.widget is not self or self._closing:
                return
            self._sync_web_geometry()
            self._sync_cam_geometry()

        def _sync_web_geometry(self) -> None:
            if self._active_tab == "Web App" and not self._web_panel_detached and self._docker.is_docked(self._web_panel_hwnd):
                self._docker.resize(self._web_panel_hwnd, self.web_host.winfo_id())

        def _sync_cam_geometry(self) -> None:
            if self._active_tab == "Camera AI" and not self._cam_detached and self._docker.is_docked(self._cam_hwnd):
                self._docker.resize(self._cam_hwnd, self.cam_host.winfo_id())

        def _sync_embedded_visibility(self) -> None:
            self._sync_vis_after = None
            if self._closing:
                return
            modal_open = self._wifi_dialog is not None and bool(getattr(self._wifi_dialog, "winfo_exists", lambda: False)())
            if not self._web_panel_detached and self._docker.is_docked(self._web_panel_hwnd):
                show_w = (self._active_tab == "Web App") and not modal_open
                self._sync_web_panel_wf_visible(show_w)
                if show_w:
                    self._docker.resize(self._web_panel_hwnd, self.web_host.winfo_id())
                else:
                    self._docker.set_visible(self._web_panel_hwnd, False)
            if not self._cam_detached and self._docker.is_docked(self._cam_hwnd):
                show_c = (self._active_tab == "Camera AI") and not modal_open
                self._docker.set_visible(self._cam_hwnd, show_c, self.cam_host.winfo_id() if show_c else None)
            self._update_placeholders()

        def _update_placeholders(self) -> None:
            web_up = bool(self._web_health_cache and self._web_health_cache.get("ok"))
            web_docked = (not self._web_panel_detached) and self._docker.is_valid(self._web_panel_hwnd)
            if web_docked:
                self.web_placeholder.place_forget()
                self.btn_web_detach.configure(text="Tách cửa sổ", state="normal")
            else:
                self.web_placeholder.place(relx=0.5, rely=0.5, anchor="center")
                if self._web_panel_detached and self._docker.is_valid(self._web_panel_hwnd):
                    self.lbl_web_ph.configure(text="Web App đang mở ở cửa sổ riêng.")
                    self.lbl_web_ph_sub.configure(text="Bấm Ghép lại để đưa trình duyệt trở về tab này.")
                    self.btn_web_ph_primary.configure(text="Ghép lại vào đây")
                    self.btn_web_detach.configure(text="Ghép lại", state="normal")
                elif self._web_panel_error:
                    self.lbl_web_ph.configure(text="Không thể mở giao diện Web.")
                    self.lbl_web_ph_sub.configure(text=self._web_panel_error)
                    self.btn_web_ph_primary.configure(text="Thử nhúng lại")
                    self.btn_web_detach.configure(text="Tách cửa sổ", state="disabled")
                elif web_up:
                    self.lbl_web_ph.configure(text="Đang tải Web App…")
                    self.lbl_web_ph_sub.configure(text=self.mgr.cfg["node_local_url"])
                    self.btn_web_ph_primary.configure(text="Tải lại Web App")
                    self.btn_web_detach.configure(text="Tách cửa sổ", state="disabled")
                else:
                    self.lbl_web_ph.configure(text=f"Node Web Server (:{self.mgr.cfg['node_port']}) chưa chạy.")
                    self.lbl_web_ph_sub.configure(text="Bấm nút bên dưới để bật máy chủ Web và mở giao diện.")
                    self.btn_web_ph_primary.configure(text="Bật & Tải Web App")
                    self.btn_web_detach.configure(text="Tách cửa sổ", state="disabled")

            cam_up = self.mgr.is_cam_process_alive() or self._cam_pid_alive_external
            cam_docked = (not self._cam_detached) and self._docker.is_valid(self._cam_hwnd)
            if cam_docked:
                self.cam_placeholder.place_forget()
                self.btn_cam_detach.configure(text="Tách cửa sổ", state="normal")
                self.lbl_cam_tab_status.configure(text="Camera AI • Đang chạy", text_color="#6EE7B7")
            else:
                self.cam_placeholder.place(relx=0.5, rely=0.5, anchor="center")
                if self._cam_detached and self._docker.is_valid(self._cam_hwnd):
                    self.lbl_cam_ph.configure(text="Camera Vision AI đang mở ở cửa sổ riêng.")
                    self.lbl_cam_ph_sub.configure(text="Bấm Ghép lại để đưa cửa sổ Camera AI trở về tab này.")
                    self.btn_cam_ph_primary.configure(text="Ghép lại vào đây")
                    self.btn_cam_detach.configure(text="Ghép lại", state="normal")
                    self.lbl_cam_tab_status.configure(text="Camera AI • Cửa sổ riêng", text_color="#93C5FD")
                elif cam_up:
                    self.lbl_cam_ph.configure(text="Đang khởi tạo cửa sổ Camera Vision AI…")
                    self.lbl_cam_ph_sub.configure(text="Cửa sổ AI sẽ tự động ghép vào đây sau vài giây.")
                    self.btn_cam_ph_primary.configure(text="Thử ghép lại")
                    self.btn_cam_detach.configure(text="Tách cửa sổ", state="disabled")
                    self.lbl_cam_tab_status.configure(text="Camera Vision AI • Đang mở…", text_color="#FDE047")
                else:
                    self.lbl_cam_ph.configure(text="Camera Vision AI đang tắt.")
                    self.lbl_cam_ph_sub.configure(text="Bấm Bật Camera AI để khởi chạy và ghép trực tiếp vào cửa sổ này.")
                    self.btn_cam_ph_primary.configure(text="Bật Camera AI")
                    self.btn_cam_detach.configure(text="Tách cửa sổ", state="disabled")
                    self.lbl_cam_tab_status.configure(text="Camera Vision AI • Đang tắt", text_color="#94A3B8")

        def _is_web_panel_alive(self) -> bool:
            return self._web_panel_proc is not None and self._web_panel_proc.poll() is None

        def _ensure_web_panel(self, url: Optional[str] = None) -> None:
            if not self._docker.available or not self.var_embed.get():
                return
            if not WEB_PANEL_SCRIPT.is_file():
                self._web_panel_error = f"Thiếu file {WEB_PANEL_SCRIPT.name}"
                self._update_placeholders()
                return
            if self._is_web_panel_alive():
                if url and url != self._web_last_url:
                    self._navigate_web_panel(url)
                return
            self._web_panel_error = ""
            self._web_panel_hwnd = None
            self._web_panel_wf_visible = None
            target = url or self.mgr.cfg["node_local_url"]
            self._web_last_url = target
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUNBUFFERED"] = "1"
            try:
                proc = subprocess.Popen(
                    [
                        self.mgr.python_exe,
                        "-u",
                        str(WEB_PANEL_SCRIPT),
                        "--url",
                        target,
                        "--storage",
                        str(WEBVIEW_DATA_DIR),
                        "--parent-pid",
                        str(os.getpid()),
                    ],
                    cwd=str(LAUNCHER_DIR),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    env=env,
                    creationflags=_no_window_flags(),
                )
            except Exception as exc:
                self._web_panel_error = str(exc)
                self.enqueue_log(f"[LOI] [WEB] Không mở được khung WebView2: {exc}")
                self._update_placeholders()
                return
            self._web_panel_proc = proc
            threading.Thread(target=self._read_web_panel_output, args=(proc,), daemon=True).start()
            self._update_placeholders()

        def _read_web_panel_output(self, proc: subprocess.Popen) -> None:
            assert proc.stdout is not None
            try:
                for raw in iter(proc.stdout.readline, ""):
                    if not raw:
                        break
                    line = raw.rstrip("\r\n")
                    if line.startswith("HWND:"):
                        val = line.split(":", 1)[1].strip()
                        if val.isdigit():
                            self.after(0, lambda h=int(val), p=proc: self._on_web_panel_hwnd(h, p))
                    elif line.startswith("URL:"):
                        new_url = line.split(":", 1)[1].strip()
                        self.after(0, lambda u=new_url: self._on_web_panel_url(u))
                    elif line.startswith("ERR:"):
                        msg = line.split(":", 1)[1].strip()
                        self.after(0, lambda m=msg: self._on_web_panel_error(m))
                    elif line.startswith("WARN:"):
                        msg = line.split(":", 1)[1].strip()
                        self.enqueue_log(f"[CANH BAO] [WEBVIEW] {msg}")
                    elif line == "CLOSED":
                        break
                    elif line:
                        self.enqueue_log(f"[WEBVIEW] {line}")
            except Exception:
                pass
            finally:
                rc = proc.poll()
                self.after(0, lambda p=proc, code=rc: self._on_web_panel_exit(p, code))

        def _on_web_panel_hwnd(self, hwnd: int, proc: subprocess.Popen) -> None:
            if self._closing or proc is not self._web_panel_proc:
                return
            self._web_panel_hwnd = hwnd
            self.update_idletasks()
            visible = self._active_tab == "Web App" and not self._web_panel_detached
            if not self._web_panel_detached:
                # Keep hidden during Win32 style/owner attach so WinForms transitions Visible False -> True on "show"
                # (otherwise WebView2 keeps CoreWebView2Controller.IsVisible == False and paints black).
                self._docker.dock(hwnd, self.web_host.winfo_id(), visible=False)
                self._sync_web_panel_wf_visible(visible, force=True)
                self._schedule_sync_visibility(120)
                if visible:
                    self._start_overlay_guard()
            self._update_placeholders()

        def _on_web_panel_url(self, url: str) -> None:
            self._web_last_url = url
            if self._active_tab == "Web App" and not self._web_panel_detached and self._docker.is_docked(self._web_panel_hwnd):
                self._sync_web_panel_wf_visible(True, force=True)
                self._schedule_sync_visibility(60)
            try:
                self.ent_web_url.delete(0, "end")
                self.ent_web_url.insert(0, url)
            except Exception:
                pass

        def _on_web_panel_error(self, msg: str) -> None:
            self._web_panel_error = msg
            self.enqueue_log(f"[LOI] [WEB] WebView2: {msg}")
            self._update_placeholders()

        def _on_web_panel_exit(self, proc: subprocess.Popen, code: Optional[int] = None) -> None:
            if proc is self._web_panel_proc:
                self._web_panel_proc = None
                self._web_panel_hwnd = None
                self._web_panel_wf_visible = None
                self._web_panel_detached = False
                if not self._closing:
                    if code not in (None, 0) and not self._web_panel_error:
                        self._web_panel_error = f"Tiến trình WebView2 đã thoát bất ngờ (mã {code})."
                        self.enqueue_log(f"[LOI] [WEB] {self._web_panel_error}")
                    self._update_placeholders()

        def _sync_web_panel_wf_visible(self, visible: bool, force: bool = False) -> None:
            want = bool(visible)
            if not force and self._web_panel_wf_visible is want:
                return
            self._web_panel_wf_visible = want
            if want:
                kw: Dict[str, Any] = {"force": force}
                if not self._web_panel_detached:
                    rect = self._docker._host_screen_rect(self.web_host.winfo_id())
                    if rect is not None:
                        kw["x"], kw["y"], kw["w"], kw["h"] = rect
                self._send_web_cmd("show", **kw)
            else:
                self._send_web_cmd("hide")

        def _send_web_cmd(self, cmd: str, **kwargs: Any) -> None:
            proc = self._web_panel_proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return
            try:
                proc.stdin.write(json.dumps({"cmd": cmd, **kwargs}) + "\n")
                proc.stdin.flush()
            except Exception:
                pass

        def _navigate_web_panel(self, url: str) -> None:
            clean = url.strip()
            if not clean:
                return
            if not clean.startswith(("http://", "https://")):
                clean = "http://" + clean
            if self._is_web_panel_alive():
                self._send_web_cmd("navigate", url=clean)
            else:
                self._ensure_web_panel(clean)

        def _reload_web_panel(self) -> None:
            if self._is_web_panel_alive():
                self._send_web_cmd("reload")
            else:
                self._ensure_web_panel(self.mgr.cfg["node_local_url"])

        def _close_web_panel(self) -> None:
            proc = self._web_panel_proc
            self._web_panel_proc = None
            self._web_panel_hwnd = None
            self._web_panel_wf_visible = None
            if proc is not None and proc.poll() is None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.write(json.dumps({"cmd": "close"}) + "\n")
                        proc.stdin.flush()
                        proc.stdin.close()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=1.5)
                except Exception:
                    terminate_pid_tree(proc.pid)

        def _toggle_web_detach(self) -> None:
            if not self._docker.is_valid(self._web_panel_hwnd):
                return
            if self._web_panel_detached:
                self._web_panel_detached = False
                self._send_web_cmd("set_docked", value=True)
                show_w = (self._active_tab == "Web App")
                self._docker.dock(int(self._web_panel_hwnd), self.web_host.winfo_id(), visible=show_w)  # type: ignore[arg-type]
                self._sync_web_panel_wf_visible(show_w, force=True)
                self.after(40, self._sync_embedded_visibility)
                self.after(180, self._sync_web_geometry)
            else:
                self._web_panel_detached = True
                self._send_web_cmd("set_docked", value=False)
                self._docker.undock(self._web_panel_hwnd, rect=(90, 60, 1200, 780))
                self._sync_web_panel_wf_visible(True, force=True)
            self._update_placeholders()

        def _handle_web_placeholder_action(self) -> None:
            if self._web_panel_detached and self._docker.is_valid(self._web_panel_hwnd):
                self._toggle_web_detach()
                return
            web_up = bool(self._web_health_cache and self._web_health_cache.get("ok"))
            if web_up:
                self._web_panel_error = ""
                self._close_web_panel()
                self._ensure_web_panel(self.mgr.cfg["node_local_url"])
            else:
                def _boot() -> None:
                    if self.mgr.start_web(force_restart=False):
                        self.after(0, lambda: self._ensure_web_panel(self.mgr.cfg["node_local_url"]))
                self._run_bg(_boot)

        def _open_or_start_web_tab(self) -> None:
            if not self.var_embed.get() or not self._docker.available:
                self.mgr.open_web_local()
                return
            self._switch_tab("Web App")
            web_up = bool(self._web_health_cache and self._web_health_cache.get("ok"))
            if not web_up:
                self._handle_web_placeholder_action()
            elif not self._web_panel_detached:
                self._ensure_web_panel(self.mgr.cfg["node_local_url"])

        def _restart_web_and_reload(self) -> None:
            if self.mgr.start_web(force_restart=True) and self._is_web_panel_alive():
                self.after(200, self._reload_web_panel)

        def _on_autostart_web_ready(self) -> None:
            if self.var_embed.get() and self._docker.available:
                self._switch_tab("Web App")
                self._ensure_web_panel(self.mgr.cfg["node_local_url"])
            else:
                self.mgr.open_web_local()

        def _on_cam_hwnd(self, hwnd: int) -> None:
            self.after(0, lambda: self._dock_camera(hwnd))

        def _dock_camera(self, hwnd: int) -> None:
            if self._closing or not self._docker.is_valid(hwnd):
                return
            self._cam_hwnd = hwnd
            if self.var_embed.get() and not self._cam_detached:
                self.update_idletasks()
                self._docker.dock(hwnd, self.cam_host.winfo_id(), visible=(self._active_tab == "Camera AI"))
                self._schedule_sync_visibility(80)
                if self._active_tab == "Camera AI":
                    self._start_overlay_guard()
            self._update_placeholders()

        def _try_attach_existing_camera(self) -> None:
            if self._cam_detached or self._docker.is_valid(self._cam_hwnd):
                return
            now = time.time()
            if now - self._last_cam_attach_try < 1.5:
                return
            self._last_cam_attach_try = now
            pids: List[int] = []
            if self.mgr.is_cam_process_alive() and self.mgr.cam_proc is not None:
                pids.append(self.mgr.cam_proc.pid)
            for pid in list(self._cam_external_pids):
                if pid not in pids:
                    pids.append(pid)
            for pid in pids:
                hwnd = self._docker.find_hwnd_by_pid(pid, "AI Vision")
                if hwnd:
                    self._dock_camera(hwnd)
                    return

        def _start_camera_managed(self, clean_restart: bool = False) -> None:
            if clean_restart:
                self._cam_hwnd = None
                self._cam_detached = False
            embed = bool(self.var_embed.get()) and self._docker.available and not self._cam_detached
            self.mgr.start_camera(
                auto_connect=bool(self.var_auto_cam.get()),
                clean_restart=clean_restart,
                embedded=embed,
                on_hwnd=self._on_cam_hwnd if embed else None,
            )

        def _stop_camera_managed(self) -> None:
            self._cam_hwnd = None
            self._cam_detached = False
            self.mgr.stop_camera(disarm_watchdog=True)
            self.after(0, self._update_placeholders)

        def _toggle_cam_detach(self) -> None:
            if not self._docker.is_valid(self._cam_hwnd):
                self._try_attach_existing_camera()
                return
            if self._cam_detached:
                self._cam_detached = False
                self._docker.dock(int(self._cam_hwnd), self.cam_host.winfo_id(), visible=(self._active_tab == "Camera AI"))  # type: ignore[arg-type]
                self.after(50, self._sync_embedded_visibility)
            else:
                self._cam_detached = True
                self._docker.undock(self._cam_hwnd, rect=(60, 40, 1280, 800))
            self._update_placeholders()

        def _handle_cam_placeholder_action(self) -> None:
            if self._cam_detached and self._docker.is_valid(self._cam_hwnd):
                self._toggle_cam_detach()
                return
            cam_up = self.mgr.is_cam_process_alive() or self._cam_pid_alive_external
            if cam_up:
                self._try_attach_existing_camera()
            else:
                self._run_bg(lambda: self._start_camera_managed(clean_restart=False))

        def _open_or_start_cam_tab(self) -> None:
            self._switch_tab("Camera AI")
            cam_up = self.mgr.is_cam_process_alive() or self._cam_pid_alive_external
            if not cam_up:
                self._run_bg(lambda: self._start_camera_managed(clean_restart=False))

        def _configure_log_tags(self) -> None:
            try:
                tb = self.txt_logs._textbox
                tb.tag_config("error", foreground="#FCA5A5")
                tb.tag_config("warn", foreground="#FDE047")
                tb.tag_config("ok", foreground="#6EE7B7")
                tb.tag_config("hub", foreground="#7DD3FC")
                tb.tag_config("cam", foreground="#C4B5FD")
                tb.tag_config("esp", foreground="#FDBA74")
                tb.tag_config("sys", foreground="#CBD5E1")
            except Exception:
                pass

        def _create_service_row(
            self,
            parent: Any,
            title: str,
            detail: str,
            buttons: List[Tuple[str, str, Any]],
            return_buttons: bool = False,
        ) -> Any:
            row = ctk.CTkFrame(
                parent, fg_color="#111827", corner_radius=10, border_width=1, border_color="#1F2937"
            )
            row.pack(fill="x", pady=(0, 7))

            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="both", expand=True, padx=12, pady=8)

            top = ctk.CTkFrame(info, fg_color="transparent")
            top.pack(fill="x")
            ctk.CTkLabel(
                top,
                text=title,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color="#F1F5F9",
            ).pack(side="left")

            badge = ctk.CTkLabel(
                top,
                text="DỪNG",
                font=ctk.CTkFont(size=10, weight="bold"),
                fg_color="#1E293B",
                text_color="#94A3B8",
                corner_radius=6,
                padx=7,
                pady=2,
            )
            badge.pack(side="left", padx=(8, 0))

            lbl_detail = ctk.CTkLabel(
                info,
                text=detail,
                font=ctk.CTkFont(size=11),
                text_color="#94A3B8",
                anchor="w",
            )
            lbl_detail.pack(fill="x", pady=(2, 0))

            btns = ctk.CTkFrame(row, fg_color="transparent")
            btns.pack(side="right", padx=10, pady=8)
            created_btns = []
            for label, color, cmd in buttons:
                w = 66 if len(label) <= 5 else (88 if len(label) <= 10 else 102)
                b = ctk.CTkButton(
                    btns,
                    text=label,
                    width=w,
                    height=28,
                    font=ctk.CTkFont(size=11, weight="bold"),
                    fg_color=color,
                    hover_color="#475569",
                    corner_radius=7,
                    command=cmd,
                )
                b.pack(side="left", padx=(5, 0))
                created_btns.append(b)
            if return_buttons:
                return badge, lbl_detail, created_btns
            return badge, lbl_detail

        # PREFS & ACTIONS
        def _persist_prefs(self) -> None:
            self.prefs["open_web"] = bool(self.var_open_web.get())
            self.prefs["auto_cam"] = bool(self.var_auto_cam.get())
            self.prefs["watchdog_enabled"] = bool(self.var_watchdog.get())
            self.prefs["stop_on_close"] = bool(self.var_stop_on_close.get())
            self.prefs["embed_windows"] = bool(self.var_embed.get())
            self.prefs["log_filter"] = self._active_log_filter
            save_launcher_prefs(self.prefs)

        def _copy_lan_url(self) -> None:
            self.mgr.refresh_network_config(announce_change=False)
            url = self.mgr.cfg["lan_web_url"]
            try:
                self.clipboard_clear()
                self.clipboard_append(url)
                self.enqueue_log(f"[WEB] Đã sao chép link LAN: {url} (mở trực tiếp trên điện thoại cùng Wi-Fi)")
            except Exception as exc:
                self.enqueue_log(f"[LOI] Không sao chép được clipboard: {exc}")

        def _open_log_file(self) -> None:
            try:
                LOG_DIR.mkdir(parents=True, exist_ok=True)
                if not LOG_FILE.is_file():
                    LOG_FILE.write_text("", encoding="utf-8")
                if sys.platform == "win32":
                    os.startfile(str(LOG_FILE))  # type: ignore[attr-defined]
                else:
                    webbrowser.open(LOG_FILE.as_uri())
            except Exception as exc:
                self.enqueue_log(f"[LOI] Không mở được file log: {exc}")

        def _handle_refresh_network(self) -> None:
            def _worker() -> None:
                self.mgr.refresh_network_config(announce_change=False)
                self._com_ports_cache = detect_esp_com_ports()
                self._wifi_cfg_cache = read_board_wifi_config()
                com_str = ", ".join(p["port"] for p in self._com_ports_cache) or "không cắm USB"
                self.enqueue_log(
                    f"[SYS] Đã làm mới mạng & phần cứng: PC LAN {self.mgr.cfg['lan_ip']} "
                    f"| Web LAN: {self.mgr.cfg['lan_web_url']} | USB ESP32: {com_str}"
                )
            self._run_bg(_worker)

        def _handle_create_shortcut(self) -> None:
            def _worker() -> None:
                ok, msg = create_desktop_shortcut()
                if ok:
                    self.enqueue_log(f"[SYS] Đã tạo lối tắt Desktop: {msg}")
                else:
                    self.enqueue_log(f"[LOI] Không tạo được lối tắt Desktop: {msg}")
            self._run_bg(_worker)

        def _handle_preflight_check(self) -> None:
            def _worker() -> None:
                self.enqueue_log("──────────────── TỰ KIỂM TRA HỆ THỐNG SEPCS ────────────────")
                rep = run_preflight_check()
                missing_libs = [k for k, ok in rep["libraries"].items() if not ok]
                lib_msg = "Đầy đủ (cv2, onnxruntime, PIL, ctk, numpy)" if not missing_libs else f"Thiếu: {', '.join(missing_libs)}"
                self.enqueue_log(f"[CHECK] Python & Thư viện : {lib_msg}")
                web = rep.get("web") or {}
                self.enqueue_log(
                    f"[CHECK] Node Web Server   : {'ONLINE' if web.get('online') else 'OFFLINE'} (:{web.get('port', 3001)}) | "
                    f"dist={'OK' if web.get('distBuilt') else 'CHƯA BUILD'} | "
                    f"MQTT={'OK' if web.get('mqttConnected') else 'CHỜ'} | "
                    f"DB={'OK' if web.get('databaseConfigured') else 'CHƯA'}"
                )
                hub = rep["hub"]
                self.enqueue_log(
                    f"[CHECK] Local Hub & Web   : Hub={'ONLINE' if hub['online'] else 'OFFLINE'} | "
                    f"Web Local={'200 OK' if hub['localWebReady'] else 'CHƯA BẬT'} | "
                    f"EMQX={'OK' if hub['emqxConnected'] else 'CHỜ'} | "
                    f"Supabase={'OK' if hub['supabaseConfigured'] else 'TẮT'} ({hub['dbSavedBatches']} gói)"
                )
                net = rep["network"]
                emqx_ms = f"{net['emqxTcpMs']}ms" if net["emqxTcpMs"] is not None else "không kết nối"
                self.enqueue_log(
                    f"[CHECK] Mạng LAN & Cloud  : PC IP={net['lanIp']} | EMQX TLS :8883 ({emqx_ms})"
                )
                cam = rep["camera"]
                rtsp_txt = f"OK ({cam['rtspLatencyMs']}ms)" if cam["rtspReachable"] else "KHÔNG THÔNG (kiểm tra Wi-Fi/IP camera)"
                self.enqueue_log(
                    f"[CHECK] Camera EZVIZ      : [{cam['profile']}] {cam['ip']}:{cam['rtspPort']} -> RTSP {rtsp_txt} | PIDs={cam['pids']}"
                )
                esp = rep["esp32"]
                m8266 = rep.get("esp8266Master") or {}
                ports = ", ".join(f"{p['port']} ({p['name']})" for p in esp["usbComPorts"]) or "Không cắm USB"
                cli_txt = "Sẵn sàng" if esp["arduinoCli"] else "Chưa tìm thấy"
                self.enqueue_log(
                    f"[CHECK] ESP32 Slave       : Live={'ONLINE' if esp['espFresh'] else 'CHỜ'} "
                    f"(LAN={esp['espLanIp'] or '—'}) | {board_wifi_label({'WIFI_HOTSPOT_SSID': esp.get('wifiHotspotSsid', '')}, None, str(esp['espLanIp'] or ''))}"
                )
                self.enqueue_log(
                    f"[CHECK] ESP8266 Master    : Live={'ONLINE' if m8266.get('online') else 'CHỜ'} "
                    f"(IP={m8266.get('masterIp') or '—'}, CH={m8266.get('channel') or '—'}, OLED={m8266.get('display') or 'NONE'})"
                )
                self.enqueue_log(f"[CHECK] Nạp USB ESP       : Cổng COM=[{ports}] | Arduino CLI={cli_txt}")
                self.enqueue_log("──────────────────────────────────────────────────────────────")
            self._run_bg(_worker)

        def _handle_flash_esp32(self, port: Optional[str] = None) -> None:
            if self.mgr.flashing_esp:
                return
            self._run_bg(lambda: self.mgr.flash_esp32(port=port))

        def _handle_flash_esp8266(self, port: Optional[str] = None) -> None:
            if self.mgr.flashing_esp:
                return
            self._run_bg(lambda: self.mgr.flash_esp8266(port=port))

        # WI-FI ESP32 MODAL
        def _open_wifi_modal(self) -> None:
            if self._wifi_dialog is not None:
                try:
                    if self._wifi_dialog.winfo_exists():
                        self._wifi_dialog.focus_force()
                        return
                except Exception:
                    self._wifi_dialog = None

            py = self.mgr.python_exe
            profiles = wifi_form_load(py)
            ports = detect_esp_com_ports()
            self._com_ports_cache = ports

            win = ctk.CTkToplevel(self)
            win.title("Cấu hình Wi-Fi đồng bộ (ESP32 Slave + ESP8266 Master)")
            win.geometry("680x500")
            win.resizable(False, False)
            win.configure(fg_color="#0F172A")
            win.transient(self)
            win.grab_set()
            if ICON_FILE.is_file():
                try:
                    win.after(150, lambda: win.iconbitmap(str(ICON_FILE)))
                except Exception:
                    pass
            self._wifi_dialog = win

            ctk.CTkLabel(
                win,
                text="CẤU HÌNH WI-FI (ESP32 & ESP8266) — 5 MẠNG",
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                text_color="#F8FAFC",
            ).pack(anchor="w", padx=18, pady=(14, 2))
            ctk.CTkLabel(
                win,
                text=("Lưu vào 1 file nguồn rồi sinh Secrets.h cho CẢ 2 mạch. Hotspot (ô 4) được ưu tiên khi quét thấy.\n"
                      "Mạng mở: để trống mật khẩu. Sau khi lưu cần biên dịch + nạp lại mạch."),
                font=ctk.CTkFont(size=11),
                text_color="#94A3B8",
                justify="left",
            ).pack(anchor="w", padx=18, pady=(0, 8))

            form = ctk.CTkFrame(win, fg_color="#111827", corner_radius=10, border_width=1, border_color="#1F2937")
            form.pack(fill="x", padx=16, pady=(0, 8))
            hdr = ctk.CTkFrame(form, fg_color="transparent")
            hdr.pack(fill="x", padx=12, pady=(8, 0))
            for txt, w in (("Mạng", 150), ("Tên Wi-Fi (SSID)", 210), ("Mật khẩu", 200)):
                ctk.CTkLabel(hdr, text=txt, width=w, anchor="w", font=ctk.CTkFont(size=11, weight="bold"),
                             text_color="#64748B").pack(side="left", padx=(0, 6))

            rows: List[Dict[str, Any]] = []
            by_slot = {int(p.get("slot", -1)): p for p in profiles}
            for i, label in enumerate(WIFI_SLOT_LABELS):
                p = by_slot.get(i, {})
                r = ctk.CTkFrame(form, fg_color="transparent")
                r.pack(fill="x", padx=12, pady=4)
                ctk.CTkLabel(r, text=label, width=150, anchor="w", font=ctk.CTkFont(size=12),
                             text_color="#FDE047" if i == 4 else "#CBD5E1").pack(side="left", padx=(0, 6))
                e_ssid = ctk.CTkEntry(r, width=210, height=30)
                e_ssid.insert(0, str(p.get("ssid", "")))
                e_ssid.pack(side="left", padx=(0, 6))
                e_pass = ctk.CTkEntry(r, width=200, height=30, show="*", placeholder_text="để trống = mạng mở")
                if p.get("password"):
                    e_pass.insert(0, str(p.get("password")))
                e_pass.pack(side="left")
                rows.append({"slot": i, "ssid": e_ssid, "pass": e_pass, "from_windows": False})

            opt = ctk.CTkFrame(form, fg_color="transparent")
            opt.pack(fill="x", padx=12, pady=(2, 10))
            var_show_pw = ctk.BooleanVar(value=False)

            def _toggle_pw() -> None:
                for row in rows:
                    if not row["from_windows"]:
                        row["pass"].configure(show="" if var_show_pw.get() else "*")

            ctk.CTkCheckBox(opt, text="Hiện mật khẩu", variable=var_show_pw, command=_toggle_pw,
                            font=ctk.CTkFont(size=11), checkbox_width=16, checkbox_height=16).pack(side="left")

            lbl_msg = ctk.CTkLabel(win, text="", font=ctk.CTkFont(size=11), text_color="#94A3B8",
                                   justify="left", anchor="w", wraplength=600)

            def _set_msg(text: str, color: str = "#94A3B8") -> None:
                try:
                    lbl_msg.configure(text=text, text_color=color)
                except Exception:
                    pass

            def _fill_from_hotspot() -> None:
                _set_msg("Đang đọc hotspot Windows...", "#93C5FD")

                def _work() -> None:
                    info = wifi_hotspot_info(py)

                    def _apply() -> None:
                        if not info.get("available"):
                            _set_msg("Không đọc được hotspot Windows (máy chưa có Internet để chia sẻ?).", "#FCA5A5")
                            return
                        row = rows[4]
                        row["ssid"].delete(0, "end")
                        row["ssid"].insert(0, str(info.get("ssid", "")))
                        row["pass"].delete(0, "end")
                        row["pass"].configure(show="", placeholder_text="(lấy từ Windows khi lưu)", state="disabled")
                        row["from_windows"] = True
                        band = str(info.get("band", ""))
                        warn = "" if ("TwoPointFour" in band or band == "Auto") else f"  ⚠ Băng tần {band}: ESP chỉ dùng 2.4 GHz!"
                        _set_msg(f"Hotspot Windows: '{info.get('ssid')}' · {info.get('state')} · {band}. "
                                 f"Mật khẩu sẽ được lấy trực tiếp từ Windows khi bấm Lưu.{warn}",
                                 "#6EE7B7" if not warn else "#FDE047")
                    win.after(0, _apply)
                self._run_bg(_work)

            def _collect() -> List[Dict[str, Any]]:
                out = []
                for row in rows:
                    item = {"slot": row["slot"], "ssid": row["ssid"].get().strip(), "password": "" if row["from_windows"] else row["pass"].get()}
                    if row["from_windows"]:
                        item["password_from_windows"] = True
                    out.append(item)
                return out

            def _save(flash_target: Optional[str] = None) -> None:
                res = wifi_form_save(py, _collect())
                if not res.get("ok"):
                    _set_msg("Chưa lưu:\n- " + "\n- ".join(res.get("errors", ["lỗi không rõ"])), "#FCA5A5")
                    return
                self._wifi_cfg_cache = read_board_wifi_config()
                changed = res.get("changed", {})
                n_changed = sum(len(v) for v in changed.values())
                names = [str(r["ssid"].get().strip()) for r in rows if r["ssid"].get().strip()]
                msg = (f"Đã lưu {len(names)} mạng vào Secrets.h của ESP32 + ESP8266 ({n_changed} giá trị thay đổi)."
                       if n_changed else "Không có thay đổi - firmware đã đúng cấu hình này.")
                self.enqueue_log(f"[WIFI] {msg} Mạng: {', '.join(names)}")
                if flash_target == "esp32":
                    win.destroy()
                    self._wifi_dialog = None
                    self._handle_flash_esp32(port=None)
                elif flash_target == "esp8266":
                    win.destroy()
                    self._wifi_dialog = None
                    self._handle_flash_esp8266(port=None)
                else:
                    _set_msg(msg + (" Nhớ biên dịch + nạp lại 2 mạch." if n_changed else ""), "#6EE7B7")

            def _check() -> None:
                _set_msg("Đang kiểm tra 2 mạch, hotspot, bản dựng...", "#93C5FD")

                def _work() -> None:
                    ok, lines = wifi_check(py)
                    win.after(0, lambda: _set_msg("\n".join(lines) or ("OK" if ok else "Có lỗi"), "#6EE7B7" if ok else "#FDE047"))
                self._run_bg(_work)

            ctk.CTkButton(opt, text="Lấy từ hotspot Windows", height=28, width=170, fg_color="#0F766E",
                          hover_color="#115E59", font=ctk.CTkFont(size=11, weight="bold"),
                          command=_fill_from_hotspot).pack(side="right")

            port_names = [f"{p['port']} ({p['name'][:22]})" for p in ports]
            ctk.CTkLabel(
                win,
                text=(f"Cổng USB phát hiện: {', '.join(port_names)}" if port_names
                      else "Chưa thấy ESP32/ESP8266 qua cáp USB (vẫn lưu được cấu hình cho 2 mạch)."),
                font=ctk.CTkFont(size=11),
                text_color="#6EE7B7" if port_names else "#FDE047",
            ).pack(anchor="w", padx=18, pady=(0, 4))
            lbl_msg.pack(anchor="w", padx=18, pady=(0, 8))

            btn_bar = ctk.CTkFrame(win, fg_color="transparent")
            btn_bar.pack(side="bottom", fill="x", padx=16, pady=(2, 12))
            # "Dong" dat truoc (ben phai) de luon du cho, khong bi 4 nut gian rong day ra ngoai
            ctk.CTkButton(btn_bar, text="Đóng", width=64, height=34, fg_color="#334155", hover_color="#475569",
                          command=win.destroy).pack(side="right")
            for text, color, hover, cmd in (
                ("Lưu 2 mạch", "#2563EB", "#1D4ED8", lambda: _save(None)),
                ("Kiểm tra", "#475569", "#334155", _check),
                ("Lưu & Nạp ESP32", "#B45309", "#92400E", lambda: _save("esp32")),
                ("Lưu & Nạp 8266", "#9A3412", "#7C2D12", lambda: _save("esp8266")),
            ):
                ctk.CTkButton(btn_bar, text=text, height=34, fg_color=color, hover_color=hover,
                              font=ctk.CTkFont(size=12, weight="bold"), command=cmd).pack(side="left", fill="x", expand=True, padx=(0, 5))

        # LOGGING
        def enqueue_log(self, msg: str) -> None:
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            full = f"[{ts}] {msg}"
            self._log_writer.write_line(full)
            self._log_queue.put(full)

        def _matches_filter(self, group: str, tag: str) -> bool:
            flt = self._active_log_filter
            if flt == "Tất cả":
                return True
            if flt == "LỖI":
                return tag in ("error", "warn")
            return group == flt

        def _append_log_entry(self, line: str, tag: str) -> None:
            try:
                self.txt_logs._textbox.insert("end", line + "\n", (tag,))
            except Exception:
                self.txt_logs.insert("end", line + "\n")

        def _drain_logs(self) -> None:
            if self._closing:
                return
            batch: List[str] = []
            while True:
                try:
                    batch.append(self._log_queue.get_nowait())
                except queue.Empty:
                    break
            if batch:
                to_show: List[Tuple[str, str]] = []
                for line in batch:
                    tag, group = _classify_log_line(line)
                    self._log_history.append((line, tag, group))
                    if self._matches_filter(group, tag):
                        to_show.append((line, tag))
                if to_show:
                    self.txt_logs.configure(state="normal")
                    for line, tag in to_show:
                        self._append_log_entry(line, tag)
                    try:
                        line_count = int(self.txt_logs.index("end-1c").split(".")[0])
                        if line_count > 800:
                            self.txt_logs.delete("1.0", f"{line_count - 650}.0")
                    except Exception:
                        pass
                    self.txt_logs.see("end")
                    self.txt_logs.configure(state="disabled")
            self.after(140, self._drain_logs)

        def _on_filter_change(self, value: str) -> None:
            self._active_log_filter = value
            self._persist_prefs()
            self.txt_logs.configure(state="normal")
            self.txt_logs.delete("1.0", "end")
            for line, tag, group in self._log_history:
                if self._matches_filter(group, tag):
                    self._append_log_entry(line, tag)
            self.txt_logs.see("end")
            self.txt_logs.configure(state="disabled")

        def _clear_logs(self) -> None:
            self._log_history.clear()
            self.txt_logs.configure(state="normal")
            self.txt_logs.delete("1.0", "end")
            self.txt_logs.configure(state="disabled")

        # BACKGROUND RUNNERS
        def _run_bg(self, fn: Callable[[], Any]) -> None:
            threading.Thread(target=fn, daemon=True).start()

        def _handle_start_all(self) -> None:
            if self.mgr.starting_all:
                return
            open_web = bool(self.var_open_web.get())
            auto_cam = bool(self.var_auto_cam.get())
            embed = bool(self.var_embed.get()) and self._docker.available
            self._run_bg(
                lambda: self.mgr.start_all(
                    open_browser=open_web,
                    auto_connect_cam=auto_cam,
                    embedded_cam=embed,
                    on_cam_hwnd=self._on_cam_hwnd if embed else None,
                    on_web_ready=lambda: self.after(0, self._on_autostart_web_ready),
                )
            )

        def _handle_stop_all(self) -> None:
            if self.mgr.stopping_all:
                return
            self._cam_hwnd = None
            self._cam_detached = False
            self._close_web_panel()
            self._run_bg(self.mgr.stop_all)

        # LIVE POLLING & TELEMETRY
        def _poll_status_loop(self) -> None:
            while not self._closing:
                now = time.time()
                if now - self._last_net_refresh >= 8.0:
                    self._last_net_refresh = now
                    self.mgr.refresh_network_config(announce_change=True)
                if now - self._last_com_refresh >= 6.0 and not self.mgr.flashing_esp:
                    self._last_com_refresh = now
                    self._com_ports_cache = detect_esp_com_ports()
                if now - self._last_hotspot_refresh >= 30.0:
                    self._last_hotspot_refresh = now

                    def _hs_worker() -> None:
                        self._hotspot_cache = wifi_hotspot_info(self.mgr.python_exe)
                    threading.Thread(target=_hs_worker, daemon=True).start()

                web_health = query_json_url(self.mgr.cfg["node_health_url"], timeout=0.9)
                health = query_json_url(self.mgr.cfg["health_url"], timeout=0.9)
                fused = query_json_url(self.mgr.cfg["fused_url"], timeout=0.9) if (health and health.get("ok")) else None

                cam_ext_pids: List[int] = []
                if not self.mgr.is_cam_process_alive():
                    cam_ext_pids = find_running_python_pids("app.py")
                cam_ext = bool(cam_ext_pids)

                self._web_health_cache = web_health
                self._health_cache = health
                self._fused_cache = fused
                self._cam_external_pids = cam_ext_pids
                self._cam_pid_alive_external = cam_ext

                web_up = bool(web_health and web_health.get("ok"))
                hub_up = bool(health and health.get("ok"))
                cam_up = self.mgr.is_cam_process_alive() or cam_ext
                try:
                    embed = bool(self.var_embed.get()) and self._docker.available
                    self.mgr.watchdog_tick(
                        enabled=bool(self.var_watchdog.get()),
                        web_up=web_up,
                        hub_up=hub_up,
                        cam_up=cam_up,
                        auto_connect_cam=bool(self.var_auto_cam.get()),
                        embedded_cam=embed,
                        on_cam_hwnd=self._on_cam_hwnd if embed else None,
                    )
                except Exception:
                    pass

                time.sleep(2.0)

        def _refresh_telemetry_bar(self, hub_up: bool, health: Optional[Dict[str, Any]]) -> None:
            esp_lwt = str((health or {}).get("espLwt") or "").lower()
            esp_fresh = bool(hub_up and health and health.get("espFresh") and esp_lwt != "offline")
            fused = self._fused_cache or {}
            esp = fused.get("esp") if isinstance(fused.get("esp"), dict) else {}

            if not esp_fresh or not esp:
                self.lbl_telem_source.configure(
                    text="Chưa nối ESP32 (cảm biến ở trạng thái chờ)",
                    text_color="#94A3B8",
                )
                for sid, (tile, lbl_id, lbl_sub) in self.slot_widgets.items():
                    tile.configure(fg_color="#111827", border_color="#1F2937")
                    lbl_id.configure(text=f"{sid} • CHƯA NỐI", text_color="#64748B")
                    lbl_sub.configure(text="-- °C  |  -- cm", text_color="#475569")
                self.lbl_env_line1.configure(text="Nhiệt --°C   •   Gas --%   •   Quạt --%", text_color="#64748B")
                self.lbl_env_line2.configure(text="Barie: --   •   Relay: --   •   Mức: --", text_color="#475569")
                return

            prio = str(esp.get("priorityLevel") or health.get("priorityLevel") or "P5")
            state = str(esp.get("state") or "NORMAL")
            parked = int(esp.get("parked_count") or 0)
            src_color = "#FCA5A5" if prio == "P0" else ("#FDE047" if prio in ("P1", "P2") else "#6EE7B7")
            self.lbl_telem_source.configure(
                text=f"TRỰC TIẾP ESP32  •  {parked}/4 xe  •  {state} ({prio})",
                text_color=src_color,
            )

            slots_by_id = {
                str(s.get("id") or ""): s
                for s in (esp.get("slots") or [])
                if isinstance(s, dict)
            }
            for sid, (tile, lbl_id, lbl_sub) in self.slot_widgets.items():
                s = slots_by_id.get(sid) or {}
                st = str(s.get("status") or "EMPTY").upper()
                align_blk = bool(s.get("alignBlocked"))
                occ_blk = bool(s.get("occludedBlocked"))
                temp_c = s.get("tempC")
                temp_ok = s.get("tempOk", True)
                dist_cm = s.get("distCm")
                ultra_ok = s.get("ultraOk", True)
                ultra_oor = bool(s.get("ultraOor", False))
                sens_fault = (temp_ok is False) or (ultra_ok is False) or (dist_cm is None) or (temp_c is None)

                if sens_fault:
                    bg, bd, fg, tag_txt = "#450A0A", "#DC2626", "#FCA5A5", "LỖI CB!"
                elif s.get("xtalk"):
                    bg, bd, fg, tag_txt = "#431407", "#EA580C", "#FDBA74", "NHIỄU CHÉO SA"
                elif st == "CHARGING":
                    bg, bd, fg, tag_txt = "#052E16", "#16A34A", "#86EFAC", "ĐANG SẠC"
                elif align_blk or st == "MISALIGNED":
                    bg, bd, fg, tag_txt = "#451A03", "#D97706", "#FDE047", "ĐỖ LỆCH"
                elif occ_blk or st == "OCCLUDED":
                    bg, bd, fg, tag_txt = "#3B0764", "#9333EA", "#E9D5FF", "BỊ CHE"
                elif st in ("PARKED", "OCCUPIED") or s.get("occupied"):
                    bg, bd, fg, tag_txt = "#172554", "#2563EB", "#93C5FD", "CÓ XE"
                else:
                    bg, bd, fg, tag_txt = "#111827", "#1F2937", "#94A3B8", "TRỐNG"

                t_str = "T:LỖI" if (temp_ok is False) else (f"{float(temp_c):.1f}°C" if isinstance(temp_c, (int, float)) else "T:--")
                if ultra_ok is False or dist_cm is None:
                    d_str = "SA:LỖI"
                elif ultra_oor or float(dist_cm) >= 199.5:
                    d_str = ">200cm"
                else:
                    d_str = f"{float(dist_cm):.1f}cm"
                tile.configure(fg_color=bg, border_color=bd)
                lbl_id.configure(text=f"{sid} • {tag_txt}", text_color=fg)
                lbl_sub.configure(text=f"{t_str} | {d_str}", text_color="#FCA5A5" if sens_fault else "#CBD5E1")

            temp_val = esp.get("temperature")
            t_disp = f"{float(temp_val):.1f}°C" if isinstance(temp_val, (int, float)) else "--°C"
            gas_val = esp.get("gas_pct")
            g_disp = f"{int(gas_val)}%" if isinstance(gas_val, (int, float)) else "--%"
            act = esp.get("actuators") if isinstance(esp.get("actuators"), dict) else {}
            fan = act.get("fanLevel")
            f_disp = f"{int(fan)}%" if isinstance(fan, (int, float)) else "--%"
            gate = str(act.get("gate") or "--")
            relay = str(act.get("relay") or "--")

            self.lbl_env_line1.configure(
                text=f"Nhiệt {t_disp}   •   Gas {g_disp}   •   Quạt {f_disp}",
                text_color="#FCA5A5" if prio == "P0" else "#E2E8F0",
            )
            self.lbl_env_line2.configure(
                text=f"Barie: {gate}   •   Relay: {relay}   •   Mức: {prio}",
                text_color="#6EE7B7" if relay == "ON" else "#CBD5E1",
            )

        def _track_state(self, name: str, alive: bool, healthy: bool, linked: bool) -> str:
            tr = self.__dict__.setdefault("_comp_track", {}).setdefault(
                name, {"was": False, "alive_at": None, "unlinked_at": None})
            now = time.time()
            if alive and not healthy:
                tr["alive_at"] = tr["alive_at"] or now
            else:
                tr["alive_at"] = None
            if healthy and not linked:
                tr["unlinked_at"] = tr["unlinked_at"] or now
            else:
                tr["unlinked_at"] = None
            if not alive and not healthy and (self.mgr.stopping_all or name in self.mgr.user_stopped):
                tr["was"] = False   # dung chu dong -> DA TAT, khong bao mat ket noi
            st = component_state(
                alive, healthy, linked, tr["was"],
                (now - tr["alive_at"]) if tr["alive_at"] else None,
                (now - tr["unlinked_at"]) if tr["unlinked_at"] else None,
            )
            if st == STATE_RUNNING:
                tr["was"] = True
            elif st == STATE_OFF:
                tr["was"] = False
            return st

        def _set_badge(self, lbl: Any, state: str) -> None:
            bg, fg = STATE_COLORS[state]
            lbl.configure(text=state, fg_color=bg, text_color=fg)

        def _refresh_status_ui(self) -> None:
            if self._closing:
                return
            web_health = self._web_health_cache
            health = self._health_cache
            web_up = bool(web_health and web_health.get("ok"))
            hub_up = bool(health and health.get("ok"))
            cam_up = self.mgr.is_cam_process_alive() or self._cam_pid_alive_external
            if cam_up and self.var_embed.get() and not self._cam_detached and not self._docker.is_valid(self._cam_hwnd):
                self._try_attach_existing_camera()
            if not cam_up and self._cam_hwnd and not self._docker.is_valid(self._cam_hwnd):
                self._cam_hwnd = None
                self._cam_detached = False
            if web_up and not self._web_was_up and self._active_tab == "Web App" and self.var_embed.get() and not self._web_panel_detached:
                self._ensure_web_panel(self.mgr.cfg["node_local_url"])
            self._web_was_up = web_up
            self._sync_web_geometry()
            self._sync_cam_geometry()

            # Dynamic header subtitle
            self.lbl_subtitle.configure(
                text=f"Web {self.mgr.cfg['node_local_url']}  •  LAN {self.mgr.cfg['node_lan_url']}  •  Hub :{self.mgr.cfg['http_port']}  •  Edge AI ⇄ ESP32"
            )

            # Button feedback states
            if self.mgr.starting_all:
                self.btn_start_all.configure(text="ĐANG KHỞI ĐỘNG...", state="disabled")
            else:
                self.btn_start_all.configure(text="KHỞI ĐỘNG HỆ THỐNG", state="normal")

            if self.mgr.stopping_all:
                self.btn_stop_all.configure(text="ĐANG DỪNG...", state="disabled")
            else:
                self.btn_stop_all.configure(text="DỪNG TẤT CẢ", state="normal")

            if self.mgr.flashing_esp:
                self.btn_flash_esp.configure(text="Đang nạp...", state="disabled")
                self.btn_flash_8266.configure(text="Đang nạp...", state="disabled")
            else:
                self.btn_flash_esp.configure(text="Nạp ESP32", state="normal")
                self.btn_flash_8266.configure(text="Nạp 8266", state="normal")

            # Live 4-slot telemetry strip
            self._refresh_telemetry_bar(hub_up, health)

            # 1. Node Web Server
            mqtt_ok = bool(web_health and web_health.get("mqttConnected"))
            web_state = self._track_state("web", self.mgr.is_web_process_alive() or web_up, web_up, mqtt_ok)
            self._set_badge(self.lbl_web_status, web_state)
            if web_up and web_health:
                mqtt_s = "MQTT OK" if mqtt_ok else "MQTT đang kết nối"
                db_s = "DB OK" if web_health.get("databaseConfigured") else "DB chưa cấu hình"
                ack_s = "lưu ACK" if web_health.get("reconciliationEnabled") else "không lưu ACK"
                self.lbl_web_detail.configure(
                    text=f"{self.mgr.cfg['node_local_url']}  •  LAN: {self.mgr.cfg['node_lan_url']}  •  {mqtt_s}  •  {db_s}  •  {ack_s}"
                )
            elif web_state == STATE_INIT:
                self.lbl_web_detail.configure(text="Tiến trình Node đã bật, đang chờ trả lời /api/health...")
            elif web_state == STATE_LOST:
                self.lbl_web_detail.configure(text=f"Web không trả lời /api/health ({self.mgr.cfg['node_local_url']}) — kiểm tra log [WEB]")
            else:
                self.lbl_web_detail.configure(
                    text=f"Web Node ({self.mgr.cfg['node_local_url']}) chưa bật — bấm KHỞI ĐỘNG HỆ THỐNG"
                )

            # 2. Python Local Hub
            emqx_ok = bool(hub_up and health.get("emqxConnected"))
            hub_state = self._track_state("hub", self.mgr.is_hub_process_alive() or hub_up, hub_up, emqx_ok)
            self._set_badge(self.lbl_hub_status, hub_state)
            if hub_up:
                emqx_str = "EMQX OK" if emqx_ok else "EMQX đang kết nối"
                db_n = int(health.get("dbSavedBatches", 0) or 0)
                prio = health.get("priorityLevel", "P5")
                self.lbl_hub_detail.configure(
                    text=f"API: {self.mgr.cfg['hub_local_url']}  •  {emqx_str}  •  Đã lưu DB: {db_n} gói  •  Mức: {prio}"
                )
            elif hub_state == STATE_INIT:
                self.lbl_hub_detail.configure(text="Tiến trình Hub đã bật, đang chờ trả lời health...")
            elif hub_state == STATE_LOST:
                self.lbl_hub_detail.configure(text=f"Hub không trả lời ({self.mgr.cfg['hub_local_url']}) — kiểm tra log [HUB]")
            else:
                self.lbl_hub_detail.configure(
                    text=f"Python Hub ({self.mgr.cfg['hub_local_url']}) chưa bật — bấm KHỞI ĐỘNG HỆ THỐNG"
                )

            # 3. Camera Vision AI: tien trinh song + Hub nhan du lieu camera < 12 s
            prof = self.mgr.cam_cfg.get("profile") or "Mặc định"
            cam_ip = self.mgr.cam_cfg.get("camera_ip") or "chưa đặt IP"
            cam_synced = bool(hub_up and health.get("cameraFresh"))
            cam_state = self._track_state("cam", cam_up, cam_up, cam_synced)
            self._set_badge(self.lbl_cam_status, cam_state)
            if cam_state == STATE_RUNNING:
                occ = " • Camera bị che" if health.get("camOccluded") else ""
                cam_txt = f"Đang gửi dữ liệu nhận diện về Hub{occ}"
            elif cam_state == STATE_CONNECTING:
                cam_txt = "Ứng dụng đang chạy, chờ luồng camera / dữ liệu về Hub" if hub_up else "Ứng dụng đang chạy, Hub chưa bật"
            elif cam_state == STATE_LOST:
                cam_txt = "Không còn dữ liệu camera > 20 s (mất luồng RTSP hoặc ứng dụng treo)" if cam_up else "Ứng dụng Camera AI đã thoát"
            else:
                cam_txt = "Chưa mở ứng dụng Camera Vision AI (camera_vision/app.py)"
            self.lbl_cam_detail.configure(text=f"[{prof} • {cam_ip}]  •  {cam_txt}")

            # 4. ESP32 + ESP8266 (theo doi qua Hub)
            com_tag = (
                "USB: " + "+".join(p["port"] for p in self._com_ports_cache[:2])
                if self._com_ports_cache
                else "USB: chưa cắm"
            )
            edge = (health or {}).get("edgeHandshake") or {}
            m8266 = (health or {}).get("esp8266Master") or {}
            esp_lwt = str((health or {}).get("espLwt") or "").lower()
            esp_fresh = bool(hub_up and health.get("espFresh") and esp_lwt != "offline")
            m_online = bool(m8266.get("online"))
            esp_state = self._track_state("esp", hub_up, esp_fresh, m_online)
            self._set_badge(self.lbl_esp_status, esp_state)
            wifi_txt = board_wifi_label(self._wifi_cfg_cache, self._hotspot_cache, str(edge.get("espLanIp") or ""))
            esp_ip = edge.get("espLanIp") or "đang dò trong LAN"
            rtt = edge.get("lastRttMs")
            rtt_txt = f"{rtt:.1f} ms" if isinstance(rtt, (int, float)) else "—"
            m_ip = str(m8266.get("masterIp") or "")
            if esp_fresh:
                link = "Edge" if edge.get("edgePaired") else "LAN"
                m_tag = f"ESP8266 {m_ip or 'OK'}" if m_online else "ESP8266: đang kết nối"
                self.lbl_esp_detail.configure(text=f"ESP32 {esp_ip} ({link} {rtt_txt}) ⇄ {m_tag} • {com_tag}")
            elif not hub_up:
                self.lbl_esp_detail.configure(text=f"Cần Hub chạy để theo dõi ESP • {wifi_txt} • {com_tag}")
            elif esp_lwt == "offline":
                self.lbl_esp_detail.configure(text=f"ESP32 báo offline (LWT) • {wifi_txt} • {com_tag}")
            else:
                self.lbl_esp_detail.configure(text=f"Chưa nhận bản tin ESP32 trong 10 s • {wifi_txt} • {com_tag}")

            dot = {STATE_RUNNING: "OK", STATE_CONNECTING: "..", STATE_INIT: "..", STATE_LOST: "!!", STATE_OFF: "--"}
            self.lbl_nav_dots.configure(
                text=f"WEB {dot[web_state]}  •  HUB {dot[hub_state]}  •  CAM {dot[cam_state]}  •  ESP {dot[esp_state]}"
            )
            self._update_placeholders()

            # Nhan tong hop
            txt, key = overall_state([web_state, hub_state, cam_state, esp_state],
                                     starting=self.mgr.starting_all, flashing=self.mgr.flashing_esp)
            bg, fg = STATE_COLORS[key]
            self.lbl_overall.configure(text=txt, fg_color=bg, text_color=fg)

            self.after(900, self._refresh_status_ui)

        def _on_close(self, force_stop: bool = False) -> None:
            if self._closing:
                return
            self._closing = True
            self._stop_overlay_guard()
            self._persist_prefs()
            self._ipc.stop()
            self._close_web_panel()
            should_stop = force_stop or bool(self.var_stop_on_close.get())
            if not should_stop and self._cam_hwnd and not self._cam_detached and self._docker.is_valid(self._cam_hwnd):
                # Detach before destroying the parent HWND so Windows does not kill the kept Camera window.
                try:
                    self._docker.undock(self._cam_hwnd, rect=(60, 40, 1280, 800))
                except Exception:
                    pass
            if should_stop:
                try:
                    self.withdraw()
                except Exception:
                    pass
                try:
                    self.mgr.stop_all()
                except Exception:
                    pass
            try:
                self.destroy()
            except Exception:
                pass

    app = SepcsLauncherApp()
    app.mainloop()
    return 0


# 6. CLI ENTRYPOINT
def stop_all_headless() -> int:
    """Dừng sạch toàn bộ Control Center (.exe / .py) + Local Hub + Camera Vision từ dòng lệnh / STOP_SEPCS.bat."""
    if try_signal_existing_instance("QUIT", timeout=0.6):
        time.sleep(1.2)
    mgr = SepcsProcessManager(print)
    mgr.stop_all()
    for pid in find_running_python_pids("web_panel.py", include_launcher=True):
        print(f"[SYS] Đóng khung WebView2 cũ (PID {pid})...")
        terminate_pid_tree(pid)
    for pid in find_running_python_pids("sepcs_launcher.py", include_launcher=True):
        print(f"[SYS] Đóng cửa sổ Control Center cũ (PID {pid})...")
        terminate_pid_tree(pid)
    if sys.platform == "win32":
        try:
            my_pid = os.getpid()
            ps_cmd = (
                f"Get-CimInstance Win32_Process -Filter \"Name='{EXE_NAME}'\" | "
                "Select-Object ProcessId | ConvertTo-Json -Compress"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                text=True,
                errors="replace",
                timeout=5,
                creationflags=_no_window_flags(),
            ).strip()
            if out:
                data = json.loads(out)
                if isinstance(data, dict):
                    data = [data]
                for item in data:
                    pid = int(item.get("ProcessId") or 0)
                    if pid and pid != my_pid:
                        print(f"[SYS] Đóng tiến trình {EXE_NAME} cũ (PID {pid})...")
                        terminate_pid_tree(pid)
        except Exception:
            pass
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=f"SEPCS Control Center v{LAUNCHER_VERSION} (All-in-One Launcher)")
    parser.add_argument("--auto-start", action="store_true", help="Tự động khởi động toàn bộ ngay khi mở giao diện")
    parser.add_argument("--manual", action="store_true", help="Chỉ mở giao diện điều khiển, chưa tự bấm khởi động")
    parser.add_argument("--no-browser", action="store_true", help="Không tự mở tab trình duyệt Web App Local")
    parser.add_argument("--check", action="store_true", help="Chạy tự kiểm tra toàn diện hệ thống (JSON) rồi thoát")
    parser.add_argument("--stop-all", action="store_true", help="Dừng sạch toàn bộ Hub, Camera Vision và Control Center")
    parser.add_argument("--create-shortcut", action="store_true", help="Tạo lối tắt SEPCS Control Center trên Desktop")
    args = parser.parse_args()

    if args.check:
        report = run_preflight_check()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.stop_all:
        return stop_all_headless()

    if args.create_shortcut:
        ok, msg = create_desktop_shortcut()
        if ok:
            print(f"[OK] Đã tạo lối tắt Desktop: {msg}")
            return 0
        print(f"[LOI] Không tạo được lối tắt Desktop: {msg}", file=sys.stderr)
        return 1

    should_auto_start = (args.auto_start or IS_FROZEN) and not args.manual
    return run_gui(auto_start=should_auto_start, cli_no_browser=args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
