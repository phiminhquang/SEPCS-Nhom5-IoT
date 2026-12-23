"""SMART EV PARKING & CHARGING SAFETY - AI VISION MONITOR (CUSTOMTKINTER EDITION)"""

import sys
import os

import re
import copy
import json
import time
import uuid
import socket
import subprocess
import threading
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Dict, Optional
import tkinter as tk
from tkinter import messagebox

import cv2
from PIL import Image, ImageDraw, ImageTk
import numpy as np
import customtkinter as ctk

from core.ai_detector import (
    apply_ev_layout_prior,
    slots_consistent_with_anchor,
    auto_detect_parking_slots,
    get_default_slots_1080p,
    auto_detect_ev_chargers,
    get_default_ev_chargers_1080p,
    order_quad_corners,
    check_parking_scene_visible,
)
from core.motion_gate import MotionGate, hold_busy_slots
try:
    from core.car_detector import EVCarDetector
except Exception:
    EVCarDetector = None
try:
    from core.cable_detector import EVCableDetector
except Exception:
    EVCableDetector = None
try:
    from core.state_stabilizer import SlotStateStabilizer
except Exception:
    SlotStateStabilizer = None
try:
    from core.web_bridge import SepcsWebBridge, derive_gate_quad
except Exception:
    SepcsWebBridge = None
    derive_gate_quad = None
try:
    from core import plug_port_locator as ppl
except Exception:
    ppl = None
try:
    from core.roi_pipeline_optimizer import ROILatencyPipeline
except Exception:
    ROILatencyPipeline = None
try:
    from core.barrier_detector import BarrierAutoController, get_default_barrier_config
except Exception:
    BarrierAutoController = None
    get_default_barrier_config = None

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
os.makedirs(CONFIG_DIR, exist_ok=True)
CONFIG_FILE = os.path.join(CONFIG_DIR, "camera_config.json")
LOCAL_CONFIG_FILE = os.path.join(CONFIG_DIR, "camera_config.local.json")
SLOTS_FILE = os.path.join(CONFIG_DIR, "slots_config.json")
EV_CHARGERS_FILE = os.path.join(CONFIG_DIR, "ev_chargers_config.json")
BARRIER_CONFIG_FILE = os.path.join(CONFIG_DIR, "barrier_config.json")
# 22/12/2026: bo cuc moc (4 o + 2 tru EV) tu lan khoa duoc duyet -> tru EV luon dung vi tri tuong doi so voi 4 o
LAYOUT_ANCHOR_FILE = os.path.join(CONFIG_DIR, "layout_anchor.json")


HUB_FUSED_URL = os.environ.get("SEPCS_HUB_FUSED_URL", "http://127.0.0.1:18891/api/fused-state")
HUB_SOC_POLL_SEC = 1.0


def parse_hub_soc(fused) -> dict:
    """{'Slot 1': 23, ...} tu fused-state cua Hub (esp.slots[i].id A01..A04, soc)."""
    out = {}
    try:
        for sl in ((fused or {}).get("esp") or {}).get("slots") or []:
            sid = str(sl.get("id") or "")
            if sid.startswith("A0") and sl.get("soc") is not None:
                out[f"Slot {int(sid[2:])}"] = int(max(0, min(100, round(float(sl["soc"])))))
    except Exception:
        return {}
    return out


def fetch_hub_soc(url, timeout=0.8) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return parse_hub_soc(json.loads(r.read().decode("utf-8", "replace")))
    except Exception:
        return {}


FULL_CONTOUR_MAX_RATIO = 1.5


def pick_car_contour(res):
    """22/12/2026: vien xe cho dinh vi Port/EVGun. full_contour (khong tru mat na day) chi dung khi KHONG lon bat thuong:
    do thuc 14:45 full_contour 225x381 bao ca o, contour dung 139x292 -> sai truc/duoi xe -> khong thay sung da cam."""
    res = res or {}
    full, cnt = res.get("full_contour"), res.get("contour")
    if full is None:
        return cnt
    if cnt is None:
        return full
    try:
        a_full = abs(float(cv2.contourArea(np.asarray(full, np.float32).reshape(-1, 1, 2))))
        a_cnt = abs(float(cv2.contourArea(np.asarray(cnt, np.float32).reshape(-1, 1, 2))))
    except Exception:
        return cnt
    return full if (a_cnt > 0 and a_full <= FULL_CONTOUR_MAX_RATIO * a_cnt) else cnt


OCC_LOCK_ARM_SEC = 3.0       # xe co mat lien tuc >= 3s -> khoa trang thai CO XE
OCC_ULTRA_CAR_CM = 10.0      # sieu am <= 10cm -> chac chan con xe -> giu khoa vo thoi han
OCC_ULTRA_EMPTY_CM = 15.0    # sieu am > 15cm -> xe da di -> mo khoa ngay
OCC_RELEASE_SEC = 6.0        # khong co sieu am: camera bao trong lien tuc >= 6s moi mo khoa


def apply_occupancy_lock(committed, state, ultra_fn, now):
    """Giu ket qua CO XE khi camera thoang bao trong (anh sang / bong / tay che).
    ultra_fn(slot) -> khoang cach sieu am (cm) con moi, hoac None neu khong co / loi."""
    out = dict(committed or {})
    for s_name, res in (committed or {}).items():
        st = state.setdefault(s_name, {"since": None, "last": None, "empty_t": None})
        if (res or {}).get("occupied"):
            if st["since"] is None:
                st["since"] = now
            st["last"], st["empty_t"] = copy.deepcopy(res), None
            continue
        armed = st["last"] is not None and st["since"] is not None and (now - st["since"]) >= OCC_LOCK_ARM_SEC
        if not armed:
            st["since"], st["last"], st["empty_t"] = None, None, None
            continue
        if st["empty_t"] is None:
            st["empty_t"] = now
        try:
            d = ultra_fn(s_name)
        except Exception:
            d = None
        if d is not None and d > OCC_ULTRA_EMPTY_CM:
            release = True
        elif d is not None and d <= OCC_ULTRA_CAR_CM:
            release = False
        else:
            release = (now - st["empty_t"]) >= OCC_RELEASE_SEC
        if release:
            st["since"], st["last"], st["empty_t"] = None, None, None
        else:
            held = copy.deepcopy(st["last"])
            held["occ_locked"] = True
            out[s_name] = held
    return out


RATIO_WINDOW = 5


DETECTION_STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "last_detection_state.json")
STARTUP_STATE_MAX_AGE_SEC = 300.0   # trang thai luu con moi (<= 5 phut) moi dung khi mo lai
STARTUP_STATE_GIVEUP_SEC = 180.0    # mo lai qua 3 phut ma van chua nhan lai duoc xe -> bo trang thai luu
_STATE_KEYS = ("occupied", "alignment", "status", "cable_state", "cable_connected", "confidence", "cable_charger")


def save_detection_state(committed):
    """Luu trang thai nhan dien (chi truong don gian) xuong dia de MO LAI Camera AI khong bat dau tu trong."""
    try:
        slots = {k: {f: v.get(f) for f in _STATE_KEYS if f in v} for k, v in (committed or {}).items() if isinstance(v, dict)}
        tmp = DETECTION_STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"t": time.time(), "slots": slots}, f, ensure_ascii=False)
        os.replace(tmp, DETECTION_STATE_PATH)
    except Exception:
        pass


def load_startup_state(now_mono, path=None):
    """Doc trang thai da luu (neu con moi) -> {'t0', 'slots', 'pending'}; pending = o DANG CO XE luc luu."""
    try:
        with open(path or DETECTION_STATE_PATH, encoding="utf-8") as f:
            d = json.load(f)
        if time.time() - float(d.get("t", 0)) > STARTUP_STATE_MAX_AGE_SEC:
            return None
        slots = {k: v for k, v in (d.get("slots") or {}).items() if isinstance(v, dict)}
        pending = {k for k, v in slots.items() if v.get("occupied")}
        return {"t0": now_mono, "slots": slots, "pending": pending} if pending else None
    except Exception:
        return None


def startup_state_merge(st, committed, now_mono):
    """Mo lai Camera AI: o co xe luc luu ma nhan dien moi CHUA thay -> trong OCCLUSION_HOLD_SEC dau gui trang thai luu
    (ESP32 sac tiep binh thuong); qua han ma van chua nhan lai -> bao 'Camera khong kha dung' (occluded) de ESP32
    xac nhan 5s roi GIAM DAN tran 50% (khong sut 0%). Nhan lai duoc xe / qua STARTUP_STATE_GIVEUP_SEC -> bo luu.
    Tra ve (committed_moi, occluded)."""
    if not st or not st.get("pending"):
        return committed, False
    for k in list(st["pending"]):
        if (committed.get(k) or {}).get("occupied"):
            st["pending"].discard(k)   # da nhan lai duoc xe that
    age = now_mono - st["t0"]
    if not st["pending"] or age >= STARTUP_STATE_GIVEUP_SEC:
        st["pending"] = set()
        return committed, False
    if age < OCCLUSION_HOLD_SEC:
        out = dict(committed)
        for k in st["pending"]:
            out[k] = dict(st["slots"][k], restored=True)
        return out, False
    return committed, True


DIRECT_PUB_PRIORITY_SEC = 2.0   # luong AI gui trong 2 s gan nhat -> luong giao dien khong gui trang thai (chong nhay)
OCCLUSION_HOLD_SEC = 10.0   # camera bi che / mat tin hieu: giu ket qua gan nhat 10s, roi bao ESP32 (ESP32 xac nhan 5s -> tran 50% PWM)
AI_VETO_N = 3   # so ket qua AI LIEN TIEP khong thay xe -> o trong


def apply_ai_car_veto(committed, seg, votes, occ_state=None):
    """22/12: TRONG TAI AI (YOLO11-seg) cho trang thai CO XE (sua theo phien chay that):
    - BAC BO: o mau bao co xe nhung AI_VETO_N ket qua lien tiep AI khong thay xe VA vien mau KHONG co dang xe
      (vd sung nam trong o) -> o TRONG. Vien mau co dang xe hop le -> giu (truoc: xe bac do dung bi bao TRONG).
    - XAC NHAN: o mau bao TRONG nhung AI_VETO_N ket qua lien tiep AI thay xe (vd xe DE VACH) -> CO XE, can chinh theo
      hinh hoc khung AI (MISALIGNED khi lech / de vach). votes: {slot: (t_ket_qua_cuoi, so_lan_khong_xe, so_lan_co_xe)}."""
    if seg is None or not getattr(seg, "ok", False):
        return committed
    from core import car_segmenter as CS
    out = dict(committed or {})
    votes["_cand"] = {k for k, r in (committed or {}).items() if (r or {}).get("occupied")}
    for s_name, res in (committed or {}).items():
        v = seg.get_with_t(s_name)
        if v is None:
            continue
        c, t = v
        prev = votes.get(s_name)
        last_t, n_none, n_car = prev if (isinstance(prev, tuple) and len(prev) == 3) else (None, 0, 0)
        if t != last_t:
            n_none, n_car = (0, n_car + 1) if c is not None else (n_none + 1, 0)
            votes[s_name] = (t, n_none, n_car)
        occ = bool((res or {}).get("occupied"))
        if occ and n_none >= AI_VETO_N:
            color_c = pick_car_contour(res or {})
            if not CS.plausible_car(None if color_c is None else np.asarray(color_c).reshape(-1, 2)):
                out[s_name] = {"occupied": False, "alignment": "NONE", "confidence": 0.9, "status": "STANDBY",
                               "ai_veto": True}
                if occ_state is not None:
                    occ_state.pop(s_name, None)
        elif not occ and n_car >= AI_VETO_N and c is not None:
            slot_pts = (res or {}).get("slot_pts") or (votes.get("_slot_pts") or {}).get(s_name)
            al = CS.align_from_slot(c, slot_pts)[0] if slot_pts is not None else "MISALIGNED"
            quad = np.round(cv2.boxPoints(cv2.minAreaRect(np.asarray(c, np.float32).reshape(-1, 2)))).astype(int).tolist()
            out[s_name] = {"occupied": True, "alignment": al, "confidence": 0.8, "status": "STANDBY",
                           "contour": np.asarray(c), "full_contour": np.asarray(c), "car_quad": quad,
                           "car_box": quad, "ai_promoted": True}
    return out


def ratio_decision(hist, ratio, outside=True):
    """Trung vi RATIO_WINDOW lan do ti le khoi den Port / be ngang xe: True = cam, False = rut, None = giu nguyen
    (giua 2 nguong hoac chua co so do). ratio None (mat Port / bi che) -> khong them mau.
    22/12 (quy tac nguoi dung): thay Port ma KHONG co khoi den THO RA NGOAI khung xe -> mau do tinh la 0 (khong cam)."""
    if ratio is not None:
        hist.append(float(ratio) if outside else 0.0)
        del hist[:-RATIO_WINDOW]
    if len(hist) < 3:
        return None
    m = float(np.median(hist))
    if m >= ppl.RUN_PLUG_CAR_FRAC:
        return True
    if m <= ppl.RUN_UNPLUG_CAR_FRAC:
        return False
    return None


def gun_absent_evidence(loc, stable=None) -> bool:
    """22/12/2026: KHONG con dau hieu sung (ca khung tho lan ket qua da on dinh): khong cham, khong khung EVGun,
    khong suy luan sung co day, va khoi den o Port KHONG dai ra (run_ratio < PLUG_RUN_RATIO = sung nam doc duoi xe)."""
    for d in (loc or {}, stable or {}):
        if d.get("touching") or d.get("gun_poly") is not None or d.get("wired_gun") or d.get("plug_inferred"):
            return False
        rr = d.get("run_ratio")
        if rr is not None and float(rr) >= ppl.PLUG_RUN_RATIO:
            return False
        rcr = d.get("run_car_ratio")
        if rcr is not None and float(rcr) >= ppl.RUN_PLUG_CAR_FRAC:
            return False
    return True


def gun_separated_evidence(loc, stable=None) -> bool:
    """22/12/2026: ca khung tho lan ket qua on dinh deu thay EVGun va Port, KHONG cham, khe ho that >= UNPLUG_GAP_PX."""
    loc, st = loc or {}, stable or {}
    if loc.get("touching") or st.get("touching") or loc.get("plug_inferred") or st.get("plug_inferred"):
        return False
    if loc.get("gun_poly") is None or loc.get("port_poly") is None or st.get("gun_poly") is None or st.get("port_poly") is None:
        return False
    try:
        gap_min = float(ppl.UNPLUG_GAP_PX)
    except Exception:
        gap_min = 8.0
    return float(loc.get("gap_raw") or loc.get("gap_px") or 0.0) >= gap_min


def load_layout_anchor(path=None):
    try:
        with open(path or LAYOUT_ANCHOR_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and d.get("slots") and d.get("ev") else None
    except Exception:
        return None


def save_layout_anchor(slots_pts, ev_pts, path=None):
    if len(slots_pts or {}) != 4 or len(ev_pts or {}) < 2:
        return False
    try:
        with open(path or LAYOUT_ANCHOR_FILE, "w", encoding="utf-8") as f:
            json.dump({"slots": slots_pts, "ev": ev_pts, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False
SNAPSHOT_DIR = os.path.join(BASE_DIR, "snapshots")

DEFAULT_SLOTS = {
    "Slot 1": {
        "points": [[598, 580], [506, 835], [789, 835], [834, 568]],
        "temp": 0.0,
        "status": "STANDBY",
        "occupied": False,
        "alignment": "NONE"
    },
    "Slot 2": {
        "points": [[867, 563], [828, 837], [1147, 835], [1122, 555]],
        "temp": 0.0,
        "status": "STANDBY",
        "occupied": False,
        "alignment": "NONE"
    },
    "Slot 3": {
        "points": [[1160, 550], [1191, 825], [1503, 815], [1417, 540]],
        "temp": 0.0,
        "status": "STANDBY",
        "occupied": False,
        "alignment": "NONE"
    },
    "Slot 4": {
        "points": [[1447, 535], [1546, 805], [1785, 780], [1674, 530]],
        "temp": 0.0,
        "status": "STANDBY",
        "occupied": False,
        "alignment": "NONE"
    }
}

DEFAULT_EV_CHARGERS = {
    "Trụ sạc EV 1": {
        "points": [[663, 847], [666, 903], [858, 893], [855, 838]],
        "status": "ONLINE"
    },
    "Trụ sạc EV 2": {
        "points": [[1378, 784], [1388, 842], [1562, 812], [1548, 759]],
        "status": "ONLINE"
    }
}

# 21/12: 3 che do mang cho camera, KHONG con chon tang. Moi che do = 1 dai mang cuc bo cua may tinh:
#   Hotspot = Mobile Hotspot Windows (luon 192.168.137.x) | Nha = 192.168.x khac | Truong = 10.x
IP_PROFILE_NAMES = ("Hotspot", "Nhà", "Trường")
HOTSPOT_SUBNET_PREFIX = "192.168.137."

DEFAULT_IP_PRESETS = {
    "Hotspot": "192.168.137.48",
    "Nhà": "192.168.1.139",
    "Trường": "10.11.201.120",
}

# 21/12: IP ESP32 luu RIENG theo tung che do. Chua biet so cuoi -> ghi "x" (vd 192.168.137.x):
# khi do Camera AI khong gui toi dia chi gia ma cho goi bao hieu cua ESP32 (:18893) roi tu dien so that.
DEFAULT_ESP_LAN_IPS = {
    "Hotspot": "192.168.137.x",
    "Nhà": "192.168.1.x",
    "Trường": "10.11.71.114",
}


def esp_ip_is_pattern(ip) -> bool:
    """True neu IP ESP32 con chua 'x' (chua xac dinh) hoac de trong."""
    ip = str(ip or "").strip().lower()
    return (not ip) or ("x" in ip.split(":")[0])


def esp_host_for_link(ip) -> str:
    """IP that de gui UDP truc tiep; '' neu con dang mau .x (de ESP32 tu bao danh)."""
    return "" if esp_ip_is_pattern(ip) else str(ip).strip()

DEFAULT_CONFIG = {
    "camera_ip": "192.168.1.139",
    "active_ip_profile": "Nhà",
    "ip_presets": copy.deepcopy(DEFAULT_IP_PRESETS),
    "rtsp_port": 554,
    "verify_code": os.environ.get("EZVIZ_VERIFY_CODE", ""),
    "web_server_url": os.environ.get("EV_SERVER_URL", ""),
    "web_device_token": os.environ.get("EV_DEVICE_TOKEN", ""),
    "web_sync_enabled": True,
    "esp_lan_ip": os.environ.get("SEPCS_ESP32_LAN_IP", ""),
    "esp_edge_enabled": True,
    "stream_type": "main",
    "source_mode": "rtsp",
    "enable_osd": True,
    "show_cable_wire": False,
    "show_car_detect": False,
    "show_charging_port": True,
    "show_charging_gun": True,
    "show_ev_chargers": True,
    "auto_tracking": True,
    "auto_lock": True,
    "pccc_alarm": False
}


def get_local_ipv4_list():
    """Moi IPv4 cua may (vd Wi-Fi truong 10.11.112.128 + Mobile Hotspot Windows 192.168.137.1)."""
    ips = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    if sys.platform != "win32":
        try:
            out = subprocess.check_output(["ip", "-4", "-o", "addr", "show"], text=True, errors="ignore", timeout=2.0)
            for m in re.finditer(r"\binet\s+(\d{1,3}(?:\.\d{1,3}){3})/", out):
                ip = m.group(1)
                if ip and not ip.startswith(("127.", "169.254.")) and ip not in ips:
                    ips.append(ip)
        except Exception:
            pass
    primary = get_local_ipv4()
    if primary and not primary.startswith(("127.", "169.254.")) and primary not in ips:
        ips.insert(0, primary)
    return ips


def _side_subnets_24(local_ip, extra_ips=None):
    """Dai /24 can quet NHANH truoc: card mang phu cua may (hotspot 192.168.137.x) + IP goi y khac 2 octet dau voi IP chinh."""
    head = ".".join(str(local_ip or "").split(".")[:2])
    out = []
    for ip in list(get_local_ipv4_list()) + list(extra_ips or []):
        parts = str(ip or "").strip().split(".")
        if len(parts) != 4 or not all(x.isdigit() for x in parts) or ip == local_ip:
            continue
        if ".".join(parts[:2]) == head:
            continue   # cung dai truong 10.11.x -> da co buoc quet /21 rieng
        pre = ".".join(parts[:3])
        if pre not in out:
            out.append(pre)
    return out


def profile_for_ip(ip):
    """Che do mang (Hotspot / Nhà / Trường) cua 1 IPv4, None neu khong nhan ra."""
    ip = str(ip or "").strip()
    parts = ip.split(".")
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        return None
    if ip.startswith(HOTSPOT_SUBNET_PREFIX):
        return "Hotspot"
    if parts[0] == "10":
        return "Trường"
    if ip.startswith("192.168.") or ip.startswith("172."):
        return "Nhà"
    return None


def local_ip_for_profile(profile, local_ips=None):
    """IP card mang cua may tinh thuoc dung che do (vd Hotspot -> 192.168.137.1); '' neu may khong co mang do."""
    ips = get_local_ipv4_list() if local_ips is None else list(local_ips)
    for ip in ips:
        if profile_for_ip(ip) == profile:
            return ip
    return ""


def auto_pick_profile(saved_profile, local_ips=None):
    """Giu che do da luu neu may dang co mang do; neu khong, tu chon theo mang cuc bo (uu tien Hotspot -> Truong -> Nha)."""
    ips = get_local_ipv4_list() if local_ips is None else list(local_ips)
    if saved_profile in IP_PROFILE_NAMES and local_ip_for_profile(saved_profile, ips):
        return saved_profile
    for prof in ("Hotspot", "Trường", "Nhà"):
        if local_ip_for_profile(prof, ips):
            return prof
    return saved_profile if saved_profile in IP_PROFILE_NAMES else "Nhà"


def get_local_ipv4():
    """Lấy IPv4 mạng nội bộ hiện tại của máy tính (không gửi gói tin ra ngoài)."""
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        return local_ip
    except Exception:
        return ""
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


def _lookup_ip_by_mac_arp(target_mac: str, local_ip: str = "") -> Optional[str]:
    """Tra nhanh bảng ARP của Windows/Linux theo địa chỉ MAC cố định của camera EZVIZ (< 40 ms)."""
    norm_mac = target_mac.lower().replace(":", "-").strip()
    if not norm_mac:
        return None
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        out = subprocess.check_output(
            ["arp", "-a"],
            text=True,
            errors="ignore",
            timeout=2.0,
            creationflags=creationflags,
        )
    except Exception:
        return None

    hits = []
    for line in out.splitlines():
        low = line.lower().replace(":", "-")
        if norm_mac not in low:
            continue
        m_ip = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", line)
        if m_ip:
            hits.append(m_ip.group(1))
    if not hits:
        return None
    if local_ip and "." in local_ip:
        pref2 = ".".join(local_ip.split(".")[:2]) + "."
        pref3 = ".".join(local_ip.split(".")[:3]) + "."
        for ip in hits:
            if ip.startswith(pref3):
                return ip
        for ip in hits:
            if ip.startswith(pref2):
                return ip
    return hits[0]


def _tcp_port_open(ip: str, port: int = 554, timeout_s: float = 0.35) -> bool:
    try:
        with socket.create_connection((ip, int(port)), timeout=timeout_s):
            return True
    except Exception:
        return False


def discover_ezviz_camera_ip(
    timeout: float = 2.0,
    preferred_mac: str = "a0-ff-0c-7c-4a-e4",
    rtsp_port: int = 554,
    extra_ips=None,
    local_ip=None,
):
    """Tự động dò IP camera EZVIZ 3 lớp (vượt cả mạng Wi-Fi trường chặn multicast).

    21/12: local_ip = IP card mang cua che do dang chon (vd 192.168.137.1 cho Hotspot)
    -> CHI quet dai mang cua che do do, khong quet sang mang khac.
    """
    only_profile = profile_for_ip(local_ip) if local_ip else None
    if not local_ip:
        local_ip = get_local_ipv4()
    norm_pref_mac = preferred_mac.lower().replace(":", "-") if preferred_mac else ""

    if norm_pref_mac:
        arp_ip = _lookup_ip_by_mac_arp(norm_pref_mac, local_ip)
        if arp_ip and only_profile and profile_for_ip(arp_ip) != only_profile:
            arp_ip = None
        if arp_ip and _tcp_port_open(arp_ip, rtsp_port, timeout_s=0.6):
            return arp_ip, "EZVIZ C1C (ARP/MAC)"

    probe_uuid = str(uuid.uuid4()).upper()
    msg = (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<Probe><Uuid>{probe_uuid}</Uuid><Types>inquiry</Types></Probe>'
    ).encode("utf-8")
    candidates = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except OSError:
            pass
        sock.settimeout(0.45)
        if local_ip:
            sock.bind((local_ip, 0))
        targets = [("239.255.255.250", 37020), ("255.255.255.255", 37020)]
        if local_ip and local_ip.count(".") == 3:
            octets = [int(p) for p in local_ip.split(".") if p.isdigit()]
            if len(octets) == 4:
                targets.append((f"{octets[0]}.{octets[1]}.{octets[2]}.255", 37020))
                if octets[0] == 10:
                    b21 = f"{octets[0]}.{octets[1]}.{octets[2] | 7}.255"
                    if (b21, 37020) not in targets:
                        targets.append((b21, 37020))
        for dst in targets:
            try:
                sock.sendto(msg, dst)
            except OSError:
                pass
        deadline = time.monotonic() + min(1.1, max(0.6, timeout * 0.55))
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                if candidates:
                    break
                continue
            text = data.decode("utf-8", errors="ignore")
            m_ip = re.search(r"<IPv4Address>([^<]+)</IPv4Address>", text)
            m_model = re.search(r"<DeviceDescription>([^<]+)</DeviceDescription>", text)
            m_mac = re.search(r"<MAC>([^<]+)</MAC>", text)
            found_ip = m_ip.group(1).strip() if m_ip else addr[0]
            model = m_model.group(1).strip() if m_model else "EZVIZ"
            mac = m_mac.group(1).strip().lower().replace(":", "-") if m_mac else ""
            if norm_pref_mac and mac == norm_pref_mac:
                return found_ip, model
            candidates.append((found_ip, model, mac))
    except Exception:
        pass
    finally:
        try:
            sock.close()
        except Exception:
            pass

    for ip_c, model_c, _ in candidates:
        if "C1C" in model_c.upper():
            return ip_c, model_c
    if candidates:
        return candidates[0][0], candidates[0][1]

    # 21/12: quet NHANH dai /24 cua card mang phu (Mobile Hotspot Windows 192.168.137.x) truoc dai lon cua truong
    for pre in ([] if only_profile else _side_subnets_24(local_ip, extra_ips)):
        with ThreadPoolExecutor(max_workers=80) as side_pool:
            hosts = [f"{pre}.{h}" for h in range(1, 255)]
            hits = [ip for ip, ok in zip(hosts, side_pool.map(lambda ip: _tcp_port_open(ip, rtsp_port, 0.30), hosts)) if ok]
        if hits:
            return hits[0], "EZVIZ RTSP (mang phu/hotspot)"

    if local_ip and local_ip.count(".") == 3:
        parts = local_ip.split(".")
        if all(p.isdigit() for p in parts):
            o0, o1, o2, my_last = [int(p) for p in parts]
            sub_o2_list = [o2]
            if o0 == 10:
                base_o2 = o2 & 0xF8
                others = sorted((b for b in range(base_o2, base_o2 + 8) if b != o2), key=lambda b: abs(b - o2))
                sub_o2_list.extend(others)
            # 21/12: Wi-Fi truong cap IP cho thiet bi o NHIEU dai /21 (vd may tinh 10.11.112.x, ESP32 10.11.71.x tren cung T4)
            # -> quet them dai /21 chua cac IP goi y (IP ESP32 da biet), cung 2 octet dau.
            for hint in (extra_ips or []):
                hp = str(hint or "").strip().split(".")
                if len(hp) == 4 and all(x.isdigit() for x in hp) and int(hp[0]) == o0 and int(hp[1]) == o1:
                    hb = int(hp[2]) & 0xF8
                    for b in sorted(range(hb, hb + 8), key=lambda b: abs(b - int(hp[2]))):
                        if b not in sub_o2_list:
                            sub_o2_list.append(b)

            rtsp_hits = []
            for cur_o2 in sub_o2_list:
                prefix = f"{o0}.{o1}.{cur_o2}"
                if cur_o2 == o2:
                    host_order = sorted((i for i in range(1, 255) if i != my_last), key=lambda x: abs(x - my_last))
                else:
                    host_order = list(range(1, 255))

                pool = ThreadPoolExecutor(max_workers=80)
                matched_ip = None
                try:
                    futs = {
                        pool.submit(_tcp_port_open, f"{prefix}.{h}", rtsp_port, 0.30): f"{prefix}.{h}"
                        for h in host_order
                    }
                    for fut in as_completed(futs):
                        ip_hit = futs[fut]
                        try:
                            if fut.result():
                                rtsp_hits.append(ip_hit)
                                if norm_pref_mac:
                                    mac_ip = _lookup_ip_by_mac_arp(norm_pref_mac, local_ip)
                                    if mac_ip == ip_hit:
                                        matched_ip = ip_hit
                                        break
                        except Exception:
                            pass
                except Exception:
                    pass
                finally:
                    try:
                        pool.shutdown(wait=False, cancel_futures=True)
                    except TypeError:
                        pool.shutdown(wait=False)

                if matched_ip:
                    return matched_ip, "EZVIZ C1C (LAN/MAC)"

                if norm_pref_mac:
                    mac_ip = _lookup_ip_by_mac_arp(norm_pref_mac, local_ip)
                    if mac_ip and only_profile and profile_for_ip(mac_ip) != only_profile:
                        mac_ip = None   # 21/12: IP ARP cu cua mang khac -> khong thu
                    if mac_ip and _tcp_port_open(mac_ip, rtsp_port, timeout_s=0.5):
                        return mac_ip, "EZVIZ C1C (LAN/MAC)"

                if rtsp_hits and not norm_pref_mac:
                    return rtsp_hits[0], "EZVIZ RTSP (LAN)"

            if rtsp_hits:
                return rtsp_hits[0], "EZVIZ RTSP (LAN)"

    return None, None


class VideoStreamThread:
    """Luồng độc lập đọc frame 1080p từ RTSP để triệt tiêu độ trễ (Zero Delay)"""
    def __init__(self, src):
        self.src = src
        self.cap = None
        self.frame = None
        self.ret = False
        self.frame_id = 0
        self.is_running = False
        self.fps = 0.0
        self.lock = threading.Lock()
        self.frame_event = threading.Event()
        self._thread = None

    def start(self):
        self.is_running = True
        self._thread = threading.Thread(target=self._update_loop, daemon=True)
        self._thread.start()

    def _update_loop(self):
        is_rtsp = isinstance(self.src, str) and self.src.startswith("rtsp://")

        def _open_capture():
            if self.cap is not None:
                try:
                    self.cap.release()
                except Exception:
                    pass
                self.cap = None
            if is_rtsp:
                if sys.platform == "win32":
                    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp|buffer_size;1048576|fflags;nobuffer|flags;low_delay|max_delay;500000|hwaccel;auto"
                else:
                    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp|buffer_size;1048576|max_delay;500000"
                cap = cv2.VideoCapture(self.src, cv2.CAP_FFMPEG)
            else:
                cap = cv2.VideoCapture(self.src)
            if cap is not None:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap

        self.cap = _open_capture()
        prev_time = time.time()
        fps_counter = 0
        fail_streak = 0
        reconnect_backoff = 0.5

        while self.is_running:
            if self.cap is None or not self.cap.isOpened():
                if is_rtsp:
                    time.sleep(reconnect_backoff)
                    if not self.is_running:
                        break
                    self.cap = _open_capture()
                    reconnect_backoff = min(5.0, reconnect_backoff * 1.5)
                else:
                    time.sleep(0.1)
                continue

            ret, frame = self.cap.read()
            if ret and frame is not None:
                fail_streak = 0
                reconnect_backoff = 0.5
                with self.lock:
                    self.ret = ret
                    self.frame = frame
                    self.frame_id += 1
                self.frame_event.set()
                fps_counter += 1
                curr_time = time.time()
                if curr_time - prev_time >= 1.0:
                    self.fps = fps_counter / (curr_time - prev_time)
                    fps_counter = 0
                    prev_time = curr_time
            else:
                fail_streak += 1
                if is_rtsp and fail_streak >= 30:
                    fail_streak = 0
                    time.sleep(reconnect_backoff)
                    if not self.is_running:
                        break
                    self.cap = _open_capture()
                    reconnect_backoff = min(5.0, reconnect_backoff * 1.5)
                else:
                    time.sleep(0.01)

    def read(self):
        with self.lock:
            if self.ret and self.frame is not None:
                return True, self.frame.copy()
            return False, None

    def read_if_new(self, last_frame_id):
        """Chỉ sao chép frame khi có khung hình mới từ camera (tránh copy thừa 1080p)."""
        with self.lock:
            if self.ret and self.frame is not None and self.frame_id != last_frame_id:
                return True, self.frame.copy(), self.frame_id
            return False, None, last_frame_id

    def wait_if_new(self, last_frame_id, timeout: float = 0.02):
        """Đánh thức luồng AI ngay lập tức (event-driven) khi có khung hình mới từ RTSP, bỏ ngủ cứng 80ms."""
        with self.lock:
            if self.ret and self.frame is not None and self.frame_id != last_frame_id:
                return True, self.frame.copy(), self.frame_id
        self.frame_event.wait(timeout=timeout)
        self.frame_event.clear()
        with self.lock:
            if self.ret and self.frame is not None and self.frame_id != last_frame_id:
                return True, self.frame.copy(), self.frame_id
            return False, None, last_frame_id

    def stop(self):
        self.is_running = False
        self.frame_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        if self.cap:
            try:
                self.cap.release()
            except Exception:
                pass
        self.cap = None


def to_ascii_osd(text: str) -> str:
    """Chuyển chuỗi tiếng Việt sang ASCII sạch cho cv2.putText (tránh lỗi ký tự ? trên OSD)."""
    normalized = unicodedata.normalize("NFD", str(text))
    stripped = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D")


ESP_STOP_REASONS = ("MANUAL", "UNPLUG", "RELAY")


def parse_esp_charge_end(raw_slot):
    """Doc 2 truong moi cua ban tin UDP ESP32 (21/12/2026):
    "full": true  -> da sac toi moc (CHARGED)
    "stop": "MANUAL" | "UNPLUG" | "RELAY" -> ngat sac giua chung (DISCHARGED). Gia tri la -> bo qua."""
    if not isinstance(raw_slot, dict):
        return False, ""
    full = raw_slot.get("full", raw_slot.get("chargeFull", False)) is True
    stop = str(raw_slot.get("stop", raw_slot.get("stopReason", "")) or "").strip().upper()
    if stop not in ESP_STOP_REASONS:
        stop = ""
    if full:
        stop = ""   # Day roi thi khong con la ngat giua chung
    return full, stop


def parse_esp_charging(raw_slot):
    """ESP32 dang cap sac cho o nay: status CHARGING hoac chargePower > 0 (ban tin UDP / MQTT)."""
    if not isinstance(raw_slot, dict):
        return False
    if str(raw_slot.get("status") or "").upper() == "CHARGING":
        return True
    try:
        return int(raw_slot.get("chargePower") or 0) > 0
    except (TypeError, ValueError):
        return False


# 22/12/2026: chong nhap nhay khi tu khoa 4 o.
# Vien o la 2 net (trong/ngoai) -> bo do luc bat net ngoai, luc net trong (lech ~15 px); xe do che bot vien -> co khung chi thay 3 o.
CALIB_MISSING_RESET_FRAMES = 8   # truoc: 3 khung thieu lien tiep da xoa tien do quet
CALIB_OUTLIER_RESET_FRAMES = 6   # khung lech khoi trung vi: bo qua; lech lien tiep >= 6 khung moi coi la camera da bi doi
CALIB_TOL_MIN_PX = 6.0
CALIB_TOL_SLOT_RATIO = 0.10      # nguong lech = max(6 px, 10% chieu rong o trung binh) - net trong/ngoai lech ~20,6 px


def _quad_shift(a, b):
    pa = np.asarray(a, dtype=np.float32)
    pb = np.asarray(b, dtype=np.float32)
    return float(np.mean(np.hypot(pa[:, 0] - pb[:, 0], pa[:, 1] - pb[:, 1])))


def calib_median_slots(history):
    """Trung vi tung goc cua cac lan do da chap nhan (dict ten o -> 4 diem)."""
    if not history:
        return {}
    names = set(history[-1].keys())
    out = {}
    for n in sorted(names):
        pts = [np.asarray(d[n], dtype=np.float32) for d in history if n in d and len(d[n]) == 4]
        if pts:
            out[n] = np.round(np.median(np.stack(pts), axis=0)).astype(int).tolist()
    return out


def calib_frame_decision(history, detected, outlier_streak=0):
    """So khung moi voi TRUNG VI lich su: ('stable'|'outlier'|'reset', do lech px, nguong px)."""
    ref = calib_median_slots(history)
    if not ref:
        return "stable", 0.0, CALIB_TOL_MIN_PX
    widths = []
    for q in ref.values():
        xs = [p[0] for p in q]
        widths.append(max(xs) - min(xs))
    tol = max(CALIB_TOL_MIN_PX, CALIB_TOL_SLOT_RATIO * (float(np.mean(widths)) if widths else 0.0))
    shifts = [_quad_shift(detected[k], ref[k]) for k in detected if k in ref and len(detected[k]) == 4]
    shift = max(shifts) if shifts else float("inf")
    if shift <= tol:
        return "stable", shift, tol
    if int(outlier_streak) + 1 >= CALIB_OUTLIER_RESET_FRAMES:
        return "reset", shift, tol
    return "outlier", shift, tol


# 22/12/2026: cong tac CHI HIEN THI (khong anh huong nhan dien / logic barie, sac).
# Mac dinh TAT vi anh sang phong hop khong deu lam khung tru EV / vung barie ve lech.
OVERLAY_DEFAULTS = {"show_ev_charger_osd": False, "show_barrier_osd": False}


def overlay_visible(config, key):
    """Lop ve key co duoc hien thi khong (theo config, mac dinh OVERLAY_DEFAULTS)."""
    if key not in OVERLAY_DEFAULTS:
        raise KeyError(key)
    cfg = config if isinstance(config, dict) else {}
    return bool(cfg.get(key, OVERLAY_DEFAULTS[key]))


# Nhan barie toi gian (chot 21/12/2026): 4 trang thai
BARRIER_OPEN_CODES = {"OPEN_ENTRY", "OPEN_EXIT", "EMERGENCY_OPEN"}
BARRIER_HOLD_CODES = {"HOLD_UNDER_BARRIER", "CLOSING_SOON", "WAIT_FRONT_CAR_CLEAR", "SLOT_MANEUVER_HOLD"}


def barrier_osd_label(b_state, arm_mismatch=False):
    """OPEN / HOLD (dang giu vi co xe) / CLOSED - FULL (het o dung duoc) / CLOSED - WAIT; tay barie ket -> ERROR."""
    if arm_mismatch:
        return "BARIE: ERROR"
    b_state = b_state if isinstance(b_state, dict) else {}
    code = str(b_state.get("statusCode", "") or "").upper()
    if code in BARRIER_HOLD_CODES:
        return "BARIE: HOLD"
    if code in BARRIER_OPEN_CODES:
        return "BARIE: OPEN"
    if code == "LOT_FULL_DENIED":
        return "BARIE: CLOSED - FULL"
    if str(b_state.get("gateCommand", "CLOSED") or "CLOSED").upper() == "OPEN":
        return "BARIE: OPEN"
    return "BARIE: CLOSED - WAIT"


def draw_lock_icon(img, cx, cy, size, label=""):
    """Ve bieu tuong o khoa (than + quai + lo khoa) tam (cx, cy), kem nhan ly do ben duoi."""
    h_img, w_img = img.shape[:2]
    size = int(max(16, size))
    bw, bh = size, int(size * 0.78)
    bx1, by1 = int(cx - bw / 2), int(cy - bh / 2 + size * 0.18)
    bx2, by2 = bx1 + bw, by1 + bh
    red, white, dark = (40, 40, 230), (255, 255, 255), (20, 20, 20)
    pad = max(4, size // 6)
    # Nen tron toi giup noi bat tren anh camera
    cv2.circle(img, (int(cx), int(cy + size * 0.08)), int(size * 0.95) + pad // 2, dark, -1, cv2.LINE_AA)
    cv2.circle(img, (int(cx), int(cy + size * 0.08)), int(size * 0.95) + pad // 2, red, max(2, size // 14), cv2.LINE_AA)
    # Quai khoa
    sh_r = int(bw * 0.30)
    sh_th = max(3, size // 9)
    cv2.ellipse(img, (int(cx), by1), (sh_r, int(sh_r * 1.15)), 0, 180, 360, white, sh_th, cv2.LINE_AA)
    # Than khoa
    cv2.rectangle(img, (bx1, by1), (bx2, by2), red, -1, cv2.LINE_AA)
    cv2.rectangle(img, (bx1, by1), (bx2, by2), white, max(1, size // 18), cv2.LINE_AA)
    # Lo khoa
    kr = max(2, size // 9)
    k_cy = by1 + bh // 2 - kr // 2
    cv2.circle(img, (int(cx), k_cy), kr, dark, -1, cv2.LINE_AA)
    cv2.rectangle(img, (int(cx - kr / 2), k_cy), (int(cx + kr / 2), k_cy + int(kr * 1.8)), dark, -1)
    if label:
        font = cv2.FONT_HERSHEY_SIMPLEX
        fs = max(0.38, size / 85.0)
        (tw, th), _ = cv2.getTextSize(label, font, fs, 1)
        tx1 = int(max(2, min(w_img - tw - 10, cx - tw / 2 - 5)))
        ring_bottom = cy + size * 0.08 + size * 0.95 + pad // 2
        ty1 = int(min(h_img - th - 8, ring_bottom + 4))   # Nhan nam DUOI vong tron, khong de len bieu tuong
        cv2.rectangle(img, (tx1, ty1), (tx1 + tw + 10, ty1 + th + 8), dark, -1)
        cv2.rectangle(img, (tx1, ty1), (tx1 + tw + 10, ty1 + th + 8), red, 1, cv2.LINE_AA)
        cv2.putText(img, label, (tx1 + 5, ty1 + th + 3), font, fs, white, 1, cv2.LINE_AA)


def draw_dashed_polygon(img, pts, color, thickness=2, dash_len=14, gap_len=8):
    """Vẽ đa giác viền nét đứt (Dashed Polygon) chuẩn anti-aliased trong OpenCV."""
    N = len(pts)
    for i in range(N):
        p1 = np.array(pts[i], dtype=np.float32)
        p2 = np.array(pts[(i + 1) % N], dtype=np.float32)
        dist = np.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if dist < 1e-3:
            continue
        v = (p2 - p1) / dist
        curr = 0.0
        while curr < dist:
            start_pt = p1 + v * curr
            end_dist = min(curr + dash_len, dist)
            end_pt = p1 + v * end_dist
            cv2.line(
                img,
                (int(round(start_pt[0])), int(round(start_pt[1]))),
                (int(round(end_pt[0])), int(round(end_pt[1]))),
                color, thickness, cv2.LINE_AA
            )
            curr += dash_len + gap_len


class SmartEVParkingApp(ctk.CTk):
    def __init__(self, embedded: bool = False):
        super().__init__()
        self._embedded = bool(embedded)

        self.title("Smart EV Parking & Charging Safety - AI Vision Monitor (1080p Full HD)")
        if self._embedded:
            # Keep Tk wm_state normal while parking off-screen until the launcher docks this HWND.
            self.minsize(640, 420)
            self.geometry("1120x720+-32000+-32000")
        else:
            self.minsize(1100, 700)
            self.center_window(1400, 900)

        self.stream_thread = None
        self.is_connected = False
        self.is_app_running = True
        self.current_raw_frame = None
        self.current_osd_frame = None
        self._raw_frame_lock = threading.Lock()
        self._last_rendered_frame_id = -1
        self._last_clock_str = ""
        self._last_fps_str = ""
        self._last_res_str = ""

        self.config = self.load_config()
        self.slots = self.load_slots()
        self.ev_chargers = self.load_ev_chargers()

        self.car_detector = None
        if EVCarDetector is not None:
            try:
                self.car_detector = EVCarDetector()
            except Exception:
                pass

        # Bo do day sac cu (cable_detector) TAT mac dinh tu 20/12: trang thai cam lay tu Port/EVGun (plug_port_locator).
        # Do A/B 12 chuoi anh: ket qua co xe + do lech giong 288/288, thoi gian 76,4 -> 11,9 ms/khung.
        # Bat lai: dat "use_legacy_cable_detector": true trong config/camera_config.json.
        self.cable_detector = None
        if EVCableDetector is not None and bool(self.config.get("use_legacy_cable_detector", False)):
            try:
                self.cable_detector = EVCableDetector()
            except Exception:
                pass
        self._cable_osd_lock = threading.Lock()
        # Port / EVGun (plug_port_locator): ket qua da on dinh theo o, ve tren OSD
        self._pp_tracker = ppl.PlugPortTracker() if ppl is not None else None
        self.pp_osd = {}
        self._pp_last_t = 0.0
        self._pp_cnt_t = -1e9
        self._pp_cnt = {}
        self._car_lock = ppl.CarFrameLock() if ppl is not None else None
        self._occ_lock = {}
        self._startup_state = load_startup_state(time.monotonic())   # trang thai luu truoc khi tat (neu con moi)
        # o DANG CAM luc luu -> nhan lai duoc xe thi bo theo doi cam/rut bat dau o DA CAM (khong ngat sac luc doi do lai)
        self._startup_conn = {k for k, v in ((self._startup_state or {}).get("slots") or {}).items()
                              if str(v.get("cable_state") or "").upper() == "CONNECTED"}
        if self._startup_state:
            print(f"[STATE] Mo lai: dung trang thai da luu cho {sorted(self._startup_state['pending'])} trong {OCCLUSION_HOLD_SEC:.0f}s")
        self._pp_ratio_hist = {}
        self._motion_gate = MotionGate()
        self._motion_stable = {}
        self._motion_busy = {}
        self._ai_veto = {}
        self._pp_disp = {}
        self._car_seg = None   # 22/12: phan doan THAN XE bang YOLO11-seg (luong nen)
        try:
            from core.car_segmenter import CarSegmenter
            _w = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "car_seg_yolo11s.pt")
            if os.path.exists(_w):
                self._car_seg = CarSegmenter(_w)
        except Exception as e:
            print(f"[CarSeg] Tat phan doan xe AI: {e}")
        self._pp_charger = {}
        self.detected_cables_osd = {
            "connected": [],
            "in_slot_unplugged": [],
            "outside_unplugged": [],
            "plug_labels": [],
        }

        self._slot_candidate_cache = {}
        self._slot_candidate_count = {}
        self._stabilizer_lock = threading.Lock()
        if SlotStateStabilizer is not None:
            self.state_stabilizer = (
                SlotStateStabilizer.create_low_latency()
                if hasattr(SlotStateStabilizer, "create_low_latency")
                else SlotStateStabilizer()
            )
        else:
            self.state_stabilizer = None
        self.roi_pipeline = (
            ROILatencyPipeline(self.car_detector, self.cable_detector)
            if (ROILatencyPipeline is not None and self.car_detector is not None)
            else None
        )

        self._barrier_lock = threading.Lock()
        self.barrier_config = self.load_barrier_config()
        self.barrier_controller = (
            BarrierAutoController(car_detector=self.car_detector, config=self.barrier_config)
            if BarrierAutoController is not None
            else None
        )
        self.latest_barrier_state = (
            self.barrier_controller._build_idle_result()
            if self.barrier_controller is not None
            else {}
        )
        self._barrier_draw_mode = False
        self._barrier_draw_pts = []
        self._barrier_hover_pt = None
        self._canvas_render_geom = None

        self.slot_settling_state = {}
        self.slot_motion_streak = {}
        self.slot_pending_result = {}
        self.slot_prev_centroid = {}

        _has_saved_4_slots = (
            sum(
                1 for v in (self.slots or {}).values()
                if isinstance(v, dict) and len(v.get("points", [])) == 4
            ) >= 4
        )
        self.is_slots_locked = bool(self.config.get("slots_locked", False) and _has_saved_4_slots)
        self.calib_stable_streak = 0
        self.calib_start_time = None
        self.calib_duration_target = 3.0
        self.calib_history_slots = []
        self.calib_history_ev = []
        self.prev_calib_slots = None
        if hasattr(self, "demo_overrides"):
            self.demo_overrides.clear()

        self.has_detected_target = bool(self.is_slots_locked)
        self._target_missing_streak = 0
        self.scene_has_parking_lot = bool(self.is_slots_locked)
        self._scene_initialized = bool(self.is_slots_locked)
        self._scene_absent_streak = 0
        self._scene_present_streak = 0
        self._last_drift_check_mono = 0.0
        self._drift_confirm_streak = 0
        self._pending_drift_slots = None
        self.demo_overrides = set()

        self.canvas_img_id = None
        self.last_canvas_w = 0
        self.last_canvas_h = 0
        self.cached_img_tk = None

        os.makedirs(SNAPSHOT_DIR, exist_ok=True)

        self.latest_esp_edge_data = None
        self._last_esp_ui_ts = 0.0
        self._esp_last_rx_mono = 0.0
        self._esp_sensor_report = {"paired": False, "faults": [], "summary": "Chưa kết nối ESP32..."}
        self._last_esp_fault_log_sig = ""
        self._last_esp_fault_log_ts = 0.0
        self.setup_ui()
        self.web_bridge = None
        if SepcsWebBridge is not None and self.config.get("esp_edge_enabled", True):
            self.web_bridge = SepcsWebBridge(
                server_url=str(self.config.get("web_server_url", "") or ""),
                device_token=str(self.config.get("web_device_token", "") or ""),
                esp_lan_ip=esp_host_for_link(self.config.get("esp_lan_ip", "")),
                enable_direct_esp=True,
                enable_p2_photo_alert=True,
                on_edge_status=self._on_esp_edge_status,
                on_esp_telemetry=self._on_esp_edge_telemetry,
            )
            self.web_bridge.start()
        self.start_background_ai_thread()
        self.update_video_canvas()
        self._safe_after(2000, self._tick_esp_sensor_freshness)

    # CĂN GIỮA MÀN HÌNH CHỐNG LỆCH ĐÁY
    def center_window(self, default_width: int = 1400, default_height: int = 900):
        """Căn chỉnh cửa sổ hiển thị chính giữa màn hình khi khởi động (chống bung lệch dưới đáy màn hình)."""
        try:
            scaling = self._get_window_scaling()
        except Exception:
            scaling = 1.0

        avail_x = 0
        avail_y = 0
        avail_w = int(self.winfo_screenwidth() * scaling)
        avail_h = int(self.winfo_screenheight() * scaling)

        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                rect = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                    avail_x = rect.left
                    avail_y = rect.top
                    avail_w = max(800, rect.right - rect.left)
                    avail_h = max(600, rect.bottom - rect.top)
            except Exception:
                pass

        w_phys = int(default_width * scaling)
        h_phys = int(default_height * scaling)

        if w_phys > avail_w - 20:
            w_phys = max(int(1100 * scaling), avail_w - 20)
            w_req = max(1100, int(w_phys / scaling))
            w_phys = int(w_req * scaling)
        else:
            w_req = default_width

        if h_phys > avail_h - 20:
            h_phys = max(int(700 * scaling), avail_h - 20)
            h_req = max(700, int(h_phys / scaling))
            h_phys = int(h_req * scaling)
        else:
            h_req = default_height

        x = avail_x + max(0, (avail_w - w_phys) // 2)
        y = avail_y + max(0, (avail_h - h_phys) // 2)

        self.geometry(f"{w_req}x{h_req}+{x}+{y}")

    # NẠP VÀ LƯU CẤU HÌNH
    def load_config(self):
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        cfg.update(loaded)
            except Exception:
                pass
        if os.path.exists(LOCAL_CONFIG_FILE):
            try:
                with open(LOCAL_CONFIG_FILE, "r", encoding="utf-8") as f:
                    local_loaded = json.load(f)
                    if isinstance(local_loaded, dict):
                        cfg.update(local_loaded)
            except Exception:
                pass
        if not str(cfg.get("verify_code", "")).strip():
            cfg["verify_code"] = os.environ.get("EZVIZ_VERIFY_CODE", "").strip()
        if not str(cfg.get("web_server_url", "")).strip() and os.environ.get("EV_SERVER_URL"):
            cfg["web_server_url"] = os.environ["EV_SERVER_URL"].strip()
        if not str(cfg.get("web_device_token", "")).strip() and os.environ.get("EV_DEVICE_TOKEN"):
            cfg["web_device_token"] = os.environ["EV_DEVICE_TOKEN"].strip()
        if not str(cfg.get("esp_lan_ip", "")).strip() and os.environ.get("SEPCS_ESP32_LAN_IP"):
            cfg["esp_lan_ip"] = os.environ["SEPCS_ESP32_LAN_IP"].strip()

        cfg.update(self._normalize_ip_profiles(cfg, get_local_ipv4_list()))
        cfg["stream_type"] = "main"
        return cfg

    @staticmethod
    def _normalize_ip_profiles(cfg: dict, local_ips) -> dict:
        """21/12: 3 che do Hotspot / Nhà / Trường (bo tang). Tra ve ip_presets, active_ip_profile, camera_ip."""
        presets = copy.deepcopy(DEFAULT_IP_PRESETS)
        if isinstance(cfg.get("ip_presets"), dict):
            for k, v in cfg["ip_presets"].items():
                v = str(v or "").strip()
                if k in presets and v:
                    presets[k] = v
        # cau hinh cu: IP Nha dang tro vao hotspot -> chuyen sang muc Hotspot
        if profile_for_ip(presets["Nhà"]) == "Hotspot":
            presets["Hotspot"] = presets["Nhà"]
            presets["Nhà"] = DEFAULT_IP_PRESETS["Nhà"]
        active = auto_pick_profile(str(cfg.get("active_ip_profile") or ""), local_ips)
        cfg.pop("school_floor", None)
        cfg.pop("school_floor_ips", None)

        esp_ips = copy.deepcopy(DEFAULT_ESP_LAN_IPS)
        if isinstance(cfg.get("esp_lan_ips"), dict):
            for k, v in cfg["esp_lan_ips"].items():
                v = str(v or "").strip()
                if k in esp_ips and v:
                    esp_ips[k] = v
        else:
            # cau hinh cu chi co 1 IP ESP32 -> dat vao dung che do theo dai mang cua IP do
            old_esp = str(cfg.get("esp_lan_ip") or "").strip()
            old_prof = profile_for_ip(old_esp.split(":")[0]) if old_esp else None
            if old_prof:
                esp_ips[old_prof] = old_esp
        return {"ip_presets": presets, "active_ip_profile": active, "camera_ip": presets.get(active, ""),
                "esp_lan_ips": esp_ips, "esp_lan_ip": esp_ips.get(active, "")}

    def _profile_to_ui_label(self, profile_name: str) -> str:
        return profile_name if profile_name in IP_PROFILE_NAMES else "Nhà"

    def _ui_label_to_profile(self, ui_label: str) -> str:
        return str(ui_label) if str(ui_label) in IP_PROFILE_NAMES else "Nhà"

    def _current_profile(self) -> str:
        if hasattr(self, "seg_ip_profile"):
            return self._ui_label_to_profile(self.seg_ip_profile.get())
        return self._ui_label_to_profile(self.config.get("active_ip_profile", "Nhà"))

    def _get_active_location_tag(self) -> str:
        return self._current_profile()

    def _discover_camera_for_profile(self, timeout: float, rtsp_port: int):
        """Quet camera CHI trong dai mang cuc bo cua che do dang chon (Hotspot/Nhà/Trường)."""
        prof = self._current_profile()
        local_ip = local_ip_for_profile(prof)
        if not local_ip:
            return None, None
        return discover_ezviz_camera_ip(timeout=timeout, rtsp_port=rtsp_port,
                                        extra_ips=self._camera_scan_hints(), local_ip=local_ip)

    def _sync_web_bridge_inputs(self):
        if hasattr(self, "entry_esp_ip"):
            esp_val = self.entry_esp_ip.get().strip()
            self.config["esp_lan_ip"] = esp_val
            self.config.setdefault("esp_lan_ips", copy.deepcopy(DEFAULT_ESP_LAN_IPS))[self._current_profile()] = esp_val
        if getattr(self, "web_bridge", None) is not None:
            self.web_bridge.configure(
                server_url=str(self.config.get("web_server_url", "") or ""),
                device_token=str(self.config.get("web_device_token", "") or ""),
                esp_lan_ip=esp_host_for_link(self.config.get("esp_lan_ip", "")),
                enable_direct_esp=bool(self.config.get("esp_edge_enabled", True)),
            )

    def _write_split_configs(self):
        public_cfg = copy.deepcopy(self.config)
        local_cfg = {
            "verify_code": str(public_cfg.get("verify_code", "") or ""),
            "web_server_url": str(public_cfg.get("web_server_url", "") or ""),
            "web_device_token": str(public_cfg.get("web_device_token", "") or ""),
            "esp_lan_ip": str(public_cfg.get("esp_lan_ip", "") or ""),
            "esp_lan_ips": dict(public_cfg.get("esp_lan_ips") or DEFAULT_ESP_LAN_IPS),
        }
        public_cfg["verify_code"] = ""
        public_cfg["web_server_url"] = ""
        public_cfg["esp_lan_ip"] = ""
        public_cfg.pop("esp_lan_ips", None)
        public_cfg.pop("web_device_token", None)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(public_cfg, f, indent=4, ensure_ascii=False)
        with open(LOCAL_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(local_cfg, f, indent=4, ensure_ascii=False)

    def _persist_config_silent(self):
        try:
            if hasattr(self, "entry_code"):
                self.config["verify_code"] = self.entry_code.get().strip()
            self._sync_web_bridge_inputs()
            self._write_split_configs()
        except Exception:
            pass

    def _sync_active_profile_ip(self):
        """Đồng bộ IP trong ô nhập vào đúng chế độ đang chọn và cập nhật nhãn hiển thị."""
        ip_val = self.entry_ip.get().strip()
        prof = self._current_profile()
        presets = self.config.setdefault("ip_presets", copy.deepcopy(DEFAULT_IP_PRESETS))
        if ip_val:
            presets[prof] = ip_val
            self.config["camera_ip"] = ip_val
        self.config["active_ip_profile"] = prof
        self._update_ip_presets_summary()
        self._update_stream_info_label()

    def _ip_presets_summary_text(self) -> str:
        presets = self.config.get("ip_presets", DEFAULT_IP_PRESETS)
        parts = []
        for prof in IP_PROFILE_NAMES:
            ip = presets.get(prof, "") or "chưa có"
            mark = "" if local_ip_for_profile(prof) else " (máy chưa có mạng này)"
            parts.append(f"{prof}: {ip}{mark}")
        return "  |  ".join(parts)

    def _update_ip_presets_summary(self):
        if hasattr(self, "lbl_ip_presets_summary"):
            self.lbl_ip_presets_summary.configure(text=self._ip_presets_summary_text())

    def _update_stream_info_label(self):
        if not hasattr(self, "lbl_stream_info"):
            return
        mode = self.seg_source.get() if hasattr(self, "seg_source") else "EZVIZ RTSP"
        if mode == "Webcam PC":
            self.lbl_stream_info.configure(text="Luồng: Webcam PC (Local)")
        else:
            ip = self.entry_ip.get().strip() if hasattr(self, "entry_ip") else self.config.get("camera_ip", "192.168.1.139")
            port = (self.entry_port.get().strip() or "554") if hasattr(self, "entry_port") else str(self.config.get("rtsp_port", 554))
            loc_tag = self._get_active_location_tag()
            self.lbl_stream_info.configure(text=f"[{loc_tag}] rtsp://{ip}:{port}/h264/ch1/main (1080p)")

    def on_ip_profile_change(self, ui_label: str):
        """Chuyển giữa Hotspot / Nhà / Trường (chỉ cho đổi khi đã ngắt kết nối camera để tránh bấm nhầm làm lỗi luồng)."""
        if self.is_connected or getattr(self, "_is_connecting", False):
            if hasattr(self, "seg_ip_profile"):
                self.seg_ip_profile.set(self._profile_to_ui_label(self.config.get("active_ip_profile", "Nhà")))
            return

        new_prof = self._ui_label_to_profile(ui_label)
        old_prof = self.config.get("active_ip_profile", "Nhà")
        presets = self.config.setdefault("ip_presets", copy.deepcopy(DEFAULT_IP_PRESETS))

        curr_entry_ip = self.entry_ip.get().strip()
        if curr_entry_ip and old_prof != new_prof and old_prof in IP_PROFILE_NAMES:
            presets[old_prof] = curr_entry_ip

        esp_ips = self.config.setdefault("esp_lan_ips", copy.deepcopy(DEFAULT_ESP_LAN_IPS))
        if hasattr(self, "entry_esp_ip") and old_prof in IP_PROFILE_NAMES and old_prof != new_prof:
            cur_esp = self.entry_esp_ip.get().strip()
            if cur_esp:
                esp_ips[old_prof] = cur_esp

        self.config["active_ip_profile"] = new_prof
        target_ip = presets.get(new_prof, "")
        self.config["camera_ip"] = target_ip
        self.entry_ip.delete(0, "end")
        if target_ip:
            self.entry_ip.insert(0, target_ip)
        if hasattr(self, "entry_esp_ip"):
            self.entry_esp_ip.delete(0, "end")
            self.entry_esp_ip.insert(0, esp_ips.get(new_prof, DEFAULT_ESP_LAN_IPS.get(new_prof, "")))

        self._update_ip_presets_summary()
        self._update_stream_info_label()
        self._persist_config_silent()

    def _apply_discovered_camera_ip(self, found_ip: str) -> str:
        """Lưu IP camera vừa quét được vào đúng chế độ mạng của IP đó và cập nhật giao diện."""
        presets = self.config.setdefault("ip_presets", copy.deepcopy(DEFAULT_IP_PRESETS))
        target_prof = profile_for_ip(found_ip) or self._current_profile()
        self.config["active_ip_profile"] = target_prof
        self.config["camera_ip"] = found_ip
        presets[target_prof] = found_ip

        if hasattr(self, "seg_ip_profile"):
            prev_st = self.seg_ip_profile.cget("state")
            self.seg_ip_profile.configure(state="normal")
            self.seg_ip_profile.set(self._profile_to_ui_label(target_prof))
            self.seg_ip_profile.configure(state=prev_st)
        if hasattr(self, "entry_ip"):
            prev_ip_st = self.entry_ip.cget("state")
            self.entry_ip.configure(state="normal")
            self.entry_ip.delete(0, "end")
            self.entry_ip.insert(0, found_ip)
            self.entry_ip.configure(state=prev_ip_st)
        self._update_ip_presets_summary()
        self._update_stream_info_label()
        self._persist_config_silent()
        return target_prof

    def scan_camera_ip_async(self):
        """Quét IP camera EZVIZ trong mạng cục bộ của chế độ đang chọn (Hotspot / Nhà / Trường) và lưu lại."""
        if hasattr(self, "btn_scan_ip"):
            self.btn_scan_ip.configure(text="...", state="disabled")
        prof = self._current_profile()

        def _worker():
            try:
                port_int = int(self.entry_port.get().strip() or self.config.get("rtsp_port", "554"))
            except Exception:
                port_int = 554
            has_net = bool(local_ip_for_profile(prof))
            found_ip, model = self._discover_camera_for_profile(timeout=2.2, rtsp_port=port_int)

            def _apply():
                if hasattr(self, "btn_scan_ip"):
                    self.btn_scan_ip.configure(text="Quét", state="normal")
                if found_ip:
                    loc_desc = self._apply_discovered_camera_ip(found_ip)
                    self.show_toast(
                        "Đã Tìm Thấy Camera",
                        f"Đã tìm thấy {model} tại IP: {found_ip}\nĐã cập nhật vào chế độ [{loc_desc}]!"
                    )
                elif not has_net:
                    self.show_toast(
                        "Máy Chưa Có Mạng Này",
                        f"Máy tính chưa nối mạng của chế độ [{prof}].\n"
                        + ("Hãy bật Mobile Hotspot của Windows." if prof == "Hotspot" else "Hãy nối Wi-Fi tương ứng rồi quét lại.")
                    )
                else:
                    self.show_toast(
                        "Không Tìm Thấy Camera",
                        f"Không quét thấy camera EZVIZ trong mạng [{prof}].\nHãy kiểm tra camera đã cắm nguồn và vào đúng mạng này."
                    )

            self._safe_after(0, _apply)

        self._ai_thread = threading.Thread(target=_worker, daemon=True)
        self._ai_thread.start()

    def _safe_after(self, delay_ms: int, fn):
        if not getattr(self, "is_app_running", True):
            return
        try:
            self.after(delay_ms, fn)
        except Exception:
            pass

    def save_config(self):
        self._sync_active_profile_ip()
        self._sync_web_bridge_inputs()
        port_raw = self.entry_port.get().strip() or "554"
        self.config["rtsp_port"] = int(port_raw) if port_raw.isdigit() else 554
        self.config["verify_code"] = self.entry_code.get().strip()
        self.config["stream_type"] = "main"
        self.config["source_mode"] = "rtsp" if self.seg_source.get() != "Webcam PC" else "webcam"
        self.config["enable_osd"] = bool(self.switch_osd.get())
        if hasattr(self, "switch_show_cable_wire"):
            self.config["show_cable_wire"] = bool(self.switch_show_cable_wire.get())
        if hasattr(self, "switch_show_car_detect"):
            self.config["show_car_detect"] = bool(self.switch_show_car_detect.get())
        if hasattr(self, "switch_show_charging_port"):
            self.config["show_charging_port"] = bool(self.switch_show_charging_port.get())
        if hasattr(self, "switch_show_charging_gun"):
            self.config["show_charging_gun"] = bool(self.switch_show_charging_gun.get())
        if hasattr(self, "switch_show_ev_chargers"):
            self.config["show_ev_chargers"] = bool(self.switch_show_ev_chargers.get())
        for _osd_key in OVERLAY_DEFAULTS:
            _sw = getattr(self, f"switch_{_osd_key}", None)
            if _sw is not None:
                self.config[_osd_key] = bool(_sw.get())
        if hasattr(self, "switch_auto_lock"):
            self.config["auto_lock"] = bool(self.switch_auto_lock.get())
        self.config["slots_locked"] = bool(getattr(self, "is_slots_locked", False))

        try:
            self._write_split_configs()
            loc_tag = self._get_active_location_tag()
            ip_val = self.config.get("camera_ip", "")
            self.show_toast("Thành công", f"Đã lưu cấu hình [{loc_tag}: {ip_val}] và đồng bộ SEPCS")
        except Exception as e:
            messagebox.showerror("Lỗi", f"Không thể lưu cấu hình: {e}")

    def load_slots(self):
        if os.path.exists(SLOTS_FILE):
            try:
                with open(SLOTS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for k in DEFAULT_SLOTS:
                        if k in data:
                            pts = data[k].get("points", [])
                            if len(pts) == 4:
                                data[k]["points"] = order_quad_corners(pts, as_int=True)
                            data[k]["temp"] = DEFAULT_SLOTS[k]["temp"]
                            data[k]["status"] = DEFAULT_SLOTS[k]["status"]
                            data[k]["occupied"] = False
                            data[k]["alignment"] = "NONE"
                            data[k]["cable_state"] = "NONE"
                            data[k]["cable_connected"] = False
                            data[k]["cable_charger"] = None
                            data[k]["encroached_by"] = None
                    return data
            except Exception:
                pass
        return copy.deepcopy(DEFAULT_SLOTS)

    def save_slots(self):
        try:
            serializable = {}
            for k, v in self.slots.items():
                serializable[k] = {
                    "points": v.get("points", []),
                    "temp": float(v.get("temp", 0.0) or 0.0),
                    "status": str(v.get("status", "STANDBY")),
                    "occupied": bool(v.get("occupied", False)),
                    "alignment": str(v.get("alignment", "NONE")),
                }
            with open(SLOTS_FILE, "w", encoding="utf-8") as f:
                json.dump(serializable, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    def load_ev_chargers(self):
        if os.path.exists(EV_CHARGERS_FILE):
            try:
                with open(EV_CHARGERS_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return copy.deepcopy(DEFAULT_EV_CHARGERS)

    def save_ev_chargers(self):
        try:
            with open(EV_CHARGERS_FILE, "w", encoding="utf-8") as f:
                json.dump(self.ev_chargers, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    def load_barrier_config(self):
        slots_pts = {
            k: v.get("points", [])
            for k, v in (getattr(self, "slots", None) or {}).items()
            if len(v.get("points", [])) == 4
        }
        default_cfg = (
            get_default_barrier_config(slots_pts)
            if get_default_barrier_config is not None
            else {"enabled": True, "p1": [420, 75], "p2": [420, 295], "flip_side": False}
        )
        if os.path.exists(BARRIER_CONFIG_FILE):
            try:
                with open(BARRIER_CONFIG_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    default_cfg.update(loaded)
            except Exception:
                pass
        return default_cfg

    def save_barrier_config(self):
        try:
            cfg = self.barrier_controller.config if getattr(self, "barrier_controller", None) is not None else self.barrier_config
            with open(BARRIER_CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    # AI AUTO-TRACKING CHẠY NỀN
    def _clear_paused_detection_state(self, status_text: str, text_color: str = "#94a3b8"):
        """Xóa sạch trạng thái nhận diện tạm thời khi chưa thấy đối tượng hoặc bị vật cản che khuất."""
        for k in self.slots:
            if self.slots[k].get("status") not in ("WARN_OVERHEAT", "DANGER_OVERHEAT"):
                self.slots[k]["occupied"] = False
                self.slots[k]["alignment"] = "NONE"
                self.slots[k]["cable_state"] = "NONE"
                self.slots[k]["cable_connected"] = False
                self.slots[k]["cable_charger"] = None
                self.slots[k]["encroached_by"] = None
                self.slots[k]["temp"] = 0.0
                self.slots[k]["status"] = "STANDBY"
                self.slots[k]["settling"] = False
                self.slots[k]["car_box"] = None
                self.slots[k]["car_quad"] = None
                self.slots[k]["car_bbox"] = None
                self.slots[k]["car_det_score"] = 0.0
                self.slots[k]["car_contour"] = None
                self.slots[k]["car_centroid"] = None
                self.slots[k]["car_slot_iou"] = 0.0
                self.slots[k]["car_in_slot_ratio"] = 0.0
                self.slots[k]["car_ang_dev"] = 0.0
        if hasattr(self, "lbl_ai_status"):
            self.lbl_ai_status.configure(text=status_text, text_color=text_color)
        self.update_telemetry_cards()

    def _camloss_hold_tick(self) -> None:
        """22/12: mat tin hieu camera (khong co khung moi) -> trong OCCLUSION_HOLD_SEC gui lai ket qua cuoi moi 0.5s
        (Web / ESP32 giu nguyen trang thai, khong nhay); qua han thi ngung gui de Hub / ESP32 xu ly mat camera nhu cu."""
        t0 = getattr(self, "_last_new_frame_t", None)
        lp = getattr(self, "_last_pub", None)
        if t0 is None or lp is None:
            return
        now = time.monotonic()
        gap = now - t0
        if gap < 1.0:
            return
        if gap < OCCLUSION_HOLD_SEC:
            if now - getattr(self, "_camloss_pub_t", 0.0) >= 0.5:
                self._camloss_pub_t = now
                self._publish_web_bridge_direct(lp[0], lp[1], None, occluded=False, barrier_state=lp[2])
            if not getattr(self, "_camloss_shown", False):
                self._camloss_shown = True
                self.after(0, lambda: hasattr(self, "lbl_ai_status") and self.lbl_ai_status.configure(
                    text="MẤT TÍN HIỆU CAMERA — đang giữ kết quả nhận diện gần nhất", text_color="#f59e0b"))
        else:
            # 22/12: qua OCCLUSION_HOLD_SEC -> BAO NGAY cho Hub / ESP32 "Camera khong kha dung" (co occluded) -> ESP32 tran 50% PWM ngay,
            # khong phai cho them CAM_LINK_TIMEOUT 15s nua.
            if now - getattr(self, "_camloss_pub_t", 0.0) >= 0.5:
                self._camloss_pub_t = now
                self._publish_web_bridge_direct({}, lp[1], None, occluded=True)
            if getattr(self, "_camloss_shown", False) is not None:
                self._camloss_shown = None
                self.after(0, lambda: hasattr(self, "lbl_ai_status") and self.lbl_ai_status.configure(
                    text="MẤT TÍN HIỆU CAMERA — quá 10s, ESP32 xác nhận 5s rồi giảm tối đa 50% PWM", text_color="#ef4444"))

    def _occlusion_hold_tick(self, scene_ok) -> bool:
        """22/12 (yeu cau nguoi dung): camera bi che -> GIU NGUYEN ket qua nhan dien hien tai (khong xoa khoa xe /
        cam-rut, gui lai ket qua cuoi len Hub/ESP32) toi OCCLUSION_HOLD_SEC. True = dang giu (bo qua khung nay)."""
        if self.scene_has_parking_lot or scene_ok:
            self._occl_since = None
            self._occl_hold_shown = False
            return False
        now = time.monotonic()
        if getattr(self, "_occl_since", None) is None:
            self._occl_since = now
        lp = getattr(self, "_last_pub", None)
        if lp is None:
            self._occl_hold_shown = False
            return False
        if now - self._occl_since >= OCCLUSION_HOLD_SEC:
            # 22/12 (yeu cau nguoi dung): qua 10s -> BAO "Camera khong kha dung" (ESP32 xac nhan 5s -> giam dan 50%, sac
            # tiep toi day) nhung KHONG xoa khoa xe / cam-rut -> co Camera lai la chay tiep, ESP32 tra lai cong suat.
            if now - getattr(self, "_occl_pub_t", 0.0) >= 0.5:
                self._occl_pub_t = now
                self._publish_web_bridge_direct({}, lp[1], None, occluded=True)
            if getattr(self, "_occl_hold_shown", False) != "expired":
                self._occl_hold_shown = "expired"
                self.after(0, lambda: hasattr(self, "lbl_ai_status") and self.lbl_ai_status.configure(
                    text="CAMERA BỊ CHE — quá 10s, ESP32 giảm dần 50% (vẫn giữ nhận diện)", text_color="#ef4444"))
            return True
        self._publish_web_bridge_direct(lp[0], lp[1], None, occluded=False, barrier_state=lp[2])
        if not getattr(self, "_occl_hold_shown", False):
            self._occl_hold_shown = True
            self.after(0, lambda: hasattr(self, "lbl_ai_status") and self.lbl_ai_status.configure(
                text="CAMERA BỊ CHE — đang giữ kết quả nhận diện gần nhất", text_color="#f59e0b"))
        return True

    def _publish_web_bridge_direct(
        self,
        committed_res: Dict[str, Any],
        slot_pts_dict: Dict[str, Any],
        live_frame: Any = None,
        *,
        occluded: bool = False,
        barrier_state: Any = None,
    ) -> None:
        """Đẩy trực tiếp kết quả đã chốt từ luồng AI sang SepcsWebBridge (KHÔNG phải chờ vòng lặp UI Tkinter)."""
        if not occluded and committed_res:
            # 22/12 (yeu cau nguoi dung): MO LAI Camera AI -> dung trang thai DA LUU (khong gui o trong lam ESP32 sut 0%)
            committed_res, occluded = startup_state_merge(getattr(self, "_startup_state", None), committed_res,
                                                          time.monotonic())
            # 22/12: luu ket qua cuoi -> bi che camera thi GUI LAI ket qua nay (khong nhay ve trong)
            self._last_pub = (committed_res, slot_pts_dict, barrier_state, time.monotonic())
            if not occluded and time.monotonic() - getattr(self, "_state_save_t", 0.0) >= 1.0:
                self._state_save_t = time.monotonic()
                save_detection_state(committed_res)
        bridge = getattr(self, "web_bridge", None)
        if bridge is None:
            return
        if not (
            self.is_connected
            or bool(getattr(self, "demo_overrides", None))
            or bool(getattr(self, "var_pccc", False))
        ):
            return
        demo_ov = set(getattr(self, "demo_overrides", set()))
        payload_slots: Dict[str, Any] = {}
        for slot_name in ("Slot 1", "Slot 2", "Slot 3", "Slot 4"):
            base_info = self.slots.get(slot_name, {}) if isinstance(getattr(self, "slots", None), dict) else {}
            if slot_name in demo_ov:
                payload_slots[slot_name] = dict(base_info)
                continue
            r = committed_res.get(slot_name) if isinstance(committed_res, dict) else None
            if r is not None:
                is_occ = bool(r.get("occupied", False))
                align = str(r.get("alignment", "NONE") or "NONE") if is_occ else "NONE"
                c_state = str(r.get("cable_state", "NONE") or "NONE") if (is_occ and align == "ALIGNED") else "NONE"
                is_conn = (c_state == "CONNECTED")
                payload_slots[slot_name] = {
                    "points": slot_pts_dict.get(slot_name, base_info.get("points", [])),
                    "occupied": is_occ,
                    "alignment": align,
                    "cable_state": c_state,
                    "cable_connected": is_conn,
                    "cable_charger": r.get("cable_charger") if is_conn else None,
                    "encroached_by": None if is_occ else r.get("encroached_by"),
                    "car_det_score": float(r.get("det_score", r.get("confidence", 0.0))) if is_occ else 0.0,
                    "settling": bool(r.get("settling", False)),
                }
            else:
                payload_slots[slot_name] = dict(base_info)

        need_snap = (not occluded) and any(
            bool(info.get("occupied", False))
            and str(info.get("alignment", "NONE") or "NONE").upper() in ("TILTED", "MISALIGNED")
            for info in payload_slots.values()
        )
        if barrier_state is None:
            with self._barrier_lock:
                barrier_state = dict(self.latest_barrier_state) if isinstance(self.latest_barrier_state, dict) else None
        self._last_direct_pub = time.monotonic()   # 22/12: luong AI dang gui -> luong giao dien KHONG gui de (chong nhay)
        bridge.publish(
            payload_slots,
            is_locked=bool(self.is_slots_locked or demo_ov),
            occluded=bool(occluded),
            pccc_alarm=bool(getattr(self, "var_pccc", False)),
            gate_occupied=bool(getattr(self, "gate_occupied", False)),
            live_frame=(live_frame if need_snap else None),
            barrier_state=barrier_state,
        )

    def start_background_ai_thread(self):
        """Khởi động luồng AI chạy ngầm độc lập: Event-driven + Master ROI + Reducto Diff Gate + Direct WebBridge."""
        def _worker():
            prev_gray_small = None
            last_ai_frame_id = -1
            prev_has_aligned_car = True
            last_reported_waiting = None

            while self.is_app_running:
                if self.is_connected and self.stream_thread is not None:
                    frame_copy = None
                    if hasattr(self.stream_thread, "wait_if_new"):
                        got_new, f_new, new_fid = self.stream_thread.wait_if_new(last_ai_frame_id, timeout=0.02)
                        if got_new and f_new is not None:
                            frame_copy = f_new
                            last_ai_frame_id = new_fid
                    else:
                        with self._raw_frame_lock:
                            if self.current_raw_frame is not None:
                                curr_fid = getattr(self.stream_thread, "frame_id", -1)
                                if curr_fid != last_ai_frame_id:
                                    frame_copy = self.current_raw_frame.copy()
                                    last_ai_frame_id = curr_fid

                    if frame_copy is not None:
                        self._last_new_frame_t = time.monotonic()
                        if getattr(self, "_camloss_shown", False) is not False:   # co hinh lai -> bo canh bao
                            self._camloss_shown = False
                            self.after(0, lambda: hasattr(self, "lbl_ai_status") and self.lbl_ai_status.configure(
                                text="● AI: ĐÃ KHÓA 4 Ô ĐỖ - ĐANG GIÁM SÁT XE", text_color="#10b981"))
                    else:
                        self._camloss_hold_tick()   # mat tin hieu camera: gui lai ket qua cuoi toi 15s

                    if frame_copy is not None:
                        try:
                            if not self.is_slots_locked:
                                prev_has_aligned_car = True
                                if prev_gray_small is not None:
                                    prev_gray_small = None
                                if self.roi_pipeline is not None:
                                    self.roi_pipeline.reset()
                                if self.state_stabilizer is not None:
                                    with self._stabilizer_lock:
                                        self.state_stabilizer.reset()
                                with self._cable_osd_lock:
                                    self.detected_cables_osd = {
                                        "plug_markers": [],
                                        "plug_labels": [],
                                    }

                                scene_ok, _ = check_parking_scene_visible(frame_copy, None)
                                detected = (
                                    auto_detect_parking_slots(frame_copy, allow_fallback=False)
                                    if scene_ok else None
                                )
                                if detected and len(detected) == 4:
                                    self._target_missing_streak = 0
                                    self._scene_initialized = True
                                    self.scene_has_parking_lot = True
                                    last_reported_waiting = False
                                    self.after(0, lambda d=detected: self._process_calibration_frame(d))
                                    if self._is_ev_detection_enabled():
                                        detected_ev = auto_detect_ev_chargers(frame_copy, detected, allow_fallback=False)
                                        if detected_ev:
                                            self.after(0, lambda dev=detected_ev: self._apply_detected_ev_chargers(dev))
                                else:
                                    self._target_missing_streak += 1
                                    if (not self.has_detected_target) or (self._target_missing_streak >= CALIB_MISSING_RESET_FRAMES):
                                        self.has_detected_target = False
                                        self.scene_has_parking_lot = False
                                        self._scene_initialized = True
                                        self.calib_start_time = None
                                        self.calib_stable_streak = 0
                                        self.prev_calib_slots = None
                                        self.calib_history_slots = []
                                        self.calib_history_ev = []
                                        if last_reported_waiting is not True:
                                            last_reported_waiting = True
                                            self.after(
                                                0,
                                                lambda: self._clear_paused_detection_state(
                                                    "● AI: Tạm dừng • Chưa thấy đối tượng sa bàn 4 ô"
                                                ),
                                            )
                                time.sleep(0.02)

                            elif self.car_detector is not None and self.slots:
                                slot_pts_dict = {
                                    k: v.get("points", [])
                                    for k, v in self.slots.items()
                                    if len(v.get("points", [])) == 4
                                }
                                if slot_pts_dict:
                                    ev_pts_dict = {
                                        k: v.get("points", [])
                                        for k, v in self.ev_chargers.items()
                                        if len(v.get("points", [])) >= 4
                                    } if self.ev_chargers else {}

                                    h_f, w_f = frame_copy.shape[:2]
                                    gate_pts = (
                                        derive_gate_quad(slot_pts_dict, h_f, w_f, self.config.get("gate_points"))
                                        if derive_gate_quad is not None else None
                                    )
                                    now_mono = time.monotonic()

                                    if self.roi_pipeline is not None:
                                        with self._stabilizer_lock:
                                            committed_res, osd_payload, scene_ok, roi_prof = self.roi_pipeline.process_frame(
                                                frame_copy,
                                                slot_pts_dict,
                                                ev_pts_dict,
                                                self.state_stabilizer,
                                                now=now_mono,
                                                gate_pts=gate_pts,
                                            )

                                        prev_visible = self.scene_has_parking_lot
                                        if not self._scene_initialized:
                                            self._scene_initialized = True
                                            self.scene_has_parking_lot = scene_ok
                                            self._scene_absent_streak = 0 if scene_ok else 3
                                            self._scene_present_streak = 2 if scene_ok else 0
                                        elif scene_ok:
                                            self._scene_absent_streak = 0
                                            self._scene_present_streak += 1
                                            if not self.scene_has_parking_lot and self._scene_present_streak >= 2:
                                                self.scene_has_parking_lot = True
                                        else:
                                            self._scene_present_streak = 0
                                            self._scene_absent_streak += 1
                                            if self.scene_has_parking_lot and self._scene_absent_streak >= 3:
                                                self.scene_has_parking_lot = False

                                        if self._occlusion_hold_tick(scene_ok):   # bi che: giu ket qua cuoi
                                            last_reported_waiting = True
                                            time.sleep(0.1)
                                            continue
                                        if not self.scene_has_parking_lot:
                                            prev_has_aligned_car = True
                                            self.roi_pipeline.reset()
                                            if self.barrier_controller is not None:
                                                with self._barrier_lock:
                                                    self.barrier_controller.reset_tracking()
                                                    self.latest_barrier_state = self.barrier_controller._build_idle_result()
                                            if self.state_stabilizer is not None:
                                                with self._stabilizer_lock:
                                                    self.state_stabilizer.reset()
                                            if hasattr(self, "cable_detector") and self.cable_detector is not None:
                                                self.cable_detector.reset_port_anchors()
                                            self.pp_osd = {}
                                            self._pp_cnt = {}
                                            self._occ_lock = {}
                                            if getattr(self, "_car_lock", None) is not None:
                                                self._car_lock = ppl.CarFrameLock()   # o thay doi -> mo khoa khung xe
                                            if self._pp_tracker is not None:
                                                self._pp_tracker.reset()
                                            with self._cable_osd_lock:
                                                self.detected_cables_osd = {
                                                    "connected": [],
                                                    "in_slot_unplugged": [],
                                                    "outside_unplugged": [],
                                                    "plug_markers": [],
                                                    "port_markers": [],
                                                    "plug_labels": [],
                                                }
                                            self._publish_web_bridge_direct({}, slot_pts_dict, None, occluded=True)
                                            if prev_visible or last_reported_waiting is not True:
                                                last_reported_waiting = True
                                                self.after(
                                                    0,
                                                    lambda: self._clear_paused_detection_state(
                                                        "CẢNH BÁO: VẬT CẢN CHE KHUẤT CAMERA!",
                                                        text_color="#f59e0b",
                                                    ),
                                                )
                                            time.sleep(0.04)
                                            continue

                                        if not scene_ok:
                                            continue

                                        if (not prev_visible) or last_reported_waiting is True:
                                            last_reported_waiting = False
                                            self.after(
                                                0,
                                                lambda: (
                                                    self.lbl_ai_status.configure(
                                                        text="● AI: ĐÃ KHÓA 4 Ô ĐỖ - ĐANG GIÁM SÁT XE",
                                                        text_color="#10b981",
                                                    ),
                                                    self.update_telemetry_cards(),
                                                ),
                                            )

                                        barrier_res = None
                                        if self.barrier_controller is not None:
                                            occ_slots_cnt = sum(
                                                1 for v in committed_res.values() if bool(v.get("occupied", False))
                                            )
                                            with self._barrier_lock:
                                                if bool(self.barrier_controller.config.get("auto_snap_zones_once", False)):
                                                    snap_res = self.barrier_controller.auto_detect_barrier_zones(
                                                        frame_copy, slot_pts_dict, ev_pts_dict, auto_lock=True
                                                    )
                                                    self.barrier_config = dict(self.barrier_controller.config)
                                                    self.save_barrier_config()
                                                    print(
                                                        f"[BARIE] Tu dong bam 2 o Truoc/Sau: "
                                                        f"Truoc={snap_res.get('found_before')}, Sau={snap_res.get('found_after')} (DA KHOA)"
                                                    )
                                                    self.after(0, self._sync_barrier_lock_ui)
                                                esp_gate_now = None
                                                locked_slots_cnt = 0
                                                if self._is_esp_edge_fresh():
                                                    _ed = self.latest_esp_edge_data or {}
                                                    _act = _ed.get("actuators") if isinstance(_ed.get("actuators"), dict) else {}
                                                    _g = str(_act.get("gate", "") or "").upper()
                                                    if _g in ("OPEN", "CLOSED"):
                                                        esp_gate_now = _g
                                                    locked_slots_cnt = self._count_fault_locked_empty_slots(_ed, committed_res)
                                                barrier_res = self.barrier_controller.update(
                                                    frame_copy,
                                                    slot_pts_dict,
                                                    ev_pts_dict,
                                                    occupied_slots_count=occ_slots_cnt,
                                                    locked_slots_count=locked_slots_cnt,
                                                    pccc_alarm=bool(getattr(self, "var_pccc", False)),
                                                    now=now_mono,
                                                    esp_gate_state=esp_gate_now,
                                                )
                                                self.latest_barrier_state = barrier_res

                                        bar_cars_cnt = 0
                                        if isinstance(barrier_res, dict):
                                            bar_cars_cnt = (
                                                int(barrier_res.get("beforeCount", 0) or 0)
                                                + int(barrier_res.get("underCount", 0) or 0)
                                                + int(barrier_res.get("afterCount", 0) or 0)
                                            )
                                        drift_interval = 0.8 if self._drift_confirm_streak > 0 else 6.0
                                        if (
                                            occ_slots_cnt == 0
                                            and bar_cars_cnt == 0
                                            and len(slot_pts_dict) == 4
                                            and (now_mono - self._last_drift_check_mono) >= drift_interval
                                        ):
                                            self._last_drift_check_mono = now_mono
                                            probe_slots = auto_detect_parking_slots(frame_copy, allow_fallback=False)
                                            if probe_slots and len(probe_slots) == 4:
                                                shift_px = self._compute_slots_mean_shift(slot_pts_dict, probe_slots)
                                                if shift_px >= 10.0:
                                                    stable_with_prev = (
                                                        self._pending_drift_slots is not None
                                                        and self._compute_slots_mean_shift(self._pending_drift_slots, probe_slots) <= 6.5
                                                    )
                                                    if stable_with_prev:
                                                        self._drift_confirm_streak += 1
                                                    else:
                                                        self._drift_confirm_streak = 1
                                                    self._pending_drift_slots = probe_slots

                                                    if self._drift_confirm_streak >= 2:
                                                        self._drift_confirm_streak = 0
                                                        self._pending_drift_slots = None
                                                        probe_ev = (
                                                            auto_detect_ev_chargers(frame_copy, probe_slots, allow_fallback=False)
                                                            if self._is_ev_detection_enabled()
                                                            else None
                                                        )
                                                        if self.barrier_controller is not None:
                                                            with self._barrier_lock:
                                                                self.barrier_controller.reproject_and_resnap_to_slots(
                                                                    frame_copy,
                                                                    probe_slots,
                                                                    probe_ev or ev_pts_dict,
                                                                    auto_lock=True,
                                                                )
                                                                self.barrier_config = dict(self.barrier_controller.config)
                                                                self.latest_barrier_state = self.barrier_controller._build_idle_result()
                                                        if self.roi_pipeline is not None:
                                                            self.roi_pipeline.reset()
                                                        print(
                                                            f"[AUTO-DRIFT] Phat hien camera xe dich ({shift_px:.1f}px) -> "
                                                            "tu dong bam sat lai 4 o do + 2 tru EV + Barie!"
                                                        )
                                                        self.after(
                                                            0,
                                                            lambda ps=probe_slots, pev=probe_ev, spx=shift_px: self._apply_auto_realigned_board(
                                                                ps, pev, spx
                                                            ),
                                                        )
                                                else:
                                                    self._drift_confirm_streak = 0
                                                    self._pending_drift_slots = None
                                            if barrier_res.get("enabled"):
                                                b_total = (
                                                    int(barrier_res.get("beforeCount", 0))
                                                    + int(barrier_res.get("underCount", 0))
                                                    + int(barrier_res.get("afterCount", 0))
                                                )
                                                self.gate_occupied = (b_total > 0)
                                        elif gate_pts is not None and float(roi_prof.get("gate_motion", 0.0)) < 0.06:
                                            g_res = self.car_detector.detect_slots_occupancy(
                                                frame_copy, {"Gate": gate_pts}
                                            )
                                            g_occ = bool(g_res.get("Gate", {}).get("occupied", False))
                                            if g_occ:
                                                self._gate_occ_streak = getattr(self, "_gate_occ_streak", 0) + 1
                                                self._gate_empty_streak = 0
                                                if self._gate_occ_streak >= 3:
                                                    self.gate_occupied = True
                                            else:
                                                self._gate_empty_streak = getattr(self, "_gate_empty_streak", 0) + 1
                                                self._gate_occ_streak = 0
                                                if self._gate_empty_streak >= 3:
                                                    self.gate_occupied = False

                                        # 22/12: CONG CHUYEN DONG - o dang co tay / xe di chuyen -> giu ket qua on dinh gan nhat cua o

                                        self._motion_busy = self._motion_gate.update(frame_copy, slot_pts_dict, now_mono)

                                        committed_res = hold_busy_slots(committed_res, self._motion_busy, self._motion_stable)

                                        committed_res = apply_occupancy_lock(
                                            committed_res, self._occ_lock, self._esp_ultra_for, now_mono)
                                        self._ai_veto["_slot_pts"] = slot_pts_dict
                                        committed_res = apply_ai_car_veto(committed_res, getattr(self, "_car_seg", None),
                                                                          self._ai_veto, self._occ_lock)
                                        with self._cable_osd_lock:
                                            self.detected_cables_osd = osd_payload
                                        self._update_plug_port(frame_copy, committed_res, slot_pts_dict, ev_pts_dict, now_mono)

                                        self._publish_web_bridge_direct(
                                            committed_res, slot_pts_dict, frame_copy, occluded=False, barrier_state=barrier_res
                                        )
                                        self.after(
                                            0,
                                            lambda o=committed_res, b=barrier_res: (
                                                self._apply_occupancy_results(o),
                                                self._update_barrier_status_label(b),
                                            ),
                                        )
                                        continue

                                    scene_ok, _ = check_parking_scene_visible(frame_copy, slot_pts_dict)
                                    prev_visible = self.scene_has_parking_lot
                                    if not self._scene_initialized:
                                        self._scene_initialized = True
                                        self.scene_has_parking_lot = scene_ok
                                        self._scene_absent_streak = 0 if scene_ok else 3
                                        self._scene_present_streak = 2 if scene_ok else 0
                                    elif scene_ok:
                                        self._scene_absent_streak = 0
                                        self._scene_present_streak += 1
                                        if not self.scene_has_parking_lot and self._scene_present_streak >= 2:
                                            self.scene_has_parking_lot = True
                                    else:
                                        self._scene_present_streak = 0
                                        self._scene_absent_streak += 1
                                        if self.scene_has_parking_lot and self._scene_absent_streak >= 3:
                                            self.scene_has_parking_lot = False

                                    if self._occlusion_hold_tick(scene_ok):   # bi che: giu ket qua cuoi
                                        last_reported_waiting = True
                                        time.sleep(0.1)
                                        continue
                                    if not self.scene_has_parking_lot:
                                        # qua thoi gian giu -> bao ngay "bi che" cho Hub / ESP32 (ESP32 tran 50% PWM ngay)
                                        self._publish_web_bridge_direct({}, slot_pts_dict, None, occluded=True)
                                        prev_has_aligned_car = True
                                        if prev_gray_small is not None:
                                            prev_gray_small = None
                                        if self.state_stabilizer is not None:
                                            with self._stabilizer_lock:
                                                self.state_stabilizer.reset()
                                        if hasattr(self, "cable_detector") and self.cable_detector is not None:
                                            self.cable_detector.reset_port_anchors()
                                        with self._cable_osd_lock:
                                            self.detected_cables_osd = {
                                                "connected": [],
                                                "in_slot_unplugged": [],
                                                "outside_unplugged": [],
                                                "plug_markers": [],
                                                "port_markers": [],
                                                "plug_labels": [],
                                            }
                                        if prev_visible or last_reported_waiting is not True:
                                            last_reported_waiting = True
                                            self.after(
                                                0,
                                                lambda: self._clear_paused_detection_state(
                                                    "CẢNH BÁO: VẬT CẢN CHE KHUẤT CAMERA!",
                                                    text_color="#f59e0b",
                                                ),
                                            )
                                        time.sleep(0.08)
                                        continue

                                    if (not prev_visible) or last_reported_waiting is True:
                                        last_reported_waiting = False
                                        self.after(
                                            0,
                                            lambda: (
                                                self.lbl_ai_status.configure(
                                                    text="● AI: ĐÃ KHÓA 4 Ô ĐỖ - ĐANG GIÁM SÁT XE",
                                                    text_color="#10b981",
                                                ),
                                                self.update_telemetry_cards(),
                                            ),
                                        )

                                    ev_pts_dict = {
                                        k: v.get("points", [])
                                        for k, v in self.ev_chargers.items()
                                        if len(v.get("points", [])) >= 4
                                    } if self.ev_chargers else {}
                                    can_run_cable = (self.cable_detector is not None and bool(ev_pts_dict))

                                    cable_res = None
                                    cable_excl_mask = None

                                    raw_cable_slots_hint = {}
                                    if prev_has_aligned_car and can_run_cable:
                                        cable_res = self.cable_detector.detect_cables(
                                            frame_copy, slot_pts_dict, ev_pts_dict
                                        )
                                        cable_excl_mask = cable_res.get("exclusion_mask")
                                        raw_cable_slots_hint = cable_res.get("slot_cables", {}) or {}

                                    raw_res = self.car_detector.detect_slots_occupancy(
                                        frame_copy, slot_pts_dict, cable_mask=cable_excl_mask
                                    )

                                    if can_run_cable and cable_excl_mask is None:
                                        bad_slots = {
                                            s for s, r in raw_res.items()
                                            if r.get("occupied", False) and r.get("alignment", "NONE") in ("MISALIGNED", "TILTED")
                                        }
                                        if bad_slots:
                                            cable_res = self.cable_detector.detect_cables(
                                                frame_copy, slot_pts_dict, ev_pts_dict
                                            )
                                            cable_excl_mask = cable_res.get("exclusion_mask")
                                            raw_cable_slots_hint = cable_res.get("slot_cables", {}) or {}
                                            if cable_excl_mask is not None:
                                                raw_res.update(
                                                    self.car_detector.detect_slots_occupancy(
                                                        frame_copy, slot_pts_dict, cable_mask=cable_excl_mask, active_slots=bad_slots
                                                    )
                                                )

                                    aligned_slots_now = [
                                        s for s, r in raw_res.items()
                                        if r.get("occupied", False) and r.get("alignment", "NONE") == "ALIGNED"
                                    ]

                                    if aligned_slots_now and can_run_cable:
                                        if cable_res is None:
                                            cable_res = self.cable_detector.detect_cables(
                                                frame_copy, slot_pts_dict, ev_pts_dict
                                            )
                                        cable_res = self.cable_detector.verify_car_connections(
                                            cable_res, raw_res, frame=frame_copy
                                        )
                                    else:
                                        cable_res = None

                                    slot_cables_map = cable_res.get("slot_cables", {}) if cable_res else {}
                                    for s_name, r in raw_res.items():
                                        cb_hint = slot_cables_map.get(s_name) or raw_cable_slots_hint.get(s_name) or {}
                                        r["cable_near_slot"] = bool(cb_hint.get("in_slot", False) or cb_hint.get("has_wire_near", False))
                                        is_aligned_now = bool(r.get("occupied", False)) and (r.get("alignment", "NONE") == "ALIGNED")
                                        if not is_aligned_now:
                                            r["cable_state"] = "NONE"
                                            r["cable_connected"] = False
                                            r["cable_charger"] = None
                                            r["cable_confidence"] = 0.0
                                            r["cable_ai_prob"] = 0.0
                                            r["cable_in_slot"] = False
                                            r["cable_touches_car"] = False
                                            r["cable_plug_point"] = None
                                            r["cable_pin_visible"] = False
                                            r["cable_pin_disappeared"] = False
                                            continue
                                        cb = slot_cables_map.get(s_name, {})
                                        c_state = cb.get("state", "NONE")
                                        is_conn = (c_state == "CONNECTED")
                                        r["cable_state"] = c_state
                                        r["cable_connected"] = is_conn
                                        r["cable_charger"] = cb.get("charger") if is_conn else None
                                        r["cable_confidence"] = float(cb.get("confidence", 0.0)) if is_conn else 0.0
                                        r["cable_ai_prob"] = float(cb.get("ai_prob", 0.0))
                                        r["cable_in_slot"] = bool(cb.get("in_slot", c_state != "NONE"))
                                        r["cable_touches_car"] = bool(cb.get("plug_touches_car", is_conn))
                                        r["cable_plug_point"] = cb.get("plug_point")
                                        r["cable_pin_visible"] = bool(cb.get("pin_visible", False))
                                        r["cable_pin_disappeared"] = bool(cb.get("pin_disappeared", is_conn))

                                    h_f, w_f = frame_copy.shape[:2]
                                    curr_gray_small = cv2.cvtColor(
                                        cv2.resize(frame_copy, (w_f // 4, h_f // 4), interpolation=cv2.INTER_AREA),
                                        cv2.COLOR_BGR2GRAY
                                    )
                                    motion_ratios = {}
                                    for slot_name in raw_res:
                                        m_ratio = 0.0
                                        pts = slot_pts_dict.get(slot_name, [])
                                        if prev_gray_small is not None and len(pts) == 4:
                                            xs = [p[0] // 4 for p in pts]
                                            ys = [p[1] // 4 for p in pts]
                                            x1 = max(0, min(xs))
                                            y1 = max(0, min(ys))
                                            x2 = min(curr_gray_small.shape[1], max(xs))
                                            y2 = min(curr_gray_small.shape[0], max(ys))
                                            if x2 > x1 and y2 > y1:
                                                diff_roi = cv2.absdiff(
                                                    curr_gray_small[y1:y2, x1:x2],
                                                    prev_gray_small[y1:y2, x1:x2]
                                                )
                                                m_ratio = float(np.mean(diff_roi > 20))
                                        motion_ratios[slot_name] = m_ratio

                                    if derive_gate_quad is not None and self.car_detector is not None:
                                        gate_pts = derive_gate_quad(
                                            slot_pts_dict, h_f, w_f, self.config.get("gate_points")
                                        )
                                        if gate_pts is not None:
                                            gate_m = 0.0
                                            if prev_gray_small is not None:
                                                gxs = [p[0] // 4 for p in gate_pts]
                                                gys = [p[1] // 4 for p in gate_pts]
                                                gx1, gy1 = max(0, min(gxs)), max(0, min(gys))
                                                gx2 = min(curr_gray_small.shape[1], max(gxs))
                                                gy2 = min(curr_gray_small.shape[0], max(gys))
                                                if gx2 > gx1 and gy2 > gy1:
                                                    gdiff = cv2.absdiff(
                                                        curr_gray_small[gy1:gy2, gx1:gx2],
                                                        prev_gray_small[gy1:gy2, gx1:gx2],
                                                    )
                                                    gate_m = float(np.mean(gdiff > 20))
                                            if gate_m < 0.06:
                                                g_res = self.car_detector.detect_slots_occupancy(
                                                    frame_copy, {"Gate": gate_pts}
                                                )
                                                g_occ = bool(g_res.get("Gate", {}).get("occupied", False))
                                                if g_occ:
                                                    self._gate_occ_streak = getattr(self, "_gate_occ_streak", 0) + 1
                                                    self._gate_empty_streak = 0
                                                    if self._gate_occ_streak >= 3:
                                                        self.gate_occupied = True
                                                else:
                                                    self._gate_empty_streak = getattr(self, "_gate_empty_streak", 0) + 1
                                                    self._gate_occ_streak = 0
                                                    if self._gate_empty_streak >= 3:
                                                        self.gate_occupied = False

                                    now_mono = time.monotonic()
                                    if self.state_stabilizer is not None:
                                        with self._stabilizer_lock:
                                            committed_res = self.state_stabilizer.update(
                                                raw_res, motion_ratios=motion_ratios, now=now_mono
                                            )
                                            osd_payload = self.state_stabilizer.stabilize_cable_osd(
                                                cable_res, committed_res, now=now_mono
                                            )
                                    else:
                                        committed_res = raw_res
                                        osd_payload = {
                                            "connected": cable_res.get("connected_polylines", []) if cable_res else [],
                                            "in_slot_unplugged": cable_res.get("in_slot_unplugged_polylines", []) if cable_res else [],
                                            "outside_unplugged": cable_res.get("outside_unplugged_polylines", []) if cable_res else [],
                                            "plug_markers": cable_res.get("plug_markers", []) if cable_res else [],
                                            "port_markers": cable_res.get("port_markers", []) if cable_res else [],
                                            "plug_labels": [],
                                        }

                                    # 22/12: KHOA trang thai co xe (xe da do yen) -> camera thoang bao trong khong lam o EMPTY
                                    # 22/12: CONG CHUYEN DONG - o dang co tay / xe di chuyen -> giu ket qua on dinh gan nhat cua o
                                    self._motion_busy = self._motion_gate.update(frame_copy, slot_pts_dict, now_mono)
                                    committed_res = hold_busy_slots(committed_res, self._motion_busy, self._motion_stable)
                                    committed_res = apply_occupancy_lock(
                                        committed_res, self._occ_lock, self._esp_ultra_for, now_mono)
                                    # 22/12: AI phan doan la TRONG TAI - lien tiep khong thay vat co DANG XE -> o TRONG
                                    # (sung / day nam trong o tung bi nhan la xe va duoc khoa nho sieu am do trung sung)
                                    self._ai_veto["_slot_pts"] = slot_pts_dict
                                    committed_res = apply_ai_car_veto(committed_res, getattr(self, "_car_seg", None),
                                                                      self._ai_veto, self._occ_lock)
                                    with self._cable_osd_lock:
                                        self.detected_cables_osd = osd_payload

                                    prev_has_aligned_car = (
                                        bool(aligned_slots_now)
                                        or any(v.get("occupied", False) for v in committed_res.values())
                                        or any(v.get("occupied", False) for v in raw_res.values())
                                    )
                                    prev_gray_small = curr_gray_small
                                    # Duong day du cung phai lay trang thai cam tu Port/EVGun (truoc day bo qua ->
                                    # trang thai bo do day cu nhay CONNECTED/NONE lot ra OSD, Web va ESP32)
                                    self._update_plug_port(frame_copy, committed_res, slot_pts_dict, ev_pts_dict, now_mono)
                                    self.after(0, lambda o=committed_res: self._apply_occupancy_results(o))
                        except Exception:
                            pass
                else:
                    prev_has_aligned_car = True
                    last_reported_waiting = None
                    self._scene_initialized = False
                    self.scene_has_parking_lot = False
                    self._scene_absent_streak = 0
                    self._scene_present_streak = 0
                    self._target_missing_streak = 0
                    if not self.is_slots_locked:
                        self.has_detected_target = False
                        self.calib_start_time = None
                        self.calib_stable_streak = 0
                    if prev_gray_small is not None:
                        prev_gray_small = None
                    if self.roi_pipeline is not None:
                        self.roi_pipeline.reset()
                    if self.state_stabilizer is not None:
                        with self._stabilizer_lock:
                            self.state_stabilizer.reset()
                    if hasattr(self, "cable_detector") and self.cable_detector is not None:
                        self.cable_detector.reset_port_anchors()
                    time.sleep(0.08)

        self._ai_thread = threading.Thread(target=_worker, daemon=True)
        self._ai_thread.start()

    def _process_calibration_frame(self, detected):
        """Xử lý frame trong giai đoạn căn chỉnh và tự động khóa sau 10s quét ổn định (CHỈ chạy khi nhìn thấy đủ 4 ô)."""
        if self.is_slots_locked:
            return
        _anc = load_layout_anchor()
        if _anc and not slots_consistent_with_anchor(detected, _anc.get("slots")):
            return   # 22/12: khung nay bat nham (vd hinh ke chi tren tam barie) -> bo qua

        now = time.time()
        first_acquire = not self.has_detected_target
        self.has_detected_target = True
        self.scene_has_parking_lot = True
        if self.calib_start_time is None:
            self.calib_start_time = now

        # 22/12: so voi TRUNG VI lich su (khong phai khung lien truoc); khung lech don le chi bi bo qua
        if self.calib_history_slots:
            decision, _shift, _tol = calib_frame_decision(
                self.calib_history_slots, detected, getattr(self, "_calib_outlier_streak", 0)
            )
        else:
            decision = "reset"
        if decision == "stable":
            self._calib_outlier_streak = 0
            self.calib_stable_streak += 1
            self.calib_history_slots.append(detected)
            if len(self.calib_history_slots) > 20:
                self.calib_history_slots.pop(0)
        elif decision == "outlier":
            self._calib_outlier_streak = getattr(self, "_calib_outlier_streak", 0) + 1
        else:
            self._calib_outlier_streak = 0
            self.calib_stable_streak = 1
            self.calib_history_slots = [detected]
            if self.prev_calib_slots is not None:
                self.calib_start_time = max(self.calib_start_time, now - 1.0)

        # OSD ve theo trung vi -> khung khong nhay theo tung khung hinh
        self._apply_detected_slots(calib_median_slots(self.calib_history_slots) or detected, force=first_acquire)

        self.prev_calib_slots = detected

        elapsed = now - self.calib_start_time
        remaining = max(0, int(round(self.calib_duration_target - elapsed)))

        auto_lock_enabled = getattr(self, "switch_auto_lock", None) is None or self.switch_auto_lock.get()
        if auto_lock_enabled:
            self.lbl_ai_status.configure(
                text=f"● AI: Đang quét ổn định 4 ô đỗ... [Còn {remaining}s / {int(self.calib_duration_target)}s] (Ổn định: {self.calib_stable_streak} frame)",
                text_color="#f59e0b"
            )
            if elapsed >= self.calib_duration_target and self.calib_stable_streak >= 6:
                if len(self.calib_history_slots) >= 3:
                    smoothed_slots = {}
                    for s_name in detected:
                        all_pts = [np.array(d[s_name], dtype=np.float32) for d in self.calib_history_slots if s_name in d]
                        if all_pts:
                            med_pts = np.median(all_pts, axis=0)
                            smoothed_slots[s_name] = np.round(med_pts).astype(int).tolist()
                    if len(smoothed_slots) == 4:
                        self._apply_detected_slots(smoothed_slots, force=True)
                if len(self.calib_history_ev) >= 2:
                    r_vec_b, u_vec_b = self._get_board_axes()
                    smoothed_ev = {}
                    for ev_name in ["Trụ sạc EV 1", "Trụ sạc EV 2"]:
                        all_ev_pts = [
                            np.array(order_quad_corners(d[ev_name], right_vec=r_vec_b, up_vec=u_vec_b), dtype=np.float32)
                            for d in self.calib_history_ev
                            if ev_name in d and len(d[ev_name]) == 4
                        ]
                        if all_ev_pts:
                            smoothed_ev[ev_name] = np.round(np.median(all_ev_pts, axis=0)).astype(int).tolist()
                    if smoothed_ev:
                        self._apply_detected_ev_chargers(smoothed_ev, force=True)
                self.lock_slots(auto=True)
        else:
            self.lbl_ai_status.configure(
                text="● AI: Đang bám khung liên tục (Chưa khóa)",
                text_color="#38bdf8"
            )
    def recalibrate_slots(self):
        """Nhận diện lại vị trí đỗ xe khi thay đổi vị trí camera hoặc di chuyển sa bàn (chỉ đếm khóa khi thấy đối tượng)"""
        self._persist_slots_lock(False)
        self.is_slots_locked = False
        self.has_detected_target = False
        self.scene_has_parking_lot = False
        self._target_missing_streak = 0
        self.calib_stable_streak = 0
        self.calib_start_time = None
        self.calib_duration_target = 3.0
        self.calib_history_slots = []
        self.calib_history_ev = []
        self.prev_calib_slots = None
        if hasattr(self, "demo_overrides"):
            self.demo_overrides.clear()
        for k in self.slots:
            self.slots[k]["occupied"] = False
            self.slots[k]["alignment"] = "NONE"
            self.slots[k]["cable_state"] = "NONE"
            self.slots[k]["cable_connected"] = False
            self.slots[k]["cable_charger"] = None
            self.slots[k]["encroached_by"] = None
            self.slots[k]["temp"] = 0.0
            self.slots[k]["status"] = "STANDBY"
        if hasattr(self, "state_stabilizer") and self.state_stabilizer is not None:
            with self._stabilizer_lock:
                self.state_stabilizer.reset()
        if hasattr(self, "cable_detector") and self.cable_detector is not None:
            self.cable_detector.reset_port_anchors()
        if hasattr(self, "_cable_osd_lock"):
            with self._cable_osd_lock:
                self.detected_cables_osd = {"plug_markers": [], "plug_labels": []}
        self.update_telemetry_cards()
        if hasattr(self, "btn_lock_toggle"):
            self.btn_lock_toggle.configure(
                text="KHÓA VỊ TRÍ 4 Ô NGAY",
                fg_color="#d97706",
                hover_color="#b45309"
            )
        self.lbl_ai_status.configure(
            text="● AI: Đang chờ thấy đối tượng sa bàn 4 ô để quét & khóa...",
            text_color="#f59e0b"
        )
        self.show_toast(
            "Quét Ổn Định 3 Giây",
            "Hệ thống sẽ tự động bắt 4 ô sa bàn và khóa sau 3 giây ổn định!"
        )
        if self.current_raw_frame is not None:
            def _scan_now():
                try:
                    with self._raw_frame_lock:
                        if self.current_raw_frame is None:
                            return
                        frame_copy = self.current_raw_frame.copy()
                    scene_ok, _ = check_parking_scene_visible(frame_copy, None)
                    if not scene_ok:
                        return
                    detected = auto_detect_parking_slots(frame_copy, allow_fallback=False)
                    if detected and len(detected) == 4:
                        self.after(0, lambda d=detected: self._process_calibration_frame(d))
                        if self._is_ev_detection_enabled():
                            detected_ev = auto_detect_ev_chargers(frame_copy, detected, allow_fallback=False)
                            if detected_ev:
                                self.after(0, lambda dev=detected_ev: self._apply_detected_ev_chargers(dev))
                except Exception:
                    pass
            threading.Thread(target=_scan_now, daemon=True).start()

    @staticmethod
    def _compute_slots_mean_shift(slots_a, slots_b):
        """Tính độ lệch trung bình (px) giữa 2 bộ tọa độ 4 ô đỗ đã chuẩn hóa."""
        if not isinstance(slots_a, dict) or not isinstance(slots_b, dict):
            return 0.0
        dists = []
        for idx in range(1, 5):
            k = f"Slot {idx}"
            pa = slots_a.get(k)
            pb = slots_b.get(k)
            if not pa or not pb or len(pa) != 4 or len(pb) != 4:
                return 0.0
            aa = np.asarray(order_quad_corners(pa), dtype=np.float32)
            bb = np.asarray(order_quad_corners(pb), dtype=np.float32)
            dists.append(float(np.mean(np.linalg.norm(aa - bb, axis=1))))
        return float(np.mean(dists)) if dists else 0.0

    def _sync_barrier_to_current_slots_if_needed(self, force_resnap=False):
        """Đồng bộ Barie (P1->P2 + TRƯỚC/GIỮA/SAU) theo 4 ô đỗ hiện tại bằng Homography nếu camera xê dịch hoặc chưa có mốc."""
        if self.barrier_controller is None:
            return
        slot_pts_dict = {
            k: v.get("points", []) for k, v in (getattr(self, "slots", None) or {}).items() if len(v.get("points", [])) == 4
        }
        if len(slot_pts_dict) != 4:
            return
        ev_pts_dict = {
            k: v.get("points", []) for k, v in (getattr(self, "ev_chargers", None) or {}).items() if len(v.get("points", [])) >= 4
        }
        anchor = self.barrier_controller.config.get("slot_anchor_ref")
        ref_slots = anchor.get("slots") if isinstance(anchor, dict) else None
        shift_px = self._compute_slots_mean_shift(ref_slots, slot_pts_dict) if isinstance(ref_slots, dict) else 999.0

        with self._raw_frame_lock:
            frame_raw = self.current_raw_frame.copy() if self.current_raw_frame is not None else None

        if ref_slots is None:
            with self._barrier_lock:
                g_cur = self.barrier_controller.get_geometry(STD_WIDTH, STD_HEIGHT, slots_pts=slot_pts_dict, ev_pts=ev_pts_dict)
                self.barrier_controller._update_slot_anchor_ref(slot_pts_dict, g_cur)
                self.barrier_config = dict(self.barrier_controller.config)
            self.save_barrier_config()
            return

        if (shift_px >= 5.0 or force_resnap) and frame_raw is not None:
            with self._barrier_lock:
                self.barrier_controller.reproject_and_resnap_to_slots(
                    frame_raw, slot_pts_dict, ev_pts_dict, auto_lock=True
                )
                self.barrier_config = dict(self.barrier_controller.config)
                self.latest_barrier_state = self.barrier_controller._build_idle_result()
            self.save_barrier_config()
            self._sync_barrier_lock_ui()
            print(f"[BARIE-SYNC] Tu dong chieu Homography & bam lai Barie theo 4 o moi (lech {shift_px:.1f}px)!")

    def _apply_auto_realigned_board(self, new_slots, new_ev, shift_px):
        """Áp dụng kết quả tự căn chỉnh toàn bộ 4 ô + 2 trụ EV + Barie khi phát hiện camera xê dịch."""
        anchor = load_layout_anchor()
        if anchor and not slots_consistent_with_anchor(new_slots, anchor.get("slots")):
            print("[ANCHOR] Bo qua tu can lai: 4 o moi KHONG khop bo cuc da duyet (nghi bat nham vat ngoai o).")
            return
        for k, pts in (new_slots or {}).items():
            if k in self.slots and len(pts) == 4:
                self.slots[k]["points"] = order_quad_corners(pts, as_int=True)
        self._apply_ev_layout_prior_now(new_ev)
        self.save_slots()
        self.save_ev_chargers()
        self.save_barrier_config()
        self._sync_barrier_lock_ui()
        self.lbl_ai_status.configure(
            text=f"● AI: Đã tự căn chỉnh lại (camera lệch {shift_px:.0f}px) — ĐÃ KHÓA",
            text_color="#10b981",
        )
        self.update_telemetry_cards()

    def lock_slots(self, auto=False):
        """Khóa cứng vị trí 4 ô đỗ và chuyển hoàn toàn sang chế độ giám sát xe (chỉ khóa khi đã thấy đối tượng)"""
        if not auto and self.is_connected and (not self.has_detected_target or not self.scene_has_parking_lot):
            self.show_toast(
                "Chưa Thấy Đối Tượng",
                "Camera hiện chưa nhìn thấy sa bàn 4 ô đỗ. Chỉ có thể khóa khi đã nhận diện thấy đối tượng!"
            )
            return
        self.is_slots_locked = True
        self.has_detected_target = True
        self.scene_has_parking_lot = True
        self._scene_initialized = True
        self._drift_confirm_streak = 0
        self._pending_drift_slots = None
        self._last_drift_check_mono = time.monotonic()
        self._apply_ev_layout_prior_now(None)
        self.save_slots()
        self.save_ev_chargers()
        self._persist_slots_lock(True)   # 22/12: mo lai Camera AI dung ngay bo toa do da khoa (khong do lai trong anh sang kem)
        self._sync_barrier_to_current_slots_if_needed(force_resnap=False)
        if hasattr(self, "btn_lock_toggle"):
            self.btn_lock_toggle.configure(
                text="VỊ TRÍ ĐÃ KHÓA (BẤM ĐỂ MỞ)",
                fg_color="#059669",
                hover_color="#047857"
            )
        self.lbl_ai_status.configure(
            text=f"● AI: ĐÃ KHÓA 4 Ô ĐỖ - ĐANG GIÁM SÁT XE",
            text_color="#10b981"
        )
        self.update_telemetry_cards()
        if not auto:
            self.show_toast(
                "Đã Khóa Vị Trí 4 Ô",
                "Vị trí 4 ô đỗ đã được cố định 100% (Khóa thủ công). Bắt đầu nhận diện xe vào đỗ & kiểm tra đỗ lệch!"
            )

    def _apply_ev_layout_prior_now(self, new_ev=None) -> None:
        """22/12/2026: dua tru EV ve vi tri du kien theo bo cuc moc (neu ket qua do lech qua EV_PRIOR_MAX_DEV_PX), roi cap nhat moc."""
        slot_pts = {k: v.get("points", []) for k, v in (self.slots or {}).items() if len(v.get("points", [])) == 4}
        ev_pts = new_ev if new_ev else {
            k: v.get("points", []) for k, v in (getattr(self, "ev_chargers", None) or {}).items() if len(v.get("points", [])) == 4
        }
        anchor = load_layout_anchor()
        if anchor and len(slot_pts) == 4:
            ev_pts = apply_ev_layout_prior(slot_pts, ev_pts, anchor)
        if ev_pts:
            self._apply_detected_ev_chargers(ev_pts, force=True)
        final_ev = {k: v.get("points", []) for k, v in (getattr(self, "ev_chargers", None) or {}).items() if len(v.get("points", [])) == 4}
        if len(slot_pts) == 4 and len(final_ev) >= 2:
            save_layout_anchor(slot_pts, final_ev)

    def _hub_soc_for(self, slot_name):
        """% pin cua o (None neu chua co phien sac). Luong nen doc Hub moi HUB_SOC_POLL_SEC giay (khoi dong lan dau goi)."""
        if not getattr(self, "_hub_soc_thread", None):
            self._hub_soc = {}

            def _poll():
                while True:
                    self._hub_soc = fetch_hub_soc(HUB_FUSED_URL)
                    time.sleep(HUB_SOC_POLL_SEC)
            self._hub_soc_thread = threading.Thread(target=_poll, daemon=True)
            self._hub_soc_thread.start()
        return (getattr(self, "_hub_soc", None) or {}).get(slot_name)

    def _persist_slots_lock(self, locked: bool) -> None:
        """Ghi co khoa 4 o xuong camera_config.json ngay khi khoa / mo khoa (truoc day chi ghi khi luu cai dat chung)."""
        self.config["slots_locked"] = bool(locked)
        try:
            self._write_split_configs()
        except Exception:
            pass

    def unlock_slots(self):
        """Mở khóa để căn chỉnh lại vị trí 4 ô khi thay đổi góc camera hoặc di chuyển sa bàn"""
        self._persist_slots_lock(False)
        self.is_slots_locked = False
        self.has_detected_target = False
        self.scene_has_parking_lot = False
        self._target_missing_streak = 0
        self.calib_stable_streak = 0
        self.prev_calib_slots = None
        self.calib_start_time = None
        self.calib_duration_target = 3.0
        self.calib_history_slots = []
        self.calib_history_ev = []
        if hasattr(self, "demo_overrides"):
            self.demo_overrides.clear()
        for k in self.slots:
            self.slots[k]["occupied"] = False
            self.slots[k]["alignment"] = "NONE"
            self.slots[k]["cable_state"] = "NONE"
            self.slots[k]["cable_connected"] = False
            self.slots[k]["cable_charger"] = None
            self.slots[k]["encroached_by"] = None
            self.slots[k]["temp"] = 0.0
            self.slots[k]["status"] = "STANDBY"
        if hasattr(self, "state_stabilizer") and self.state_stabilizer is not None:
            with self._stabilizer_lock:
                self.state_stabilizer.reset()
        if hasattr(self, "cable_detector") and self.cable_detector is not None:
            self.cable_detector.reset_port_anchors()
        if hasattr(self, "_cable_osd_lock"):
            with self._cable_osd_lock:
                self.detected_cables_osd = {"plug_markers": [], "plug_labels": []}
        self.update_telemetry_cards()
        if hasattr(self, "btn_lock_toggle"):
            self.btn_lock_toggle.configure(
                text="KHÓA VỊ TRÍ 4 Ô NGAY",
                fg_color="#d97706",
                hover_color="#b45309"
            )
        self.lbl_ai_status.configure(
            text="● AI: Đang chờ thấy đối tượng sa bàn 4 ô để quét & khóa...",
            text_color="#f59e0b"
        )
        self.show_toast(
            "Mở Khóa Căn Chỉnh",
            "Đã mở khóa! Khi camera nhìn thấy đủ 4 ô sa bàn, hệ thống sẽ tự động quét ổn định 3s và khóa."
        )

    def toggle_lock_slots(self):
        if self.is_slots_locked:
            self.unlock_slots()
        else:
            self.lock_slots(auto=False)

    def _update_plug_port(self, frame, committed_res, slot_pts_dict, ev_pts_dict, now_mono):
        """Dinh vi Port / EVGun cho moi o co xe (~4 lan/s, ~8 ms/o), on dinh bo phieu 3/5 + giu cham 1.5s."""
        if ppl is None or self._pp_tracker is None or not committed_res:
            return
        if now_mono - self._pp_last_t >= 0.25:
            self._pp_last_t = now_mono
            self._locate_plug_port(frame, committed_res, slot_pts_dict, ev_pts_dict, now_mono)
        self._apply_pp_cable_state(committed_res)

    def _apply_pp_cable_state(self, committed_res):
        """Trang thai cam gui len web / Hub lay tu Port/EVGun (thay bo do day cu):
        CONNECTED = EVGun cham Port lien tuc >= 1.5s; IN_SLOT_UNPLUGGED = thay EVGun nhung chua cham; NONE = khong thay EVGun."""
        for s_name, (loc, conn) in dict(getattr(self, "pp_osd", None) or {}).items():
            r = committed_res.get(s_name)
            if not r or not r.get("occupied"):
                continue
            has_gun = loc.get("gun_poly") is not None
            c_state = "CONNECTED" if conn else ("IN_SLOT_UNPLUGGED" if has_gun else "NONE")
            r2 = dict(r)
            r2["cable_state"] = c_state
            r2["cable_connected"] = bool(conn)
            r2["cable_charger"] = self._pp_charger.get(s_name) if conn else None
            r2["cable_confidence"] = float(loc.get("plug_conf") or (0.9 if conn else 0.0))
            r2["cable_in_slot"] = c_state != "NONE"
            r2["cable_touches_car"] = bool(conn or loc.get("touching"))
            r2["cable_plug_point"] = loc.get("pin_tip")
            r2["cable_pin_visible"] = bool(has_gun and not conn)
            r2["cable_pin_disappeared"] = bool(conn)
            r2["cable_source"] = "plug_port_locator"
            committed_res[s_name] = r2

    def _esp_ultra_for(self, s_name):
        """Khoang cach sieu am (cm) cua o neu ESP32 con lien ket va cam bien OK; nguoc lai None."""
        if not self._is_esp_edge_fresh():
            return None
        info = (getattr(self, "slots", None) or {}).get(s_name) or {}
        d = info.get("esp_dist_cm")
        if info.get("esp_ultra_ok") is False or d is None or float(d) <= 0.0:
            return None
        return 199.9 if info.get("esp_ultra_oor") else float(d)

    def _locate_plug_port(self, frame, committed_res, slot_pts_dict, ev_pts_dict, now_mono):
        """Dinh vi Port / EVGun (~8 ms/o) + bo phieu 3/5 + giu cham 1.5s; ket qua vao self.pp_osd."""
        try:
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            ev_items = [(k, np.mean(np.asarray(p, np.float32), axis=0)) for k, p in ev_pts_dict.items()] if ev_pts_dict else []
            ev_c = [c for _, c in ev_items]
            new_osd = {}
            occ_slots = {k: v for k, v in slot_pts_dict.items() if (committed_res.get(k) or {}).get("occupied")}
            if now_mono - getattr(self, "_pp_hb_t", 0.0) >= 20.0:   # nhip tim chan doan (tam thoi)
                self._pp_hb_t = now_mono
                _sg = getattr(self, "_car_seg", None)
                print(f"[PlugHB] o co xe={list(occ_slots)} AI={'ok' if (_sg and _sg.ok) else 'khong'} "
                      f"khoa={[k for k in slot_pts_dict if self._car_lock.is_locked(k)]} khung={frame.shape[1]}x{frame.shape[0]}")
            # Vien xe KHONG tru mat na day (mat na day cu khoet suon / duoi xe -> mat Port); lam moi moi 1s
            _veto_cand = (getattr(self, "_ai_veto", {}) or {}).get("_cand") or set()
            if self.car_detector is not None and now_mono - self._pp_cnt_t >= 1.0:
                self._pp_cnt_t = now_mono
                fresh = self.car_detector.detect_slots_occupancy(frame, occ_slots, deduplicate=False) if occ_slots else {}
                self._pp_cnt = {k: pick_car_contour(r) for k, r in fresh.items() if r.get("occupied")}
                seg = getattr(self, "_car_seg", None)
                if seg is not None:
                    # 22/12: YOLO11-seg chay nen tren CA 4 O (xac nhan xe de vach ma bo nhan dien mau bo sot)
                    seg.submit(frame, dict(slot_pts_dict))
                for k in occ_slots:   # 22/12: moi mau vien MOI (1s) vao bo khoa khung xe
                    if seg is not None and seg.ok:
                        c = seg.get(k)            # vien THAN XE tu AI (xe xam / bac van dung); chua co -> cho
                    elif seg is not None and seg.alive():
                        c = None                  # AI dang khoi dong -> chua khoa bang vien mau
                    else:
                        c = self._pp_cnt.get(k)   # khong co AI -> vien mau nhu cu
                    if c is not None and not self._motion_busy.get(k):
                        _was = self._car_lock.is_locked(k)
                        self._car_lock.update(k, c, now_mono)
                        if not _was and self._car_lock.is_locked(k):
                            _L, _W = (lambda r: (max(r[1]), min(r[1])))(cv2.minAreaRect(np.asarray(self._car_lock.locked_contour(k), np.float32).reshape(-1, 2)))
                            print(f"[CarLock] {k} khoa khung xe {_L:.0f}x{_W:.0f}px ({'AI' if seg is not None and seg.ok else 'mau'})")
            for s_name, pts in slot_pts_dict.items():
                res = committed_res.get(s_name) or {}
                if not res.get("occupied"):
                    self._pp_tracker.reset(s_name)
                    self._car_lock.reset(s_name)
                    self._pp_ratio_hist.pop(s_name, None)
                    self._pp_disp.pop(s_name, None)
                    continue
                if s_name in getattr(self, "_startup_conn", set()):
                    self._startup_conn.discard(s_name)
                    self._pp_tracker._connected[s_name] = True   # mo lai Camera AI: giu DA CAM tu trang thai luu
                    print(f"[STATE] {s_name}: giu DA CAM tu trang thai luu (doi do lai ti le de xac nhan)")
                cnt = self._car_lock.update(s_name, None, now_mono)   # khung xe DA KHOA (moc co dinh)
                if (self._car_lock.occluded(s_name) or self._motion_busy.get(s_name)) and s_name in self.pp_osd:
                    new_osd[s_name] = self.pp_osd[s_name]   # tay/vat che xe -> giu trang thai cam/rut cu
                    continue
                if cnt is None:
                    cnt = self._pp_cnt.get(s_name)
                if cnt is None:
                    cnt = pick_car_contour(res)
                if cnt is None:
                    self._pp_tracker.reset(s_name)
                    continue
                sc = np.mean(np.asarray(pts, np.float32), axis=0)
                toward = min(ev_c, key=lambda e: float(np.hypot(*(e - sc)))) if ev_c else sc + np.array([0.0, 500.0])
                if ev_items:
                    self._pp_charger[s_name] = min(ev_items, key=lambda kv: float(np.hypot(*(kv[1] - sc))))[0]
                loc = ppl.locate_slot(frame, np.asarray(cnt).reshape(-1, 2), (float(toward[0]), float(toward[1])), hsv, slot_pts=pts)
                st = self._pp_tracker.stabilize(s_name, loc)
                st = ppl._drop_gun_on_body(st, np.asarray(cnt).reshape(-1, 2))   # khung sung giu lai cung phai nam NGOAI xe
                _dp = self._pp_disp.setdefault(s_name, {})
                for _k in ("port_poly", "gun_poly"):   # khung hien thi lam muot -> vien xanh xac nhan on dinh
                    _dp[_k] = ppl.smooth_display_poly(_dp.get(_k), st.get(_k))
                    st[_k] = _dp[_k]
                # Bang chung DA RUT: thay ca EVGun lan Port, khong cham, khe ho that >= UNPLUG_GAP_PX; ESP32 dang cap PWM -> chac chan con cam
                esp_pwm = 0
                try:
                    for es in ((getattr(self, "latest_esp_edge_data", None) or {}).get("slots") or []):
                        if str(es.get("id") or "") == s_name.replace("Slot ", "A0"):
                            esp_pwm = int(es.get("chargePower") or 0)
                except Exception:
                    esp_pwm = 0
                # 22/12/2026: sung BIEN MAT han (khong cham Port, khong co sung co day, khong thay khung sung) -> bang chung RUT
                # ke ca khi ESP32 dang cap PWM (truoc: PWM > 0 chan moi bang chung -> ket CHARGING sau khi rut sung)
                gun_absent = gun_absent_evidence(loc, st)
                # 22/12/2026: thay RO sung TACH khoi Port (khe ho that >= UNPLUG_GAP_PX) -> cung la bang chung rut khi PWM > 0
                gun_separated = gun_separated_evidence(loc, st)
                # 22/12/2026 (quy tac nguoi dung): khoi den o Port NGAN LAI ve muc chua cam -> khong sac, ke ca khi PWM > 0
                _rcr = loc.get("run_car_ratio")
                run_back = (not st.get("touching")) and (
                    self._pp_tracker.run_unplug_evidence(s_name, loc)
                    or (_rcr is not None and _rcr <= ppl.RUN_UNPLUG_CAR_FRAC))
                unplug_ev = gun_absent or gun_separated or run_back or (esp_pwm <= 0 and not st.get("touching") and (
                    (st.get("gun_poly") is not None and st.get("port_poly") is not None and loc.get("gun_poly") is not None
                     and float(loc.get("gap_raw") or 0.0) >= ppl.UNPLUG_GAP_PX)
                    or self._pp_tracker.run_unplug_evidence(s_name, loc)))
                # 22/12/2026 (quy tac nguoi dung): KHUNG XE DA KHOA -> CHI quyet dinh bang ti le khoi den Port / be ngang xe
                # (trung vi 5 lan do). Giua 2 nguong / mat Port (bi che) -> GIU trang thai. Bo cac nhanh phu gay nhay.
                if loc.get("yellow_tape_plug"):
                    self._yellow_tape_seen = getattr(self, "_yellow_tape_seen", {})
                    self._yellow_tape_seen[s_name] = True
                if self._car_lock.is_locked(s_name):
                    rcr_in = loc.get("run_car_ratio")
                    out_in = loc.get("gun_from_run")
                    if (
                        rcr_in is None
                        and not loc.get("touching")
                        and getattr(self, "_yellow_tape_seen", {}).get(s_name)
                        and loc.get("rear_left_clear")
                    ):
                        rcr_in, out_in = 0.0, False
                    rd = ratio_decision(self._pp_ratio_hist.setdefault(s_name, []), rcr_in,
                                        outside=out_in)
                    prev = bool(self._pp_tracker._connected.get(s_name, False))
                    if rd is None:
                        touch_in, unplug_ev = prev, False
                    else:
                        touch_in, unplug_ev = rd, (not rd)
                    st["touching"] = touch_in
                    conn = self._pp_tracker.update(s_name, touch_in, now_mono, unplug_evidence=unplug_ev)["connected"]
                else:
                    conn = self._pp_tracker.update(s_name, bool(st.get("touching")), now_mono, unplug_evidence=unplug_ev)["connected"]
                # 22/12/2026: log chan doan cam/rut (khi doi trang thai + moi 5 s khi dang cam)
                _pv = getattr(self, "_pp_dbg_prev", {})
                _lt = getattr(self, "_pp_dbg_t", {})
                if _pv.get(s_name) != bool(conn) or (conn and now_mono - _lt.get(s_name, 0.0) >= 5.0):
                    print(f"[PlugDbg] {s_name} conn={bool(conn)} ti_le_cong={loc.get('run_car_ratio')} tho_ra={loc.get('gun_out_ratio')} "
                          f"loc_touch={bool(loc.get('touching'))} st_touch={bool(st.get('touching'))} "
                          f"absent={gun_absent} sep={gun_separated} run_back={run_back} run={loc.get('port_run_len')} "
                          f"base={getattr(self._pp_tracker, '_run_base', {}).get(s_name)} plug={getattr(self._pp_tracker, '_run_plug', {}).get(s_name)} "
                          f"inf={st.get('plug_inferred')} rr={st.get('run_ratio')} gun={loc.get('gun_poly') is not None} wired={loc.get('wired_gun')} pwm={esp_pwm}", flush=True)
                    _pv[s_name] = bool(conn); _lt[s_name] = now_mono
                    self._pp_dbg_prev, self._pp_dbg_t = _pv, _lt
                new_osd[s_name] = ({k: st.get(k) for k in ("port_poly", "port_hull", "port_tentative", "gun_poly", "pin_tip",
                                                          "touching", "gap_px", "plug_conf", "cable_conf", "uncertain",
                                                          "plug_inferred")}, bool(conn))
            self.pp_osd = new_osd
        except Exception as e:
            print(f"[PlugPort] Loi dinh vi Port/EVGun: {e}")

    def _apply_occupancy_results(self, occ_res):
        """Cập nhật kết quả nhận diện đỗ xe & trạng thái kết nối đầu giắc sạc (chỉ chạy khi đã khóa vị trí)."""
        if not self.is_slots_locked:
            return
        changed = False
        demo_ovr = getattr(self, "demo_overrides", set())
        for slot_name, res in occ_res.items():
            if slot_name in self.slots:
                if slot_name in demo_ovr:
                    continue
                is_occ = res.get("occupied", False)
                align = res.get("alignment", "ALIGNED" if is_occ else "NONE")
                conf = res.get("confidence", 0.0)
                is_settling = res.get("settling", False)
                is_aligned = bool(is_occ) and (align == "ALIGNED")
                c_state = res.get("cable_state", "NONE") if is_aligned else "NONE"
                is_cable_conn = (c_state == "CONNECTED") and is_aligned
                cable_charger = res.get("cable_charger") if is_cable_conn else None

                old_occ = self.slots[slot_name].get("occupied")
                old_align = self.slots[slot_name].get("alignment")
                old_settling = self.slots[slot_name].get("settling", False)
                old_c_state = self.slots[slot_name].get("cable_state", "NONE")
                old_charger = self.slots[slot_name].get("cable_charger")

                self.slots[slot_name]["settling"] = is_settling
                self.slots[slot_name]["occupied"] = is_occ
                self.slots[slot_name]["alignment"] = align
                self.slots[slot_name]["car_confidence"] = conf
                new_car_box = res.get("car_box") if is_occ else None
                old_car_box = self.slots[slot_name].get("car_box")
                if new_car_box is not None and len(new_car_box) == 4 and old_car_box is not None and len(old_car_box) == 4:
                    a_new = np.asarray(new_car_box, dtype=np.float32)
                    a_old = np.asarray(old_car_box, dtype=np.float32)
                    mean_shift = float(np.mean(np.hypot(a_new[:, 0] - a_old[:, 0], a_new[:, 1] - a_old[:, 1])))
                    if mean_shift < 2.0:
                        new_car_box = old_car_box
                    elif mean_shift < 25.0:
                        new_car_box = np.round(0.72 * a_old + 0.28 * a_new).astype(int).tolist()
                self.slots[slot_name]["car_box"] = new_car_box
                new_car_quad = res.get("car_quad") if is_occ else None
                _lk = getattr(self, "_car_lock", None)
                _lc = _lk.locked_contour(slot_name) if (is_occ and _lk is not None) else None
                if _lc is not None:   # 22/12: khung "car" hien thi = khung THAN XE DA KHOA (AI)
                    new_car_quad = np.round(cv2.boxPoints(cv2.minAreaRect(np.asarray(_lc, np.float32).reshape(-1, 2)))).astype(int).tolist()
                old_car_quad = self.slots[slot_name].get("car_quad")
                if new_car_quad is not None and len(new_car_quad) == 4 and old_car_quad is not None and len(old_car_quad) == 4:
                    q_new = np.asarray(new_car_quad, dtype=np.float32)
                    q_old = np.asarray(old_car_quad, dtype=np.float32)
                    q_shift = float(np.mean(np.hypot(q_new[:, 0] - q_old[:, 0], q_new[:, 1] - q_old[:, 1])))
                    if q_shift < 2.0:
                        new_car_quad = old_car_quad
                    elif q_shift < 28.0:
                        new_car_quad = np.round(0.72 * q_old + 0.28 * q_new).astype(int).tolist()
                self.slots[slot_name]["car_quad"] = new_car_quad
                new_det_score = float(res.get("det_score", conf)) if is_occ else 0.0
                old_det_score = float(self.slots[slot_name].get("car_det_score", 0.0))
                if is_occ and old_det_score > 0.0 and abs(new_det_score - old_det_score) < 0.18:
                    new_det_score = 0.78 * old_det_score + 0.22 * new_det_score
                self.slots[slot_name]["car_det_score"] = new_det_score
                new_car_bbox = res.get("car_bbox") if is_occ else None
                old_car_bbox = self.slots[slot_name].get("car_bbox")
                if new_car_bbox is not None and len(new_car_bbox) == 4 and old_car_bbox is not None and len(old_car_bbox) == 4:
                    b_new = np.asarray(new_car_bbox, dtype=np.float32)
                    b_old = np.asarray(old_car_bbox, dtype=np.float32)
                    b_shift = float(np.mean(np.abs(b_new - b_old)))
                    if b_shift < 2.0:
                        new_car_bbox = old_car_bbox
                    elif b_shift < 28.0:
                        new_car_bbox = np.round(0.72 * b_old + 0.28 * b_new).astype(int).tolist()
                self.slots[slot_name]["car_bbox"] = new_car_bbox
                self.slots[slot_name]["car_contour"] = (
                    (res.get("full_contour") if res.get("full_contour") is not None else res.get("contour"))
                    if is_occ else None
                )
                new_cent = res.get("centroid") if is_occ else None
                old_cent = self.slots[slot_name].get("car_centroid")
                if new_cent is not None and old_cent is not None:
                    d_c = float(np.hypot(new_cent[0] - old_cent[0], new_cent[1] - old_cent[1]))
                    if d_c < 2.0:
                        new_cent = old_cent
                    elif d_c < 25.0:
                        new_cent = [0.72 * old_cent[0] + 0.28 * new_cent[0], 0.72 * old_cent[1] + 0.28 * new_cent[1]]
                self.slots[slot_name]["car_centroid"] = new_cent
                self.slots[slot_name]["car_slot_iou"] = float(res.get("car_slot_iou", 0.0)) if is_occ else 0.0
                self.slots[slot_name]["car_in_slot_ratio"] = float(res.get("car_in_slot_ratio", 0.0)) if is_occ else 0.0
                self.slots[slot_name]["car_ang_dev"] = float(res.get("ang_dev", 0.0)) if is_occ else 0.0
                self.slots[slot_name]["cable_state"] = c_state
                self.slots[slot_name]["cable_connected"] = is_cable_conn
                self.slots[slot_name]["cable_charger"] = cable_charger
                old_enc = self.slots[slot_name].get("encroached_by")
                new_enc = None if is_occ else res.get("encroached_by")
                self.slots[slot_name]["encroached_by"] = new_enc

                old_status = self.slots[slot_name].get("status", "STANDBY")
                current_status = old_status
                is_mated_ready = bool(is_occ and is_cable_conn and align == "ALIGNED")
                if current_status not in ("WARN_OVERHEAT", "DANGER_OVERHEAT"):
                    if is_mated_ready:
                        if current_status != "CHARGING":
                            self.slots[slot_name]["status"] = "PLUGGED"
                    else:
                        self.slots[slot_name]["status"] = "STANDBY"

                if (
                    old_occ != is_occ
                    or old_align != align
                    or old_settling != is_settling
                    or old_c_state != c_state
                    or old_charger != cable_charger
                    or old_enc != new_enc
                    or old_status != self.slots[slot_name].get("status", "STANDBY")
                ):
                    changed = True

        if changed:
            self.update_telemetry_cards()

    def _get_board_axes(self):
        """Trả về hệ trục (right_vec, up_vec) của sa bàn từ 4 ô chữ P để chuẩn hóa 4 đỉnh EV ở mọi góc xoay 0°..360°."""
        try:
            if hasattr(self, "slots") and all(
                s in self.slots and len(self.slots[s].get("points", [])) == 4
                for s in ("Slot 1", "Slot 2", "Slot 3", "Slot 4")
            ):
                c1 = np.mean(np.array(self.slots["Slot 1"]["points"], dtype=np.float32), axis=0)
                c4 = np.mean(np.array(self.slots["Slot 4"]["points"], dtype=np.float32), axis=0)
                r_vec = c4 - c1
                rn = float(np.linalg.norm(r_vec))
                if rn > 10.0:
                    r_vec = r_vec / rn
                    u_vec = np.array([r_vec[1], -r_vec[0]], dtype=np.float32)
                    return r_vec, u_vec
        except Exception:
            pass
        return None, None

    def _apply_detected_ev_chargers(self, detected_ev, force: bool = False):
        if not hasattr(self, "ev_chargers") or not self.ev_chargers:
            self.ev_chargers = copy.deepcopy(DEFAULT_EV_CHARGERS)
        if not hasattr(self, "_ev_candidate_cache"):
            self._ev_candidate_cache = {}
            self._ev_candidate_count = {}
        r_vec_b, u_vec_b = self._get_board_axes()
        if not self.is_slots_locked and detected_ev:
            self.calib_history_ev.append(detected_ev)
            if len(self.calib_history_ev) > 15:
                self.calib_history_ev.pop(0)
        for k, new_pts in detected_ev.items():
            if len(new_pts) == 4:
                new_pts = order_quad_corners(new_pts, right_vec=r_vec_b, up_vec=u_vec_b, as_int=True)
            if force or k not in self.ev_chargers:
                self.ev_chargers[k] = {"points": new_pts, "status": "ONLINE"}
                self._ev_candidate_cache[k] = None
                self._ev_candidate_count[k] = 0
                continue
            old_pts = self.ev_chargers[k].get("points", [])
            if len(old_pts) == 4 and len(new_pts) == 4:
                old_pts = order_quad_corners(old_pts, right_vec=r_vec_b, up_vec=u_vec_b, as_int=True)
                dists = [np.hypot(old_pts[i][0] - new_pts[i][0], old_pts[i][1] - new_pts[i][1]) for i in range(4)]
                mean_dist = float(np.mean(dists))
                if mean_dist < 2.0:
                    self._ev_candidate_cache[k] = None
                    self._ev_candidate_count[k] = 0
                    continue
                elif mean_dist < 45.0:
                    smoothed = [
                        [
                            int(round(0.65 * old_pts[i][0] + 0.35 * new_pts[i][0])),
                            int(round(0.65 * old_pts[i][1] + 0.35 * new_pts[i][1])),
                        ]
                        for i in range(4)
                    ]
                    self.ev_chargers[k]["points"] = smoothed
                    self._ev_candidate_cache[k] = None
                    self._ev_candidate_count[k] = 0
                else:
                    prev_cand = self._ev_candidate_cache.get(k)
                    if prev_cand is not None and len(prev_cand) == 4:
                        cand_dist = float(np.mean([
                            np.hypot(prev_cand[i][0] - new_pts[i][0], prev_cand[i][1] - new_pts[i][1])
                            for i in range(4)
                        ]))
                        if cand_dist < 18.0:
                            self._ev_candidate_count[k] = self._ev_candidate_count.get(k, 0) + 1
                        else:
                            self._ev_candidate_cache[k] = new_pts
                            self._ev_candidate_count[k] = 1
                    else:
                        self._ev_candidate_cache[k] = new_pts
                        self._ev_candidate_count[k] = 1

                    if self._ev_candidate_count.get(k, 0) >= 2:
                        self.ev_chargers[k]["points"] = new_pts
                        self._ev_candidate_cache[k] = None
                        self._ev_candidate_count[k] = 0
            else:
                self.ev_chargers[k]["points"] = new_pts

    def _apply_detected_slots(self, detected, force: bool = False):
        for k in detected:
            if k in self.slots:
                raw_new_pts = detected[k]
                if len(raw_new_pts) == 4:
                    raw_new_pts = order_quad_corners(raw_new_pts, as_int=True)
                if force:
                    self.slots[k]["points"] = raw_new_pts
                    self._slot_candidate_cache[k] = None
                    self._slot_candidate_count[k] = 0
                    continue
                old_pts = self.slots[k]["points"]
                if len(old_pts) == 4 and len(raw_new_pts) == 4:
                    old_pts = order_quad_corners(old_pts, as_int=True)
                    self.slots[k]["points"] = old_pts
                    new_pts = raw_new_pts

                    dists = [np.hypot(old_pts[i][0] - new_pts[i][0], old_pts[i][1] - new_pts[i][1]) for i in range(4)]
                    mean_dist = float(np.mean(dists))

                    if mean_dist < 1.5:
                        continue
                    elif mean_dist < 55.0:
                        smoothed = []
                        for i in range(4):
                            sx = int(round(0.55 * old_pts[i][0] + 0.45 * new_pts[i][0]))
                            sy = int(round(0.55 * old_pts[i][1] + 0.45 * new_pts[i][1]))
                            smoothed.append([sx, sy])
                        self.slots[k]["points"] = smoothed
                        self._slot_candidate_cache[k] = None
                        self._slot_candidate_count[k] = 0
                    else:
                        prev_cand = self._slot_candidate_cache.get(k)
                        if prev_cand is not None and len(prev_cand) == 4:
                            cand_dist = float(np.mean([np.hypot(prev_cand[i][0] - new_pts[i][0], prev_cand[i][1] - new_pts[i][1]) for i in range(4)]))
                            if cand_dist < 20.0:
                                self._slot_candidate_count[k] = self._slot_candidate_count.get(k, 0) + 1
                            else:
                                self._slot_candidate_cache[k] = new_pts
                                self._slot_candidate_count[k] = 1
                        else:
                            self._slot_candidate_cache[k] = new_pts
                            self._slot_candidate_count[k] = 1

                        if self._slot_candidate_count.get(k, 0) >= 2:
                            self.slots[k]["points"] = new_pts
                            self._slot_candidate_cache[k] = None
                            self._slot_candidate_count[k] = 0
                else:
                    self.slots[k]["points"] = raw_new_pts
        self.lbl_ai_status.configure(text="● AI: Bám vạch sa bàn + EV Car ONNX", text_color="#10b981")

    def run_ai_auto_detect_now(self):
        """Kích hoạt AI quét và khóa ngay 4 ô chữ P + 2 trụ sạc EV trên luồng 1080p"""
        if self.current_raw_frame is None:
            messagebox.showwarning("Cảnh báo", "Vui lòng kết nối Camera trước khi kích hoạt AI.")
            return

        def _task():
            try:
                with self._raw_frame_lock:
                    if self.current_raw_frame is None:
                        return
                    frame_copy = self.current_raw_frame.copy()
                scene_ok, _ = check_parking_scene_visible(frame_copy, None)
                detected = (
                    auto_detect_parking_slots(frame_copy, allow_fallback=False)
                    if scene_ok else None
                )
                detected_ev = (
                    auto_detect_ev_chargers(frame_copy, detected, allow_fallback=False)
                    if (detected and len(detected) == 4 and self._is_ev_detection_enabled())
                    else None
                )
                if detected and len(detected) == 4:
                    def _update_ui():
                        for k in detected:
                            if k in self.slots:
                                pts = detected[k]
                                self.slots[k]["points"] = order_quad_corners(pts, as_int=True) if len(pts) == 4 else pts
                        if detected_ev:
                            self._apply_detected_ev_chargers(detected_ev, force=True)
                        self.has_detected_target = True
                        self.scene_has_parking_lot = True
                        self._scene_initialized = True
                        self.lock_slots(auto=False)
                        self.update_telemetry_cards()
                    self.after(0, _update_ui)
                else:
                    def _notify_retry():
                        self.lbl_ai_status.configure(
                            text="● AI: Chưa thấy trọn vẹn viền 4 ô - hãy để trống sa bàn rồi thử lại",
                            text_color="#f59e0b"
                        )
                        self.show_toast(
                            "Chưa Bao Trọn 4 Ô",
                            "AI đã tự loại bỏ khung hình bị khuất/không bám trọn viền 4 ô. Hãy giữ trống 4 ô chữ P và thử quét lại!"
                        )
                    self.after(0, _notify_retry)
            except Exception as e:
                self.after(0, lambda err=e: messagebox.showerror("Lỗi AI", f"Không thể nhận diện tự động: {err}"))

        self.lbl_ai_status.configure(text="● AI: Đang quét tìm 4 ô đỗ...", text_color="#f59e0b")
        threading.Thread(target=_task, daemon=True).start()

    def reset_to_default_slots(self):
        """Khôi phục tọa độ chuẩn mặc định và mở khóa để căn chỉnh lại"""
        self.slots = copy.deepcopy(DEFAULT_SLOTS)
        self.save_slots()
        self.unlock_slots()
        self.lbl_ai_status.configure(text="● AI: Đã khôi phục 4 ô chuẩn (Chưa khóa)", text_color="#38bdf8")
        self.show_toast("Khôi phục", "Đã nạp lại tọa độ chuẩn 1080p và mở khóa để camera tự động căn chỉnh lại!")
        self.update_telemetry_cards()

    def build_rtsp_url(self):
        mode = self.seg_source.get()
        if mode == "Webcam PC":
            return 0
        else:
            ip = self.entry_ip.get().strip()
            port = self.entry_port.get().strip() or "554"
            code = urllib.parse.quote(self.entry_code.get().strip(), safe="")
            return f"rtsp://admin:{code}@{ip}:{port}/h264/ch1/main"

    # THIẾT KẾ GIAO DIỆN CUSTOMTKINTER
    def setup_ui(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.setup_header()

        self.content_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.content_frame.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 12))
        self.content_frame.grid_rowconfigure(0, weight=1)

        self.content_frame.grid_columnconfigure(0, weight=1)
        self.content_frame.grid_columnconfigure(1, weight=0, minsize=380)

        self.setup_left_panel()

        self.setup_right_sidebar()

    def setup_header(self):
        self.header_frame = ctk.CTkFrame(self, height=58, corner_radius=0, fg_color=("#ffffff", "#18181b"))
        self.header_frame.grid(row=0, column=0, sticky="ew", padx=0, pady=(0, 8))
        self.header_frame.grid_columnconfigure(1, weight=1)

        brand_frame = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        brand_frame.grid(row=0, column=0, padx=16, pady=8, sticky="w")

        title_lbl = ctk.CTkLabel(
            brand_frame,
            text="SMART EV PARKING & CHARGING SAFETY",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=("#059669", "#22c55e")
        )
        title_lbl.pack(side="left", padx=(0, 8))

        status_center = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        status_center.grid(row=0, column=1, padx=10, pady=8)

        self.lbl_clock = ctk.CTkLabel(
            status_center,
            text="--:--:--",
            font=ctk.CTkFont(size=13, weight="normal"),
            text_color=("#64748b", "#94a3b8")
        )
        self.lbl_clock.pack(side="left", padx=10)

        self.lbl_header_status = ctk.CTkLabel(
            status_center,
            text="● Chưa kết nối",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#ef4444"
        )
        self.lbl_header_status.pack(side="left", padx=10)

        actions_frame = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        actions_frame.grid(row=0, column=2, padx=16, pady=8, sticky="e")

        self._theme_mode = "Dark"
        self._icon_moon, self._icon_sun = self._create_theme_icons()
        self.btn_theme_toggle = ctk.CTkButton(
            actions_frame,
            text="",
            image=self._icon_moon,
            width=36,
            height=32,
            corner_radius=8,
            fg_color=("#e2e8f0", "#27272a"),
            hover_color=("#cbd5e1", "#3f3f46"),
            command=self.toggle_theme
        )
        self.btn_theme_toggle.pack(side="left", padx=4)

        btn_snap = ctk.CTkButton(
            actions_frame,
            text="Chụp ảnh",
            width=96,
            height=32,
            corner_radius=8,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color="#0284c7",
            hover_color="#0369a1",
            command=self.take_snapshot
        )
        btn_snap.pack(side="left", padx=4)

        btn_folder = ctk.CTkButton(
            actions_frame,
            text="Thư mục",
            width=85,
            height=32,
            corner_radius=8,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=("#e2e8f0", "#27272a"),
            text_color=("#1e293b", "#e4e4e7"),
            hover_color=("#cbd5e1", "#3f3f46"),
            command=self.open_snapshot_dir
        )
        btn_folder.pack(side="left", padx=4)

    def setup_left_panel(self):
        left_container = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        left_container.grid(row=0, column=0, sticky="nsew", padx=(0, 10), pady=0)
        left_container.grid_rowconfigure(0, weight=1)
        left_container.grid_columnconfigure(0, weight=1)

        self.video_card = ctk.CTkFrame(
            left_container,
            corner_radius=12,
            fg_color=("#f8fafc", "#09090b"),
            border_width=1,
            border_color=("#e2e8f0", "#27272a")
        )
        self.video_card.grid(row=0, column=0, sticky="nsew", padx=0, pady=(0, 8))
        self.video_card.grid_rowconfigure(1, weight=1)
        self.video_card.grid_columnconfigure(0, weight=1)

        video_top_bar = ctk.CTkFrame(self.video_card, height=36, corner_radius=8, fg_color=("#f1f5f9", "#18181b"))
        video_top_bar.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        video_top_bar.grid_columnconfigure(0, weight=1)

        init_loc = self._get_active_location_tag()
        init_ip = self.config.get("camera_ip", "192.168.1.139")
        init_port = self.config.get("rtsp_port", 554)
        self.lbl_stream_info = ctk.CTkLabel(
            video_top_bar,
            text=f"[{init_loc}] rtsp://{init_ip}:{init_port}/h264/ch1/main (1080p)",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=("#334155", "#94a3b8")
        )
        self.lbl_stream_info.pack(side="left", padx=10)

        self.lbl_res_pill = ctk.CTkLabel(
            video_top_bar,
            text="1920x1080 Full HD",
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color="#0369a1",
            text_color="#ffffff",
            corner_radius=6,
            padx=8,
            pady=1
        )
        self.lbl_res_pill.pack(side="right", padx=(4, 8), pady=3)

        self.lbl_fps_pill = ctk.CTkLabel(
            video_top_bar,
            text="FPS: 0.0",
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color=("#e2e8f0", "#27272a"),
            text_color=("#0f172a", "#38bdf8"),
            corner_radius=6,
            padx=8,
            pady=1
        )
        self.lbl_fps_pill.pack(side="right", padx=4, pady=3)

        self.video_canvas = tk.Canvas(self.video_card, bg="#020617", highlightthickness=0)
        self.video_canvas.grid(row=1, column=0, sticky="nsew", padx=8, pady=4)
        self.video_canvas.bind("<Button-1>", self._on_canvas_click)
        self.video_canvas.bind("<Motion>", self._on_canvas_motion)
        self.video_canvas.bind("<Button-3>", self._on_canvas_right_click)

        video_bot_bar = ctk.CTkFrame(self.video_card, height=32, corner_radius=8, fg_color=("#f1f5f9", "#18181b"))
        video_bot_bar.grid(row=2, column=0, sticky="ew", padx=8, pady=(4, 8))

        self.lbl_ai_status = ctk.CTkLabel(
            video_bot_bar,
            text="● AI: ĐÃ KHÓA 4 Ô ĐỖ - ĐANG GIÁM SÁT XE" if self.is_slots_locked else "● AI: Sẵn sàng tự động bám vạch 4 ô chữ P",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#10b981"
        )
        self.lbl_ai_status.pack(side="left", padx=10, pady=3)

        self.lbl_quality_note = ctk.CTkLabel(
            video_bot_bar,
            text="Zero-Touch Snap • Sai số viền < 5.5px",
            font=ctk.CTkFont(size=11),
            text_color=("#64748b", "#94a3b8")
        )
        self.lbl_quality_note.pack(side="right", padx=10, pady=3)

        self.esp_sensor_bar = ctk.CTkFrame(
            left_container,
            height=34,
            corner_radius=8,
            fg_color=("#fef3c7", "#292014"),
            border_width=1,
            border_color=("#f59e0b", "#78350f"),
        )
        self.esp_sensor_bar.grid(row=1, column=0, sticky="ew", padx=0, pady=(0, 6))
        self.lbl_esp_sensor_report = ctk.CTkLabel(
            self.esp_sensor_bar,
            text="CHƯA KẾT NỐI ESP32 (:18892) — Chưa nhận dữ liệu khoảng cách (HC-SR04) & nhiệt độ (DS18B20)",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("#b45309", "#fbbf24"),
            anchor="w",
        )
        self.lbl_esp_sensor_report.pack(fill="x", padx=10, pady=5)

        self.setup_telemetry_cards(left_container)

    def setup_telemetry_cards(self, parent):
        self.telemetry_frame = ctk.CTkFrame(parent, height=102, fg_color="transparent")
        self.telemetry_frame.grid(row=2, column=0, sticky="ew", padx=0, pady=0)
        for i in range(4):
            self.telemetry_frame.grid_columnconfigure(i, weight=1)

        self.slot_cards = {}
        slot_defaults = [
            ("Slot 1", "A01", "Trống", "--.-°C", "-- cm", "#94a3b8"),
            ("Slot 2", "A02", "Trống", "--.-°C", "-- cm", "#94a3b8"),
            ("Slot 3", "A03", "Trống", "--.-°C", "-- cm", "#94a3b8"),
            ("Slot 4", "A04", "Trống", "--.-°C", "-- cm", "#94a3b8"),
        ]

        for i, (name, slot_code, status_text, temp_str, dist_str, col) in enumerate(slot_defaults):
            card = ctk.CTkFrame(
                self.telemetry_frame,
                corner_radius=10,
                fg_color=("#ffffff", "#18181b"),
                border_width=1,
                border_color=("#e2e8f0", "#27272a")
            )
            card.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6), pady=0)

            top_r = ctk.CTkFrame(card, fg_color="transparent")
            top_r.pack(fill="x", padx=10, pady=(6, 1))
            lbl_title = ctk.CTkLabel(
                top_r,
                text=f"{name} [P]",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=col
            )
            lbl_title.pack(side="left")

            lbl_esp_tag = ctk.CTkLabel(
                top_r,
                text=f"{slot_code} • CHỜ ESP",
                font=ctk.CTkFont(size=10, weight="bold"),
                text_color="#94a3b8"
            )
            lbl_esp_tag.pack(side="right")

            lbl_status = ctk.CTkLabel(
                card,
                text=status_text,
                font=ctk.CTkFont(size=11),
                text_color=("#334155", "#cbd5e1")
            )
            lbl_status.pack(anchor="w", padx=10, pady=0)

            row_sens = ctk.CTkFrame(card, fg_color="transparent")
            row_sens.pack(fill="x", padx=10, pady=(2, 2))

            lbl_temp = ctk.CTkLabel(
                row_sens,
                text=temp_str,
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=col
            )
            lbl_temp.pack(side="left")

            lbl_dist = ctk.CTkLabel(
                row_sens,
                text=dist_str,
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=("#0284c7", "#38bdf8")
            )
            lbl_dist.pack(side="right")

            prog = ctk.CTkProgressBar(card, height=6, corner_radius=4, progress_color=col)
            prog.pack(fill="x", padx=10, pady=(2, 7))
            prog.set(0.0)

            self.slot_cards[name] = {
                "card": card,
                "lbl_title": lbl_title,
                "lbl_esp_tag": lbl_esp_tag,
                "lbl_status": lbl_status,
                "lbl_temp": lbl_temp,
                "lbl_dist": lbl_dist,
                "prog": prog
            }

    def update_telemetry_cards(self):
        camera_obstructed = (
            self.is_connected
            and self.is_slots_locked
            and (not getattr(self, "scene_has_parking_lot", False))
        )
        waiting_target = (
            self.is_connected
            and (not self.is_slots_locked)
            and (
                (not getattr(self, "has_detected_target", False))
                or (not getattr(self, "scene_has_parking_lot", False))
            )
        )
        for name, info in self.slots.items():
            if name in self.slot_cards:
                temp = info.get("temp", 30.0)
                status = info.get("status", "STANDBY")
                occupied = info.get("occupied", False)
                align = info.get("alignment", "NONE")
                c_state = info.get("cable_state", "CONNECTED" if info.get("cable_connected", False) else "NONE")
                cable_conn = (c_state == "CONNECTED") and occupied
                cable_in_slot = (c_state == "IN_SLOT_UNPLUGGED")
                cable_charger = info.get("cable_charger")
                ev_short = cable_charger[-4:] if cable_charger else "EV"

                is_settling = info.get("settling", False)
                is_demo_slot = name in getattr(self, "demo_overrides", set())
                is_mated_live = bool(occupied and align == "ALIGNED" and cable_conn)
                if status == "DANGER_OVERHEAT" or (temp and temp >= 60.0):
                    col = "#ef4444"
                    txt = "Nguy hiểm cháy!"
                    temp_txt = f"{temp:.1f}°C"
                    prog_val = min(1.0, max(0.0, temp / 80.0))
                elif status == "WARN_OVERHEAT" or (temp and temp >= 40.0):
                    col = "#f59e0b"
                    txt = "Cảnh báo T°"
                    temp_txt = f"{temp:.1f}°C"
                    prog_val = min(1.0, max(0.0, temp / 80.0))
                elif camera_obstructed:
                    col = "#f59e0b"
                    txt = "Vật cản che khuất"
                    temp_txt = "--.-°C"
                    prog_val = 0.0
                elif waiting_target:
                    col = "#64748b"
                    txt = "Chờ thấy đối tượng..."
                    temp_txt = "--.-°C"
                    prog_val = 0.0
                elif occupied and str(info.get("esp_stop_reason") or "") and self._is_esp_edge_fresh():
                    col = "#f97316"
                    txt = "Đã ngắt sạc"
                    temp_txt = f"{temp:.1f}°C" if (temp and temp > 0) else "--.-°C"
                    prog_val = 0.0
                elif occupied and bool(info.get("esp_charge_full", False)) and self._is_esp_edge_fresh():
                    col = "#0ea5e9"
                    txt = "Đã sạc đầy"
                    temp_txt = f"{temp:.1f}°C" if (temp and temp > 0) else "--.-°C"
                    prog_val = 1.0
                elif (status == "CHARGING" and (is_demo_slot or is_mated_live)) or (
                        occupied and bool(info.get("esp_charging", False)) and self._is_esp_edge_fresh()):
                    col = "#10b981"
                    txt = f"Đang sạc ({ev_short})" if cable_conn else "Đang sạc: Chuẩn"
                    temp_txt = f"{temp:.1f}°C" if (temp and temp > 0) else "--.-°C"
                    prog_val = min(1.0, max(0.0, temp / 80.0)) if (temp and temp > 0) else 0.35
                elif is_mated_live or (status == "PLUGGED" and is_demo_slot):
                    col = "#10b981"
                    txt = f"Đã cắm dây ({ev_short})"
                    temp_txt = f"{temp:.1f}°C" if (temp and temp > 0) else "--.-°C"
                    prog_val = min(1.0, max(0.0, temp / 80.0)) if (temp and temp > 0) else 0.0
                elif is_settling:
                    col = "#94a3b8"
                    txt = "Trống"
                    temp_txt = "--.-°C"
                    prog_val = 0.0
                else:
                    if not occupied:
                        enc_by = info.get("encroached_by")
                        if enc_by:
                            enc_num = enc_by[-1] if isinstance(enc_by, str) and enc_by[-1].isdigit() else ""
                            col = "#f97316"
                            txt = f"Bị xe Ô {enc_num} lấn ô" if enc_num else "Bị xe bên lấn ô"
                        elif cable_in_slot:
                            col = "#f59e0b"
                            txt = "Dây trong ô • Chưa kết nối"
                        else:
                            col = "#94a3b8"
                            txt = "Trống • Chưa đưa dây vào ô"
                        temp_txt = "--.-°C"
                        prog_val = 0.0
                    elif align == "MISALIGNED":
                        col = "#ef4444"
                        if cable_conn:
                            txt = f"Đỗ lệch • Đã kết nối dây ({ev_short})"
                        elif cable_in_slot:
                            txt = "Đỗ lệch • Dây trong ô chưa kết nối"
                        else:
                            txt = "Đỗ lệch • Chưa đưa dây vào ô"
                        temp_txt = f"{temp:.1f}°C" if (temp and temp > 0) else "--.-°C"
                        prog_val = min(1.0, max(0.0, temp / 80.0)) if (temp and temp > 0) else 0.0
                    elif align == "TILTED":
                        col = "#f59e0b"
                        if cable_conn:
                            txt = f"Đỗ chéo • Đã kết nối dây ({ev_short})"
                        elif cable_in_slot:
                            txt = "Đỗ chéo • Dây trong ô chưa kết nối"
                        else:
                            txt = "Đỗ chéo • Chưa đưa dây vào ô"
                        temp_txt = f"{temp:.1f}°C" if (temp and temp > 0) else "--.-°C"
                        prog_val = min(1.0, max(0.0, temp / 80.0)) if (temp and temp > 0) else 0.0
                    else:
                        if cable_in_slot:
                            col = "#38bdf8"
                            txt = "Dây đã vào ô • Chưa kết nối"
                        else:
                            col = "#10b981"
                            txt = "Đỗ đúng • Chưa đưa dây vào ô"
                        temp_txt = f"{temp:.1f}°C" if (temp and temp > 0) else "--.-°C"
                        prog_val = min(1.0, max(0.0, temp / 80.0)) if (temp and temp > 0) else 0.0

                widgets = self.slot_cards[name]
                slot_idx_num = name[-1] if name and name[-1].isdigit() else "1"
                slot_code = f"A0{slot_idx_num}"
                esp_live = self._is_esp_edge_fresh()
                esp_dist = info.get("esp_dist_cm")
                esp_ultra_ok = info.get("esp_ultra_ok")
                esp_temp_c = info.get("esp_temp_c")
                esp_temp_ok = info.get("esp_temp_ok")
                esp_temp_active = bool(info.get("esp_temp_active", False))

                has_sensor_fault = False
                if esp_live:
                    if esp_temp_ok is False:
                        temp_disp = "T: LỖI"
                        temp_col = "#ef4444"
                        has_sensor_fault = True
                    elif esp_temp_c is not None:
                        temp_disp = f"{esp_temp_c:.1f}°C"
                        temp_col = "#ef4444" if esp_temp_c >= 60.0 else ("#f59e0b" if esp_temp_c >= 40.0 else "#10b981")
                        prog_val = min(1.0, max(0.0, esp_temp_c / 80.0))
                    elif esp_temp_active:
                        temp_disp = "T: MẤT"
                        temp_col = "#ef4444"
                        has_sensor_fault = True
                    else:
                        temp_disp = "T: --"
                        temp_col = "#f59e0b"
                        has_sensor_fault = True

                    esp_ultra_oor = bool(info.get("esp_ultra_oor", False))
                    if esp_ultra_ok is False or esp_dist is None or esp_dist <= 0.0:
                        dist_disp = "SA: LỖI"
                        dist_col = "#ef4444"
                        has_sensor_fault = True
                    elif esp_ultra_oor or esp_dist >= 199.5:
                        dist_disp = ">200cm"
                        dist_col = "#94a3b8"
                    else:
                        dist_disp = f"{esp_dist:.1f}cm"
                        dist_col = "#10b981" if esp_dist <= 5.0 else "#38bdf8"

                    esp_tag_txt = f"{slot_code} • LỖI CB!" if has_sensor_fault else f"{slot_code} • ESP OK"
                    esp_tag_col = "#ef4444" if has_sensor_fault else "#10b981"
                    border_col = ("#ef4444", "#dc2626") if has_sensor_fault else ("#e2e8f0", "#27272a")
                else:
                    temp_disp = temp_txt if temp_txt != "--.-°C" else "--.-°C"
                    temp_col = col
                    dist_disp = "-- cm"
                    dist_col = "#64748b"
                    esp_tag_txt = f"{slot_code} • CHỜ ESP"
                    esp_tag_col = "#f59e0b"
                    border_col = ("#e2e8f0", "#27272a")

                widgets["card"].configure(border_color=border_col)
                widgets["lbl_title"].configure(text_color=col)
                if "lbl_esp_tag" in widgets:
                    widgets["lbl_esp_tag"].configure(text=esp_tag_txt, text_color=esp_tag_col)
                widgets["lbl_status"].configure(text=txt)
                widgets["lbl_temp"].configure(text=temp_disp, text_color=temp_col)
                if "lbl_dist" in widgets:
                    widgets["lbl_dist"].configure(text=dist_disp, text_color=dist_col)
                widgets["prog"].configure(progress_color=temp_col if esp_live else col)
                widgets["prog"].set(prog_val)

        if (
            not self.is_slots_locked
            and not bool(getattr(self, "demo_overrides", None))
            and not bool(getattr(self, "var_pccc", False))
        ):
            return
        # 22/12 (phien chay that): 2 luong cung gui (AI + giao dien) voi trang thai day / co che KHAC NHAU -> ESP32 / Web
        # nhay CONNECTED <-> NONE ~7.6 lan/phut. Luong AI vua gui (< DIRECT_PUB_PRIORITY_SEC) -> giao dien khong gui.
        ai_publishing = (time.monotonic() - getattr(self, "_last_direct_pub", -1e9)) < DIRECT_PUB_PRIORITY_SEC
        if getattr(self, "web_bridge", None) is not None and not (ai_publishing and not getattr(self, "demo_overrides", None)
                                                                  and not getattr(self, "var_pccc", False)) and (
            self.is_connected
            or bool(getattr(self, "demo_overrides", None))
            or bool(getattr(self, "var_pccc", False))
        ):
            need_snap = any(
                bool(info.get("occupied", False))
                and str(info.get("alignment", "NONE") or "NONE").upper() in ("TILTED", "MISALIGNED")
                for info in self.slots.values()
            )
            live_cam_frame = None
            if need_snap and not camera_obstructed:
                with self._raw_frame_lock:
                    live_cam_frame = self.current_raw_frame if self.current_raw_frame is not None else self.current_osd_frame
            with self._barrier_lock:
                cur_barrier = dict(self.latest_barrier_state) if isinstance(self.latest_barrier_state, dict) else None
            self.web_bridge.publish(
                self.slots,
                is_locked=bool(self.is_slots_locked or getattr(self, "demo_overrides", None)),
                occluded=bool(camera_obstructed),
                pccc_alarm=bool(getattr(self, "var_pccc", False)),
                gate_occupied=bool(getattr(self, "gate_occupied", False)),
                live_frame=live_cam_frame,
                barrier_state=cur_barrier,
            )

    @staticmethod
    def _count_fault_locked_empty_slots(esp_data, committed_res) -> int:
        """So o TRONG dang bi ESP32 KHOA (loi nhiet tempFault, hoac HC-SR04 + Camera cung loi) -> barie coi nhu o da day."""
        slots = esp_data.get("slots") if isinstance(esp_data, dict) else None
        if not isinstance(slots, list):
            return 0
        id_map = {"A01": "Slot 1", "A02": "Slot 2", "A03": "Slot 3", "A04": "Slot 4"}
        res = committed_res if isinstance(committed_res, dict) else {}
        cnt = 0
        for idx, raw_s in enumerate(slots[:4]):
            if not isinstance(raw_s, dict):
                continue
            if not (bool(raw_s.get("locked", False)) or bool(raw_s.get("tempFault", False))):
                continue
            name = id_map.get(str(raw_s.get("id") or "").upper(), f"Slot {idx + 1}")
            if bool((res.get(name) or {}).get("occupied", False)):
                continue   # O loi dang co xe da tinh trong occupied_slots_count
            cnt += 1
        return cnt

    def _is_esp_edge_fresh(self) -> bool:
        last_rx = float(getattr(self, "_esp_last_rx_mono", 0.0) or 0.0)
        return (
            isinstance(getattr(self, "latest_esp_edge_data", None), dict)
            and last_rx > 0.0
            and (time.monotonic() - last_rx) <= 12.0
        )

    def _refresh_esp_sensor_diagnostics(self):
        """Xác thực khoảng cách (HC-SR04), nhiệt độ (DS18B20) & khí (MQ-2) từ ESP32 và báo cáo ngay mọi cảm biến lỗi/không."""
        bar = getattr(self, "esp_sensor_bar", None)
        lbl = getattr(self, "lbl_esp_sensor_report", None)
        fresh = self._is_esp_edge_fresh()
        edge = getattr(getattr(self, "web_bridge", None), "edge_link", None)
        snap = edge.snapshot() if edge is not None else {}
        esp_ip = str(snap.get("espIp") or (self.latest_esp_edge_data or {}).get("localIp") or "").strip()
        rtt_ms = snap.get("lastRttMs")
        rtt_txt = f" • {rtt_ms:.1f}ms" if isinstance(rtt_ms, (int, float)) else ""

        if not fresh:
            msg = "CHƯA KẾT NỐI ESP32 (:18892) — Chưa nhận được dữ liệu khoảng cách (HC-SR04) & nhiệt độ (DS18B20)"
            self._esp_sensor_report = {"paired": False, "faults": ["Chưa kết nối ESP32"], "summary": msg}
            if bar is not None:
                bar.configure(fg_color=("#fef3c7", "#292014"), border_color=("#f59e0b", "#78350f"))
            if lbl is not None:
                lbl.configure(text=msg, text_color=("#b45309", "#fbbf24"))
            return

        esp_data = self.latest_esp_edge_data or {}
        faults = []
        ultra_ok_cnt = 0
        temp_ok_cnt = 0
        slot_pairs = [("Slot 1", "A01"), ("Slot 2", "A02"), ("Slot 3", "A03"), ("Slot 4", "A04")]

        for s_name, s_code in slot_pairs:
            s_info = self.slots.get(s_name, {})
            d_val = s_info.get("esp_dist_cm")
            u_ok = s_info.get("esp_ultra_ok")
            t_val = s_info.get("esp_temp_c")
            t_ok = s_info.get("esp_temp_ok")
            t_act = bool(s_info.get("esp_temp_active", False))

            if u_ok is False or d_val is None or d_val <= 0.0:
                faults.append(f"{s_code}: Lỗi phần cứng siêu âm (không phản hồi ECHO)")
            else:
                ultra_ok_cnt += 1

            if t_ok is False:
                faults.append(f"{s_code}: Lỗi DS18B20")
            elif t_val is None:
                if t_act:
                    faults.append(f"{s_code}: Mất tín hiệu nhiệt độ")
                else:
                    faults.append(f"{s_code}: Chưa trả về T°C")
            else:
                temp_ok_cnt += 1

        gas_ok = esp_data.get("gas_ok", True) is not False
        gas_pct = esp_data.get("gas_pct")
        if (not gas_ok) or gas_pct is None:
            faults.append("MQ-2: Lỗi/không trả về khí gas")
            gas_txt = "MQ-2: LỖI"
        else:
            gas_txt = f"MQ-2: {gas_pct}%"

        act = esp_data.get("actuators") if isinstance(esp_data.get("actuators"), dict) else {}
        relay_txt = str(act.get("relay") or "--")
        gate_txt = str(act.get("gate") or "--")
        m_paired = esp_data.get("espNowMasterPaired")
        m_web = esp_data.get("espNowMasterWebOk")
        if m_paired is True:
            master_txt = "  •  ESP8266 Master: WEB-OK" if m_web else "  •  ESP8266 Master: ESP-NOW OK"
        elif m_paired is False:
            master_txt = "  •  ESP8266 Master: CHỜ"
        else:
            master_txt = ""

        if faults:
            preview = " | ".join(faults[:4])
            if len(faults) > 4:
                preview += f" (+{len(faults) - 4} lỗi)"
            msg = f"BÁO CÁO LỖI CẢM BIẾN ESP32 ({esp_ip}{rtt_txt}): {preview}{master_txt}"
            self._esp_sensor_report = {"paired": True, "faults": faults, "summary": msg}
            if bar is not None:
                bar.configure(fg_color=("#fee2e2", "#3b0a0a"), border_color=("#ef4444", "#dc2626"))
            if lbl is not None:
                lbl.configure(text=msg, text_color=("#b91c1c", "#fca5a5"))
            sig = "|".join(faults)
            now_m = time.monotonic()
            if sig != self._last_esp_fault_log_sig or (now_m - self._last_esp_fault_log_ts) >= 30.0:
                self._last_esp_fault_log_sig = sig
                self._last_esp_fault_log_ts = now_m
                print(f"[ESP32] [CANH BAO] Xac thuc cam bien phat hien loi ({esp_ip}): " + " ; ".join(faults))
        else:
            msg = (
                f"ESP32 ⇄ CAM OK ({esp_ip}{rtt_txt})  •  "
                f"Siêu âm: {ultra_ok_cnt}/4 OK  •  Nhiệt độ: {temp_ok_cnt}/4 OK  •  "
                f"{gas_txt}  •  Relay: {relay_txt}  •  Barie: {gate_txt}{master_txt}"
            )
            self._esp_sensor_report = {"paired": True, "faults": [], "summary": msg}
            if bar is not None:
                bar.configure(fg_color=("#dcfce7", "#052e16"), border_color=("#10b981", "#16a34a"))
            if lbl is not None:
                lbl.configure(text=msg, text_color=("#047857", "#86efac"))
            if self._last_esp_fault_log_sig != "OK":
                self._last_esp_fault_log_sig = "OK"
                self._last_esp_fault_log_ts = time.monotonic()
                print(f"[ESP32] Xac thuc cam bien thanh cong ({esp_ip}): 4/4 HC-SR04 + 4/4 DS18B20 + {gas_txt} OK!")

    def _tick_esp_sensor_freshness(self):
        if not getattr(self, "is_app_running", True):
            return
        prev_paired = bool((getattr(self, "_esp_sensor_report", None) or {}).get("paired", False))
        now_fresh = self._is_esp_edge_fresh()
        if prev_paired and not now_fresh:
            self._refresh_esp_sensor_diagnostics()
            self.update_telemetry_cards()
        self._safe_after(2000, self._tick_esp_sensor_freshness)

    def _remember_esp_ip(self, esp_ip: str):
        """21/12: ESP32 da noi -> ghi IP that vao dung che do (thay mau .x); cap nhat o nhap neu dang o che do do."""
        ip = str(esp_ip or "").strip()
        prof = profile_for_ip(ip.split(":")[0])
        if not prof or esp_ip_is_pattern(ip):
            return
        esp_ips = self.config.setdefault("esp_lan_ips", copy.deepcopy(DEFAULT_ESP_LAN_IPS))
        if esp_ips.get(prof) == ip:
            return
        esp_ips[prof] = ip
        if prof == self._current_profile():
            self.config["esp_lan_ip"] = ip
            ent = getattr(self, "entry_esp_ip", None)
            if ent is not None:
                ent.delete(0, "end")
                ent.insert(0, ip)
        try:
            self._write_split_configs()
        except Exception:
            pass

    def _on_esp_edge_status(self, paired: bool, esp_ip: str, rtt_ms, _msg: str):
        def _apply():
            lbl = getattr(self, "lbl_esp_edge_status", None)
            if lbl is None:
                return
            if paired and esp_ip:
                self._remember_esp_ip(esp_ip)
                rtt_txt = f" · {rtt_ms:.1f} ms" if isinstance(rtt_ms, (int, float)) else ""
                prio = ""
                if isinstance(self.latest_esp_edge_data, dict):
                    p_lvl = str(self.latest_esp_edge_data.get("priorityLevel") or "").strip()
                    if p_lvl:
                        prio = f" [{p_lvl}]"
                lbl.configure(
                    text=f"ESP32 LAN: Đã kết nối {esp_ip}{rtt_txt}{prio}",
                    text_color="#10b981",
                )
            else:
                lbl.configure(
                    text="ESP32 LAN: Chưa kết nối (đang tìm :18892)...",
                    text_color=("#d97706", "#fbbf24"),
                )
            self._refresh_esp_sensor_diagnostics()
        self._safe_after(0, _apply)

    def _on_esp_edge_telemetry(self, esp_data: dict):
        if not isinstance(esp_data, dict):
            return
        data_copy = copy.deepcopy(esp_data)

        def _apply_telem():
            if not getattr(self, "is_app_running", True):
                return
            self.latest_esp_edge_data = data_copy
            self._esp_last_rx_mono = time.monotonic()
            changed = False
            if not getattr(self, "demo_overrides", None):
                in_slots = data_copy.get("slots")
                if isinstance(in_slots, list):
                    id_map = {"A01": "Slot 1", "A02": "Slot 2", "A03": "Slot 3", "A04": "Slot 4"}
                    for idx, raw_s in enumerate(in_slots[:4]):
                        if not isinstance(raw_s, dict):
                            continue
                        slot_name = id_map.get(str(raw_s.get("id") or "").upper(), f"Slot {idx + 1}")
                        if slot_name not in self.slots:
                            continue
                        slot_obj = self.slots[slot_name]

                        t_active = bool(raw_s.get("tempActive", False))
                        t_ok_raw = raw_s.get("tempOk")
                        t_ok = bool(t_ok_raw) if isinstance(t_ok_raw, bool) else None
                        t_val_raw = raw_s.get("tempC")
                        new_t_c = None
                        if t_val_raw is not None:
                            try:
                                new_t_c = round(float(t_val_raw), 1)
                            except (TypeError, ValueError):
                                new_t_c = None

                        u_ok_raw = raw_s.get("ultraOk")
                        u_ok = bool(u_ok_raw) if isinstance(u_ok_raw, bool) else None
                        u_oor = bool(raw_s.get("ultraOor", False))
                        d_val_raw = raw_s.get("distCm")
                        new_dist = None
                        if d_val_raw is not None:
                            try:
                                new_dist = round(float(d_val_raw), 1)
                            except (TypeError, ValueError):
                                new_dist = None

                        new_temp_compat = new_t_c if (new_t_c is not None and t_ok is not False) else 0.0
                        # O bi ESP32 KHOA (loi nhiet / HC-SR04 + Camera cung loi) -> ve o khoa giua o tren OSD
                        new_locked = bool(raw_s.get("locked", False)) or bool(raw_s.get("tempFault", False))
                        new_lock_reason = (
                            "LOI NHIET" if bool(raw_s.get("tempFault", False))
                            else ("SA + CAM LOI" if bool(raw_s.get("senseFault", False)) else ("KHOA" if new_locked else ""))
                        )
                        new_full, new_stop = parse_esp_charge_end(raw_s)
                        new_chg = parse_esp_charging(raw_s)
                        if (slot_obj.get("esp_charge_full") != new_full or slot_obj.get("esp_stop_reason") != new_stop
                                or slot_obj.get("esp_charging") != new_chg):
                            slot_obj["esp_charge_full"] = new_full
                            slot_obj["esp_stop_reason"] = new_stop   # MANUAL / UNPLUG / RELAY (chi luu du lieu, OSD ghi DISCHARGED)
                            slot_obj["esp_charging"] = new_chg       # ESP32 dang cap sac (status CHARGING / PWM > 0)
                            changed = True
                        if slot_obj.get("esp_locked") != new_locked or slot_obj.get("esp_lock_reason") != new_lock_reason:
                            slot_obj["esp_locked"] = new_locked
                            slot_obj["esp_lock_reason"] = new_lock_reason
                            changed = True
                        if (
                            slot_obj.get("temp") != new_temp_compat
                            or slot_obj.get("esp_temp_c") != new_t_c
                            or slot_obj.get("esp_temp_ok") != t_ok
                            or slot_obj.get("esp_temp_active") != t_active
                            or slot_obj.get("esp_dist_cm") != new_dist
                            or slot_obj.get("esp_ultra_ok") != u_ok
                            or slot_obj.get("esp_ultra_oor") != u_oor
                        ):
                            slot_obj["temp"] = new_temp_compat
                            slot_obj["esp_temp_c"] = new_t_c
                            slot_obj["esp_temp_ok"] = t_ok
                            slot_obj["esp_temp_active"] = t_active
                            slot_obj["esp_dist_cm"] = new_dist
                            slot_obj["esp_ultra_ok"] = u_ok
                            slot_obj["esp_ultra_oor"] = u_oor
                            changed = True

            self._refresh_esp_sensor_diagnostics()
            if changed:
                self.update_telemetry_cards()

            now_m = time.monotonic()
            if now_m - getattr(self, "_last_esp_ui_ts", 0.0) >= 1.2:
                self._last_esp_ui_ts = now_m
                edge = getattr(getattr(self, "web_bridge", None), "edge_link", None)
                if edge is not None:
                    snap = edge.snapshot()
                    self._on_esp_edge_status(
                        bool(snap.get("paired")),
                        str(snap.get("espIp") or ""),
                        snap.get("lastRttMs"),
                        "",
                    )

        self._safe_after(0, _apply_telem)

    def _trigger_esp_edge_scan(self):
        self._sync_web_bridge_inputs()
        if getattr(self, "web_bridge", None) is not None:
            self.web_bridge.trigger_esp_discovery()
        if hasattr(self, "lbl_esp_edge_status"):
            self.lbl_esp_edge_status.configure(
                text="ESP32 LAN: Đang chủ động quét Wi-Fi (:18892)...",
                text_color=("#0284c7", "#38bdf8"),
            )

    # CỘT PHẢI: BẢNG ĐIỀU KHIỂN CỐ ĐỊNH KÍCH THƯỚC
    def setup_right_sidebar(self):
        self.sidebar_card = ctk.CTkFrame(
            self.content_frame,
            width=380,
            corner_radius=12,
            fg_color=("#ffffff", "#18181b"),
            border_width=1,
            border_color=("#e2e8f0", "#27272a")
        )
        self.sidebar_card.grid(row=0, column=1, sticky="nsew", padx=0, pady=0)
        self.sidebar_card.grid_propagate(False)
        self.sidebar_card.grid_rowconfigure(0, weight=1)
        self.sidebar_card.grid_columnconfigure(0, weight=1)

        self.tabview = ctk.CTkTabview(self.sidebar_card, corner_radius=10, width=360)
        self.tabview.grid(row=0, column=0, sticky="nsew", padx=8, pady=6)

        tab_cfg = self.tabview.add("Cấu hình")
        tab_ai = self.tabview.add("Nhận diện")
        tab_sim = self.tabview.add("Mô phỏng")
        self.tabview._segmented_button.configure(font=ctk.CTkFont(size=12, weight="bold"))

        self.setup_tab_camera(tab_cfg)
        self.setup_tab_ai(tab_ai)
        self.setup_tab_simulation(tab_sim)

    def setup_tab_camera(self, tab):
        lbl_source = ctk.CTkLabel(tab, text="Nguồn phát Video:", font=ctk.CTkFont(size=12, weight="bold"))
        lbl_source.pack(anchor="w", pady=(4, 4))

        src_val = "EZVIZ RTSP" if self.config.get("source_mode", "rtsp") in ("rtsp", "EZVIZ RTSP", "EZVIZ RTSP (1080p)") else "Webcam PC"
        self.seg_source = ctk.CTkSegmentedButton(
            tab,
            values=["EZVIZ RTSP", "Webcam PC"],
            command=lambda _v: self._update_stream_info_label()
        )
        self.seg_source.set(src_val)
        self.seg_source.pack(fill="x", pady=(0, 8))

        lbl_prof = ctk.CTkLabel(tab, text="Chế độ mạng camera (Hotspot / Nhà / Trường):", font=ctk.CTkFont(size=12, weight="bold"))
        lbl_prof.pack(anchor="w", pady=(2, 4))

        self.seg_ip_profile = ctk.CTkSegmentedButton(
            tab,
            values=list(IP_PROFILE_NAMES),
            command=self.on_ip_profile_change
        )
        self.seg_ip_profile.set(self._profile_to_ui_label(self.config.get("active_ip_profile", "Nhà")))
        self.seg_ip_profile.pack(fill="x", pady=(0, 4))

        self.lbl_ip_presets_summary = ctk.CTkLabel(
            tab,
            text=self._ip_presets_summary_text(),
            font=ctk.CTkFont(size=11),
            text_color=("#475569", "#94a3b8"),
            wraplength=420,
            justify="left",
        )
        self.lbl_ip_presets_summary.pack(anchor="w", pady=(0, 6))

        lbl_ip = ctk.CTkLabel(tab, text="Địa chỉ IP Camera (có thể sửa trực tiếp):", font=ctk.CTkFont(size=12))
        lbl_ip.pack(anchor="w", pady=(2, 2))

        ip_frame = ctk.CTkFrame(tab, fg_color="transparent")
        ip_frame.pack(fill="x", pady=(0, 8))

        self.entry_ip = ctk.CTkEntry(ip_frame, placeholder_text="Nhập IP hoặc bấm Quét", height=32)
        init_cam_ip = self.config.get("camera_ip", "")
        if init_cam_ip:
            self.entry_ip.insert(0, init_cam_ip)
        self.entry_ip.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.btn_scan_ip = ctk.CTkButton(
            ip_frame,
            text="Quét",
            width=74,
            height=32,
            fg_color=("#e2e8f0", "#27272a"),
            text_color=("#0f172a", "#f4f4f5"),
            hover_color=("#cbd5e1", "#3f3f46"),
            command=self.scan_camera_ip_async
        )
        self.btn_scan_ip.pack(side="right")

        lbl_port = ctk.CTkLabel(tab, text="Cổng RTSP (mặc định 554):", font=ctk.CTkFont(size=12))
        lbl_port.pack(anchor="w", pady=(2, 2))
        self.entry_port = ctk.CTkEntry(tab, placeholder_text="554", height=32)
        self.entry_port.insert(0, str(self.config.get("rtsp_port", 554)))
        self.entry_port.pack(fill="x", pady=(0, 8))

        lbl_code = ctk.CTkLabel(tab, text="Mã bảo mật (Verification Code):", font=ctk.CTkFont(size=12))
        lbl_code.pack(anchor="w", pady=(2, 2))

        code_frame = ctk.CTkFrame(tab, fg_color="transparent")
        code_frame.pack(fill="x", pady=(0, 10))

        self.entry_code = ctk.CTkEntry(code_frame, show="*", height=32)
        self.entry_code.insert(0, self.config.get("verify_code", ""))
        self.entry_code.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.btn_eye = ctk.CTkButton(
            code_frame,
            text="Hiện",
            width=48,
            height=32,
            fg_color=("#e2e8f0", "#27272a"),
            text_color=("#0f172a", "#f4f4f5"),
            command=self.toggle_password
        )
        self.btn_eye.pack(side="right")

        info_card = ctk.CTkFrame(tab, corner_radius=8, fg_color=("#f1f5f9", "#1e293b"))
        info_card.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            info_card,
            text="Kết nối trực tiếp ESP32 (Wi-Fi LAN):",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("#0f172a", "#e2e8f0"),
            justify="left"
        ).pack(anchor="w", padx=8, pady=(6, 2))

        esp_row = ctk.CTkFrame(info_card, fg_color="transparent")
        esp_row.pack(fill="x", padx=8, pady=(0, 4))

        self.entry_esp_ip = ctk.CTkEntry(esp_row, placeholder_text="IP ESP32 (vd 192.168.137.x = chưa biết, tự dò)", height=28)
        self.entry_esp_ip.insert(0, str(self.config.get("esp_lan_ip", "") or ""))
        self.entry_esp_ip.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.btn_scan_esp = ctk.CTkButton(
            esp_row,
            text="Quét",
            width=66,
            height=28,
            fg_color=("#0284c7", "#0369a1"),
            hover_color=("#0369a1", "#075985"),
            command=self._trigger_esp_edge_scan
        )
        self.btn_scan_esp.pack(side="right")

        self.lbl_esp_edge_status = ctk.CTkLabel(
            info_card,
            text="ESP32 LAN: Chưa kết nối (đang tìm :18892)...",
            font=ctk.CTkFont(size=11),
            text_color=("#d97706", "#fbbf24"),
            justify="left"
        )
        self.lbl_esp_edge_status.pack(anchor="w", padx=8, pady=(0, 2))

        ctk.CTkLabel(
            info_card,
            text="Chỉ gửi ảnh JPEG P2 khi có xe đỗ lệch · Trạng thái do ESP32 đẩy lên Web",
            font=ctk.CTkFont(size=10),
            text_color=("#64748b", "#94a3b8"),
            justify="left"
        ).pack(anchor="w", padx=8, pady=(0, 6))

        self.btn_connect = ctk.CTkButton(
            tab,
            text="KẾT NỐI CAMERA 1080P",
            height=40,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#059669",
            hover_color="#047857",
            command=self.toggle_connection
        )
        self.btn_connect.pack(fill="x", pady=(0, 8))

        btn_save = ctk.CTkButton(
            tab,
            text="Lưu cấu hình",
            height=32,
            fg_color=("#e2e8f0", "#27272a"),
            text_color=("#0f172a", "#f4f4f5"),
            hover_color=("#cbd5e1", "#3f3f46"),
            command=self.save_config
        )
        btn_save.pack(fill="x")

    def setup_tab_ai(self, tab):
        lbl_ai_sec = ctk.CTkLabel(
            tab,
            text="Định vị & Khóa Vị Trí 4 Ô Chữ P:",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=("#0284c7", "#38bdf8")
        )
        lbl_ai_sec.pack(anchor="w", pady=(6, 8))

        self.btn_recalibrate = ctk.CTkButton(
            tab,
            text="Nhận diện lại vị trí",
            height=40,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#7c3aed",
            hover_color="#6d28d9",
            command=self.recalibrate_slots
        )
        self.btn_recalibrate.pack(fill="x", pady=(0, 6))

        self.btn_lock_toggle = ctk.CTkButton(
            tab,
            text="VỊ TRÍ ĐÃ KHÓA (BẤM ĐỂ MỞ)" if self.is_slots_locked else "KHÓA VỊ TRÍ 4 Ô NGAY",
            height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color="#059669" if self.is_slots_locked else "#d97706",
            hover_color="#047857" if self.is_slots_locked else "#b45309",
            command=self.toggle_lock_slots
        )
        self.btn_lock_toggle.pack(fill="x", pady=(0, 6))

        self.switch_auto_lock = ctk.CTkSwitch(
            tab,
            text="Tự động khóa khi góc máy ổn định (6 frame)",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981"
        )
        if self.config.get("auto_lock", True):
            self.switch_auto_lock.select()
        self.switch_auto_lock.pack(anchor="w", pady=(0, 6))

        btn_reset_slots = ctk.CTkButton(
            tab,
            text="Khôi phục tọa độ chuẩn sa bàn",
            height=30,
            font=ctk.CTkFont(size=11),
            fg_color=("#e2e8f0", "#27272a"),
            text_color=("#0f172a", "#f4f4f5"),
            hover_color=("#cbd5e1", "#3f3f46"),
            command=self.reset_to_default_slots
        )
        btn_reset_slots.pack(fill="x", pady=(0, 8))

        self.switch_osd = ctk.CTkSwitch(
            tab,
            text="Hiển thị OSD viền đa giác ô sạc",
            font=ctk.CTkFont(size=12),
            progress_color="#10b981"
        )
        if self.config.get("enable_osd", True):
            self.switch_osd.select()
        self.switch_osd.pack(anchor="w", pady=(0, 6))

        self.switch_show_cable_wire = ctk.CTkSwitch(
            tab,
            text="Hiển thị dây sạc",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981"
        )
        if self.config.get("show_cable_wire", False):
            self.switch_show_cable_wire.select()
        if self.cable_detector is not None:   # Chi co du lieu duong day khi bat bo do day cu
            self.switch_show_cable_wire.pack(anchor="w", pady=(0, 6))

        self.switch_show_car_detect = ctk.CTkSwitch(
            tab,
            text="Hiển thị nhận diện xe",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981"
        )
        if self.config.get("show_car_detect", False):
            self.switch_show_car_detect.select()
        self.switch_show_car_detect.pack(anchor="w", pady=(0, 6))

        self.switch_show_charging_port = ctk.CTkSwitch(
            tab,
            text="Hiển thị cổng sạc",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981"
        )
        if self.config.get("show_charging_port", True):
            self.switch_show_charging_port.select()
        self.switch_show_charging_port.pack(anchor="w", pady=(0, 6))

        self.switch_show_charging_gun = ctk.CTkSwitch(
            tab,
            text="Hiển thị súng sạc (EVGun)",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981"
        )
        if self.config.get("show_charging_gun", True):
            self.switch_show_charging_gun.select()
        self.switch_show_charging_gun.pack(anchor="w", pady=(0, 6))

        self.switch_show_ev_chargers = ctk.CTkSwitch(
            tab,
            text="Nhận diện trụ sạc EV",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981",
            command=self._toggle_ev_chargers,
        )
        if self.config.get("show_ev_chargers", True):
            self.switch_show_ev_chargers.select()
        self.switch_show_ev_chargers.pack(anchor="w", pady=(0, 6))

        self.switch_show_ev_charger_osd = ctk.CTkSwitch(
            tab,
            text="Hiển thị khung trụ sạc EV",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981",
            command=lambda: self._toggle_overlay("show_ev_charger_osd"),
        )
        if overlay_visible(self.config, "show_ev_charger_osd"):
            self.switch_show_ev_charger_osd.select()
        self.switch_show_ev_charger_osd.pack(anchor="w", pady=(0, 8))

        lbl_bar_sec = ctk.CTkLabel(
            tab,
            text="Barie Tự Động 2 Chiều (Trước / Sau):",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=("#0284c7", "#38bdf8"),
        )
        lbl_bar_sec.pack(anchor="w", pady=(6, 4))

        self.switch_auto_barrier = ctk.CTkSwitch(
            tab,
            text="Nhận diện Trước/Sau & Barie tự động",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981",
            command=self._toggle_auto_barrier,
        )
        if self.barrier_config.get("enabled", True):
            self.switch_auto_barrier.select()
        self.switch_auto_barrier.pack(anchor="w", pady=(0, 6))

        self.switch_show_barrier_osd = ctk.CTkSwitch(
            tab,
            text="Hiển thị vùng Barie Trước/Sau",
            font=ctk.CTkFont(size=11),
            progress_color="#10b981",
            command=lambda: self._toggle_overlay("show_barrier_osd"),
        )
        if overlay_visible(self.config, "show_barrier_osd"):
            self.switch_show_barrier_osd.select()
        self.switch_show_barrier_osd.pack(anchor="w", pady=(0, 6))

        bar_btn_row = ctk.CTkFrame(tab, fg_color="transparent")
        bar_btn_row.pack(fill="x", pady=(0, 4))
        bar_btn_row.grid_columnconfigure(0, weight=1)
        bar_btn_row.grid_columnconfigure(1, weight=1)

        self.btn_draw_barrier = ctk.CTkButton(
            bar_btn_row,
            text="Vẽ vạch Barie (2 điểm)",
            height=28,
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color="#0284c7",
            hover_color="#0369a1",
            command=self._toggle_barrier_draw_mode,
        )
        self.btn_draw_barrier.grid(row=0, column=0, sticky="ew", padx=(0, 3))

        self.btn_flip_barrier = ctk.CTkButton(
            bar_btn_row,
            text="⇄ Đảo Trước / Sau",
            height=28,
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color=("#e2e8f0", "#27272a"),
            text_color=("#0f172a", "#f4f4f5"),
            hover_color=("#cbd5e1", "#3f3f46"),
            command=self._flip_barrier_side,
        )
        self.btn_flip_barrier.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        self.btn_snap_barrier_zones = ctk.CTkButton(
            tab,
            text="Quét 2 ô Trước / Sau (giữ nguyên Barie)",
            height=28,
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color="#0f766e",
            hover_color="#115e59",
            command=self._auto_snap_barrier_zones,
        )
        self.btn_snap_barrier_zones.pack(fill="x", pady=(0, 4))

        self.btn_lock_barrier = ctk.CTkButton(
            tab,
            text="KHÓA VỊ TRÍ BARIE CỐ ĐỊNH",
            height=29,
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color="#d97706",
            hover_color="#b45309",
            command=self._toggle_lock_barrier,
        )
        self.btn_lock_barrier.pack(fill="x", pady=(0, 4))

        self.lbl_barrier_status = ctk.CTkLabel(
            tab,
            text="Barie: ĐÓNG • Sẵn sàng (2 chiều + Chặn khi đầy 4/4)",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=("#475569", "#94a3b8"),
            anchor="w",
            justify="left",
            wraplength=270,
        )
        self.lbl_barrier_status.pack(fill="x", pady=(2, 6))
        self._sync_barrier_lock_ui()

    def _is_barrier_locked(self) -> bool:
        if self.barrier_controller is not None:
            return bool(self.barrier_controller.is_locked())
        return bool(self.barrier_config.get("locked", False))

    def _sync_barrier_lock_ui(self):
        locked = self._is_barrier_locked()
        if hasattr(self, "btn_lock_barrier"):
            if locked:
                self.btn_lock_barrier.configure(
                    text="BARIE ĐÃ KHÓA CỐ ĐỊNH (BẤM ĐỂ MỞ)",
                    fg_color="#059669",
                    hover_color="#047857",
                )
            else:
                self.btn_lock_barrier.configure(
                    text="KHÓA VỊ TRÍ BARIE CỐ ĐỊNH",
                    fg_color="#d97706",
                    hover_color="#b45309",
                )
        if hasattr(self, "btn_draw_barrier"):
            self.btn_draw_barrier.configure(state="normal")
        if hasattr(self, "btn_flip_barrier"):
            self.btn_flip_barrier.configure(state="disabled" if locked else "normal")

    def _auto_snap_barrier_zones(self):
        """Tự động nhận diện 2 ô vẽ TRƯỚC / SAU ở hai bên vạch Barie hiện tại (giữ nguyên P1->P2 & không chạm 4 ô đỗ)."""
        if self.barrier_controller is None:
            return
        with self._raw_frame_lock:
            frame_raw = self.current_raw_frame.copy() if self.current_raw_frame is not None else None
        if frame_raw is None:
            if hasattr(self, "lbl_barrier_status"):
                self.lbl_barrier_status.configure(
                    text="Chưa có khung hình từ Camera để quét 2 ô Trước / Sau!",
                    text_color="#f59e0b",
                )
            return
        slot_pts_dict = {
            k: v.get("points", []) for k, v in (getattr(self, "slots", None) or {}).items() if len(v.get("points", [])) == 4
        }
        ev_pts_dict = {
            k: v.get("points", []) for k, v in (getattr(self, "ev_chargers", None) or {}).items() if len(v.get("points", [])) >= 4
        }
        with self._barrier_lock:
            anchor = self.barrier_controller.config.get("slot_anchor_ref")
            ref_slots = anchor.get("slots") if isinstance(anchor, dict) else None
            shift_px = self._compute_slots_mean_shift(ref_slots, slot_pts_dict) if (isinstance(ref_slots, dict) and len(slot_pts_dict) == 4) else 0.0
            if shift_px >= 6.0 and len(slot_pts_dict) == 4:
                snap_res = self.barrier_controller.reproject_and_resnap_to_slots(
                    frame_raw, slot_pts_dict, ev_pts_dict, auto_lock=True
                )
            else:
                snap_res = self.barrier_controller.auto_detect_barrier_zones(
                    frame_raw, slot_pts_dict, ev_pts_dict, auto_lock=True
                )
            self.barrier_config = dict(self.barrier_controller.config)
            self.latest_barrier_state = self.barrier_controller._build_idle_result()
        self.save_barrier_config()
        self._sync_barrier_lock_ui()
        if hasattr(self, "lbl_barrier_status"):
            fb = "OK" if snap_res.get("found_before") else "mặc định"
            fa = "OK" if snap_res.get("found_after") else "mặc định"
            self.lbl_barrier_status.configure(
                text=f"Đã nhận diện & KHÓA 2 ô Trước ({fb}) / Sau ({fa}) — giữ nguyên vạch Barie!",
                text_color="#10b981",
            )

    def _toggle_lock_barrier(self):
        """Khóa / mở khóa vị trí Barie ĐỘC LẬP 100% — không ảnh hưởng khóa 4 ô đỗ hay 2 trụ EV."""
        if self.barrier_controller is None:
            return
        if self._is_barrier_locked():
            with self._barrier_lock:
                self.barrier_config = self.barrier_controller.unlock_barrier()
            self.save_barrier_config()
            self._sync_barrier_lock_ui()
            if hasattr(self, "lbl_barrier_status"):
                self.lbl_barrier_status.configure(
                    text="Đã mở khóa Barie — có thể vẽ lại vạch hoặc đảo Trước/Sau (4 ô đỗ & EV giữ nguyên).",
                    text_color="#f59e0b",
                )
        else:
            if self._barrier_draw_mode:
                self._toggle_barrier_draw_mode()
            slot_pts_dict = {
                k: v.get("points", []) for k, v in (getattr(self, "slots", None) or {}).items() if len(v.get("points", [])) == 4
            }
            ev_pts_dict = {
                k: v.get("points", []) for k, v in (getattr(self, "ev_chargers", None) or {}).items() if len(v.get("points", [])) >= 4
            }
            with self._barrier_lock:
                self.barrier_config = self.barrier_controller.lock_barrier(
                    1920, 1080, slots_pts=slot_pts_dict, ev_pts=ev_pts_dict
                )
            self.save_barrier_config()
            self._sync_barrier_lock_ui()
            if hasattr(self, "lbl_barrier_status"):
                self.lbl_barrier_status.configure(
                    text="Đã KHÓA cố định vị trí Barie độc lập (không bị dịch chuyển khi chỉnh 4 ô đỗ hoặc EV).",
                    text_color="#10b981",
                )

    def _toggle_overlay(self, key: str):
        """Bat/tat 1 lop ve (chi hien thi) va luu config."""
        sw = getattr(self, f"switch_{key}", None)
        if sw is not None:
            self.config[key] = bool(sw.get())
        try:
            self._write_split_configs()
        except Exception:
            pass

    def _is_ev_detection_enabled(self) -> bool:
        if hasattr(self, "switch_show_ev_chargers"):
            try:
                return bool(self.switch_show_ev_chargers.get())
            except Exception:
                pass
        return bool(self.config.get("show_ev_chargers", True))

    def _toggle_ev_chargers(self):
        enabled = self._is_ev_detection_enabled()
        self.config["show_ev_chargers"] = enabled
        try:
            self._write_split_configs()
        except Exception:
            pass
        if enabled:
            def _rescan_ev():
                try:
                    with self._raw_frame_lock:
                        frame_copy = self.current_raw_frame.copy() if self.current_raw_frame is not None else None
                    if frame_copy is None:
                        return
                    slot_pts = {
                        k: v.get("points", []) for k, v in (getattr(self, "slots", None) or {}).items()
                        if len(v.get("points", [])) == 4
                    }
                    det_ev = auto_detect_ev_chargers(frame_copy, slot_pts if len(slot_pts) == 4 else None, allow_fallback=False)
                    if det_ev:
                        self.after(0, lambda dev=det_ev: (self._apply_detected_ev_chargers(dev, force=True), self.save_ev_chargers()))
                except Exception:
                    pass
            threading.Thread(target=_rescan_ev, daemon=True).start()

    def _toggle_auto_barrier(self):
        enabled = bool(self.switch_auto_barrier.get()) if hasattr(self, "switch_auto_barrier") else True
        if self.barrier_controller is not None:
            with self._barrier_lock:
                self.barrier_controller.update_config({"enabled": enabled})
                self.latest_barrier_state = self.barrier_controller._build_idle_result()
        self.barrier_config["enabled"] = enabled
        self.save_barrier_config()
        self._update_barrier_status_label(self.latest_barrier_state)

    def _toggle_barrier_draw_mode(self):
        if self._barrier_draw_mode:
            self._barrier_draw_mode = False
            self._barrier_draw_pts = []
            self._barrier_hover_pt = None
            if hasattr(self, "btn_draw_barrier"):
                self.btn_draw_barrier.configure(text="Vẽ vạch Barie (2 điểm)", fg_color="#0284c7")
            if hasattr(self, "video_canvas"):
                self.video_canvas.configure(cursor="")
            return
        self._barrier_draw_mode = True
        self._barrier_draw_pts = []
        self._barrier_hover_pt = None
        if hasattr(self, "btn_draw_barrier"):
            self.btn_draw_barrier.configure(text="Hủy vẽ (Click 2 điểm)", fg_color="#dc2626")
        if hasattr(self, "video_canvas"):
            self.video_canvas.configure(cursor="crosshair")
        if hasattr(self, "lbl_barrier_status"):
            self.lbl_barrier_status.configure(
                text="Click P1 rồi P2 để cập nhật riêng vạch Barie (2 ô Trước/Sau đã định vị được giữ nguyên 100%).",
                text_color="#38bdf8",
            )

    def _flip_barrier_side(self):
        if self._is_barrier_locked():
            if hasattr(self, "lbl_barrier_status"):
                self.lbl_barrier_status.configure(
                    text="Barie đang KHÓA cố định — hãy bấm nút Mở khóa Barie trước khi đảo chiều!",
                    text_color="#f59e0b",
                )
            return
        if self.barrier_controller is not None:
            with self._barrier_lock:
                self.barrier_config = self.barrier_controller.flip_barrier_direction()
                self.latest_barrier_state = self.barrier_controller._build_idle_result()
            self.save_barrier_config()
            if hasattr(self, "lbl_barrier_status"):
                self.lbl_barrier_status.configure(
                    text="⇄ Đã đảo hướng TRƯỚC BARIE (Vào) ↔ SAU BARIE (Ra) và lưu cấu hình.",
                    text_color="#38bdf8",
                )

    def _canvas_to_frame_1080p(self, cx: int, cy: int):
        geom = getattr(self, "_canvas_render_geom", None)
        if not geom:
            return None
        x_center, y_center, new_w, new_h, img_w, img_h = geom
        if new_w <= 1 or new_h <= 1:
            return None
        x0 = x_center - new_w / 2.0
        y0 = y_center - new_h / 2.0
        if cx < x0 or cx > (x0 + new_w) or cy < y0 or cy > (y0 + new_h):
            return None
        fx = int(round((cx - x0) * (1920.0 / float(new_w))))
        fy = int(round((cy - y0) * (1080.0 / float(new_h))))
        return [max(0, min(1919, fx)), max(0, min(1079, fy))]

    def _on_canvas_click(self, event):
        if not self._barrier_draw_mode:
            return
        pt = self._canvas_to_frame_1080p(event.x, event.y)
        if pt is None:
            return
        if len(self._barrier_draw_pts) == 0:
            self._barrier_draw_pts = [pt]
            self._barrier_hover_pt = pt
            if hasattr(self, "lbl_barrier_status"):
                self.lbl_barrier_status.configure(
                    text=f"Đã chọn P1={pt}. Click điểm thứ 2 (P2) để hoàn tất vạch Barie...",
                    text_color="#f59e0b",
                )
        else:
            p1 = self._barrier_draw_pts[0]
            p2 = pt
            dist = float(np.hypot(p2[0] - p1[0], p2[1] - p1[1]))
            if dist < 25.0:
                if hasattr(self, "lbl_barrier_status"):
                    self.lbl_barrier_status.configure(
                        text="Vạch Barie quá ngắn (< 25px), hãy click điểm P2 xa hơn!",
                        text_color="#ef4444",
                    )
                return
            if self.barrier_controller is not None:
                slot_pts_dict = {
                    k: v.get("points", []) for k, v in (getattr(self, "slots", None) or {}).items() if len(v.get("points", [])) == 4
                }
                ev_pts_dict = {
                    k: v.get("points", []) for k, v in (getattr(self, "ev_chargers", None) or {}).items() if len(v.get("points", [])) >= 4
                }
                with self._barrier_lock:
                    self.barrier_config = self.barrier_controller.set_barrier_line(
                        p1,
                        p2,
                        enabled=True,
                        force=True,
                        slots_pts=slot_pts_dict,
                        ev_pts=ev_pts_dict,
                    )
                    self.latest_barrier_state = self.barrier_controller._build_idle_result()
                self.save_barrier_config()
                self._sync_barrier_lock_ui()
            if hasattr(self, "switch_auto_barrier"):
                self.switch_auto_barrier.select()
            self._barrier_draw_mode = False
            self._barrier_draw_pts = []
            self._barrier_hover_pt = None
            if hasattr(self, "btn_draw_barrier"):
                self.btn_draw_barrier.configure(text="Vẽ vạch Barie (2 điểm)", fg_color="#0284c7")
            if hasattr(self, "video_canvas"):
                self.video_canvas.configure(cursor="")
            if hasattr(self, "lbl_barrier_status"):
                self.lbl_barrier_status.configure(
                    text=f"Đã cập nhật riêng vạch Barie P1={p1} → P2={p2} (giữ nguyên 2 ô Trước/Sau).",
                    text_color="#10b981",
                )

    def _on_canvas_motion(self, event):
        if not self._barrier_draw_mode or len(self._barrier_draw_pts) != 1:
            return
        pt = self._canvas_to_frame_1080p(event.x, event.y)
        if pt is not None:
            self._barrier_hover_pt = pt

    def _on_canvas_right_click(self, _event):
        if self._barrier_draw_mode:
            self._toggle_barrier_draw_mode()
            if hasattr(self, "lbl_barrier_status"):
                self.lbl_barrier_status.configure(
                    text="Đã hủy chế độ vẽ vạch Barie.",
                    text_color=("#475569", "#94a3b8"),
                )

    def _update_barrier_status_label(self, b_state):
        if not hasattr(self, "lbl_barrier_status") or self._barrier_draw_mode:
            return
        if not isinstance(b_state, dict) or not b_state.get("enabled", False):
            self.lbl_barrier_status.configure(
                text="Barie tự động: ĐANG TẮT",
                text_color=("#64748b", "#94a3b8"),
            )
            return
        code = str(b_state.get("statusCode", "IDLE_CLOSED"))
        txt = str(b_state.get("statusText", "BARIE DONG"))
        if code == "LOT_FULL_DENIED":
            col = "#ef4444"
            prefix = "Barie:"
        elif code in ("OPEN_ENTRY", "OPEN_EXIT", "HOLD_UNDER_BARRIER", "EMERGENCY_OPEN"):
            col = "#10b981"
            prefix = "Barie:"
        elif code in ("CLOSING_SOON", "SLOT_MANEUVER_HOLD", "WAIT_FRONT_CAR_CLEAR"):
            col = "#f59e0b"
            prefix = "Barie:"
        else:
            col = "#94a3b8"
            prefix = "Barie:"
        self.lbl_barrier_status.configure(text=f"{prefix} {txt}", text_color=col)

    def setup_tab_simulation(self, tab):
        lbl_pccc_sec = ctk.CTkLabel(
            tab,
            text="Mô phỏng An toàn & PCCC:",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=("#d97706", "#f59e0b")
        )
        lbl_pccc_sec.pack(anchor="w", pady=(6, 8))

        demo_target_hdr = ctk.CTkFrame(tab, fg_color="transparent")
        demo_target_hdr.pack(fill="x", pady=(0, 4))

        ctk.CTkLabel(
            demo_target_hdr,
            text="Chọn ô mô phỏng:",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("#475569", "#cbd5e1")
        ).pack(side="left")

        btn_demo_reset = ctk.CTkButton(
            demo_target_hdr,
            text="Thoát mô phỏng",
            width=118,
            height=24,
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color=("#e2e8f0", "#27272a"),
            text_color=("#0f172a", "#f4f4f5"),
            hover_color=("#cbd5e1", "#3f3f46"),
            command=self.clear_demo_overrides
        )
        btn_demo_reset.pack(side="right")

        self.seg_demo_slot = ctk.CTkSegmentedButton(
            tab,
            values=["Tất cả", "Ô 1", "Ô 2", "Ô 3", "Ô 4"],
            font=ctk.CTkFont(size=11, weight="bold")
        )
        self.seg_demo_slot.set("Ô 1")
        self.seg_demo_slot.pack(fill="x", pady=(0, 8))

        lbl_mode_align = ctk.CTkLabel(tab, text="1. Kiểm tra vị trí đỗ xe:", font=ctk.CTkFont(size=12, weight="bold"))
        lbl_mode_align.pack(anchor="w", pady=(4, 4))

        frame_align = ctk.CTkFrame(tab, fg_color="transparent")
        frame_align.pack(fill="x", pady=(0, 8))
        frame_align.grid_columnconfigure((0, 1, 2, 3), weight=1)

        btn_empty = ctk.CTkButton(
            frame_align,
            text="Trống",
            height=30,
            font=ctk.CTkFont(size=11),
            fg_color="#374151",
            hover_color="#4b5563",
            command=lambda: self.set_demo_state("EMPTY")
        )
        btn_empty.grid(row=0, column=0, padx=1, sticky="ew")

        btn_aligned = ctk.CTkButton(
            frame_align,
            text="Đỗ đúng",
            height=30,
            font=ctk.CTkFont(size=11),
            fg_color="#059669",
            hover_color="#047857",
            command=lambda: self.set_demo_state("ALIGNED")
        )
        btn_aligned.grid(row=0, column=1, padx=1, sticky="ew")

        btn_tilted = ctk.CTkButton(
            frame_align,
            text="Đỗ chéo",
            height=30,
            font=ctk.CTkFont(size=11),
            fg_color="#d97706",
            hover_color="#b45309",
            command=lambda: self.set_demo_state("TILTED")
        )
        btn_tilted.grid(row=0, column=2, padx=1, sticky="ew")

        btn_misaligned = ctk.CTkButton(
            frame_align,
            text="Đỗ lệch",
            height=30,
            font=ctk.CTkFont(size=11),
            fg_color="#dc2626",
            hover_color="#b91c1c",
            command=lambda: self.set_demo_state("MISALIGNED")
        )
        btn_misaligned.grid(row=0, column=3, padx=1, sticky="ew")

        lbl_mode_thermal = ctk.CTkLabel(tab, text="2. Giám sát an toàn PCCC khi sạc:", font=ctk.CTkFont(size=12, weight="bold"))
        lbl_mode_thermal.pack(anchor="w", pady=(4, 4))

        preset_frame = ctk.CTkFrame(tab, fg_color="transparent")
        preset_frame.pack(fill="x", pady=(0, 10))
        preset_frame.grid_columnconfigure((0, 1, 2), weight=1)

        btn_n = ctk.CTkButton(
            preset_frame,
            text="Bình thường",
            height=28,
            font=ctk.CTkFont(size=11),
            fg_color="#059669",
            hover_color="#047857",
            command=lambda: self.set_demo_state("NORMAL")
        )
        btn_n.grid(row=0, column=0, padx=(0, 2), sticky="ew")

        btn_w = ctk.CTkButton(
            preset_frame,
            text="Cảnh báo T°",
            height=28,
            font=ctk.CTkFont(size=11),
            fg_color="#d97706",
            hover_color="#b45309",
            command=lambda: self.set_demo_state("WARN")
        )
        btn_w.grid(row=0, column=1, padx=2, sticky="ew")

        btn_d = ctk.CTkButton(
            preset_frame,
            text="Nguy cơ cháy",
            height=28,
            font=ctk.CTkFont(size=11),
            fg_color="#dc2626",
            hover_color="#b91c1c",
            command=lambda: self.set_demo_state("DANGER")
        )
        btn_d.grid(row=0, column=2, padx=(2, 0), sticky="ew")

        self.var_pccc = False
        self.btn_pccc = ctk.CTkButton(
            tab,
            text="BÁO ĐỘNG PCCC (CHÁY KHẨN CẤP)",
            height=40,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color="#991b1b",
            hover_color="#b91c1c",
            command=self.toggle_pccc
        )
        self.btn_pccc.pack(fill="x", pady=(4, 0))

    @staticmethod
    def _create_theme_icons():
        """Tạo cặp icon Mặt Trăng (Dark) và Mặt Trời (Light) sắc nét khử răng cưa 4x bằng Pillow."""
        sz = 72
        moon = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        dm = ImageDraw.Draw(moon)
        dm.ellipse((12, 12, 60, 60), fill=(250, 204, 21, 255))
        dm.ellipse((24, 8, 66, 50), fill=(0, 0, 0, 0))
        moon = moon.resize((18, 18), Image.Resampling.LANCZOS)

        sun = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        ds = ImageDraw.Draw(sun)
        cx, cy = sz // 2, sz // 2
        ds.ellipse((cx - 13, cy - 13, cx + 13, cy + 13), fill=(245, 158, 11, 255))
        for deg in range(0, 360, 45):
            rad = np.deg2rad(deg)
            x1 = cx + int(round(20 * np.cos(rad)))
            y1 = cy + int(round(20 * np.sin(rad)))
            x2 = cx + int(round(29 * np.cos(rad)))
            y2 = cy + int(round(29 * np.sin(rad)))
            ds.line((x1, y1, x2, y2), fill=(245, 158, 11, 255), width=5)
        sun = sun.resize((18, 18), Image.Resampling.LANCZOS)

        return (
            ctk.CTkImage(light_image=moon, dark_image=moon, size=(18, 18)),
            ctk.CTkImage(light_image=sun, dark_image=sun, size=(18, 18)),
        )

    def toggle_theme(self):
        """Bấm 1 chạm để chuyển đổi qua lại giữa giao diện Tối (Dark) và Sáng (Light)."""
        self._theme_mode = "Light" if self._theme_mode == "Dark" else "Dark"
        ctk.set_appearance_mode(self._theme_mode)
        if hasattr(self, "btn_theme_toggle"):
            self.btn_theme_toggle.configure(
                image=self._icon_sun if self._theme_mode == "Light" else self._icon_moon
            )

    def change_theme(self, mode):
        self._theme_mode = mode if mode in ("Dark", "Light") else "Dark"
        ctk.set_appearance_mode(mode)
        if hasattr(self, "btn_theme_toggle"):
            self.btn_theme_toggle.configure(
                image=self._icon_sun if self._theme_mode == "Light" else self._icon_moon
            )

    def toggle_password(self):
        if self.entry_code.cget("show") == "*":
            self.entry_code.configure(show="")
            self.btn_eye.configure(text="Ẩn")
        else:
            self.entry_code.configure(show="*")
            self.btn_eye.configure(text="Hiện")

    # ĐIỀU KHIỂN LUỒNG VIDEO & KẾT NỐI
    def _set_connection_controls_locked(self, locked: bool):
        """Khóa toàn bộ nút chọn Hotspot/Nhà/Trường và ô IP khi đang kết nối camera để chống bấm nhầm làm rớt luồng."""
        st = "disabled" if locked else "normal"
        for attr in (
            "seg_source",
            "seg_ip_profile",
            "entry_ip",
            "btn_scan_ip",
            "entry_port",
            "entry_code",
        ):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.configure(state=st)
                except Exception:
                    pass

    def toggle_connection(self):
        if self.is_connected:
            self.disconnect_camera()
        else:
            self.connect_camera()

    def _camera_scan_hints(self):
        """IP goi y de quet them dai /21 khi tim camera: IP ESP32 cau hinh tay + IP ESP32 dang thay qua LAN/Hub."""
        hints = [esp_host_for_link(self.config.get("esp_lan_ip", ""))]
        esp = getattr(self, "latest_esp_edge_data", None)
        if isinstance(esp, dict):
            hints.append(str(esp.get("localIp") or ""))
        return [h for h in hints if h]

    def connect_camera(self):
        if getattr(self, "_is_connecting", False):
            return
        is_rtsp = self.seg_source.get() != "Webcam PC"
        ip_cur = self.entry_ip.get().strip() if is_rtsp else ""
        port_str = (self.entry_port.get().strip() or "554") if is_rtsp else "554"
        code_str = self.entry_code.get().strip() if is_rtsp else ""

        self._is_connecting = True
        self._set_connection_controls_locked(True)
        if ip_cur:
            self._sync_active_profile_ip()
            self._persist_config_silent()
        src_initial = self.build_rtsp_url() if (not is_rtsp or ip_cur) else ""
        self.btn_connect.configure(text="ĐANG KẾT NỐI 1080P...", fg_color="#d97706", state="disabled")
        self.lbl_header_status.configure(text="● Đang mở luồng 1080p...", text_color="#fbbf24")

        def _tcp_rtsp_ok(host: str, port_val: int, timeout_s: float = 1.2) -> bool:
            if not host:
                return False
            try:
                with socket.create_connection((host, port_val), timeout=timeout_s):
                    return True
            except OSError:
                return False

        def _open_stream(target_src):
            st = VideoStreamThread(target_src)
            st.start()
            start_t = time.time()
            while time.time() - start_t < 5.0:
                ret, frame = st.read()
                if ret and frame is not None:
                    return st, True
                time.sleep(0.1)
            st.stop()
            return None, False

        def _connect_worker():
            try:
                target_src = src_initial
                used_ip = ip_cur
                try:
                    port_int = int(port_str)
                except ValueError:
                    port_int = 554

                encoded_code = urllib.parse.quote(code_str, safe="")
                if is_rtsp and (not used_ip or not _tcp_rtsp_ok(used_ip, port_int, timeout_s=1.2)):
                    self._safe_after(0, lambda: self.lbl_header_status.configure(
                        text="● IP DHCP thay đổi — đang tự quét MAC camera...",
                        text_color="#38bdf8",
                    ))
                    found_ip, _model = self._discover_camera_for_profile(timeout=2.2, rtsp_port=port_int)
                    if found_ip:
                        used_ip = found_ip
                        target_src = f"rtsp://admin:{encoded_code}@{found_ip}:{port_int}/h264/ch1/main"
                        self._safe_after(0, lambda f_ip=found_ip: self._apply_discovered_camera_ip(f_ip))

                if is_rtsp and not used_ip:
                    self._safe_after(0, lambda: self._on_connect_fail(
                        f"Không quét thấy camera EZVIZ trong mạng [{self._current_profile()}]. Hãy kiểm tra camera đã vào đúng mạng này."
                    ))
                    return

                st, connected = _open_stream(target_src)
                if not connected and is_rtsp:
                    found_ip, _model = self._discover_camera_for_profile(timeout=2.0, rtsp_port=port_int)
                    if found_ip and found_ip != used_ip:
                        used_ip = found_ip
                        target_src = f"rtsp://admin:{encoded_code}@{found_ip}:{port_int}/h264/ch1/main"
                        self._safe_after(0, lambda f_ip=found_ip: self._apply_discovered_camera_ip(f_ip))
                        st, connected = _open_stream(target_src)

                if connected and st is not None:
                    self.stream_thread = st
                    self.is_connected = True
                    self._safe_after(0, self._on_connect_success)
                else:
                    self.stream_thread = None
                    self._safe_after(0, lambda: self._on_connect_fail(
                        f"Không nhận được luồng 1080p từ {used_ip}:{port_int}. Vui lòng kiểm tra IP và mã xác thực."
                    ))
            except Exception as e:
                self._safe_after(0, lambda err=str(e): self._on_connect_fail(err))

        threading.Thread(target=_connect_worker, daemon=True).start()

    def _on_connect_success(self):
        self._is_connecting = False
        self._set_connection_controls_locked(True)
        if getattr(self, "web_bridge", None) is not None:
            self.web_bridge.start()
            self.web_bridge.trigger_esp_discovery()
        self.btn_connect.configure(text="NGẮT KẾT NỐI", fg_color="#dc2626", hover_color="#b91c1c", state="normal")
        self.lbl_header_status.configure(text="● TRỰC TIẾP 1080P", text_color="#10b981")

    def _on_connect_fail(self, err_msg):
        self._is_connecting = False
        self.is_connected = False
        if getattr(self, "web_bridge", None) is not None:
            with self.web_bridge._lock:
                self.web_bridge._latest_payload = None
                self.web_bridge._last_edge_sig = None
            self.web_bridge.stop()
        self._set_connection_controls_locked(False)
        self.btn_connect.configure(text="KẾT NỐI CAMERA 1080P", fg_color="#059669", hover_color="#047857", state="normal")
        self.lbl_header_status.configure(text="● Kết nối thất bại", text_color="#ef4444")
        messagebox.showerror("Thông báo kết nối", err_msg)

    def disconnect_camera(self):
        self._is_connecting = False
        if self.stream_thread:
            self.stream_thread.stop()
            self.stream_thread = None
        self.is_connected = False
        if getattr(self, "web_bridge", None) is not None:
            with self.web_bridge._lock:
                self.web_bridge._latest_payload = None
                self.web_bridge._last_edge_sig = None
            self.web_bridge.stop()
        self._set_connection_controls_locked(False)
        self._last_rendered_frame_id = -1
        self._last_fps_str = ""
        self._last_res_str = ""
        self.cached_img_tk = None
        with self._raw_frame_lock:
            self.current_raw_frame = None
            self.current_osd_frame = None
        if getattr(self, "barrier_controller", None) is not None:
            with self._barrier_lock:
                self.barrier_controller.reset_tracking()
                self.latest_barrier_state = None
        self.btn_connect.configure(text="KẾT NỐI CAMERA 1080P", fg_color="#059669", hover_color="#047857", state="normal")
        self.lbl_header_status.configure(text="● Chưa kết nối", text_color="#ef4444")
        self.lbl_fps_pill.configure(text="FPS: 0.0")
        self.video_canvas.delete("all")
        self.canvas_img_id = None

    def toggle_pccc(self):
        self.var_pccc = not self.var_pccc
        if self.var_pccc:
            self.btn_pccc.configure(text="TẮT BÁO ĐỘNG PCCC", fg_color="#b91c1c", hover_color="#dc2626")
        else:
            self.btn_pccc.configure(text="BÁO ĐỘNG PCCC (CHÁY KHẨN CẤP)", fg_color="#991b1b", hover_color="#b91c1c")
        try:
            self.update_telemetry_cards()
        except Exception:
            pass

    def _get_selected_demo_slots(self):
        """Trả về danh sách các ô mục tiêu đang chọn để mô phỏng (1 ô cụ thể hoặc cả 4 ô)."""
        sel = self.seg_demo_slot.get() if hasattr(self, "seg_demo_slot") else "Tất cả"
        mapping = {
            "Ô 1": ["Slot 1"],
            "Ô 2": ["Slot 2"],
            "Ô 3": ["Slot 3"],
            "Ô 4": ["Slot 4"],
        }
        return [s for s in mapping.get(sel, list(self.slots.keys())) if s in self.slots]

    def clear_demo_overrides(self):
        """Tắt toàn bộ trạng thái mô phỏng thủ công và trả quyền cập nhật về AI camera thực."""
        self.var_pccc = False
        if hasattr(self, "btn_pccc"):
            self.btn_pccc.configure(text="BÁO ĐỘNG PCCC (CHÁY KHẨN CẤP)", fg_color="#991b1b")
        self.demo_overrides.clear()
        for k in self.slots:
            self.slots[k]["occupied"] = False
            self.slots[k]["alignment"] = "NONE"
            self.slots[k]["status"] = "STANDBY"
            self.slots[k]["temp"] = 0.0
            self.slots[k]["cable_state"] = "NONE"
            self.slots[k]["cable_connected"] = False
            self.slots[k]["cable_charger"] = None
            self.slots[k]["encroached_by"] = None
            self.slots[k]["settling"] = False
        if hasattr(self, "state_stabilizer") and self.state_stabilizer is not None:
            with self._stabilizer_lock:
                self.state_stabilizer.reset()
        self.update_telemetry_cards()

    def set_demo_state(self, mode):
        self.var_pccc = False
        self.btn_pccc.configure(text="BÁO ĐỘNG PCCC (CHÁY KHẨN CẤP)", fg_color="#991b1b")

        target_slots = self._get_selected_demo_slots()
        for k in target_slots:
            self.demo_overrides.add(k)
            self.slots[k]["settling"] = False
            self.slots[k]["cable_state"] = "NONE"
            self.slots[k]["cable_connected"] = False
            self.slots[k]["cable_charger"] = None
            self.slots[k]["encroached_by"] = None

            if mode == "EMPTY":
                self.slots[k]["occupied"] = False
                self.slots[k]["alignment"] = "NONE"
                self.slots[k]["status"] = "STANDBY"
                self.slots[k]["temp"] = 0.0
            elif mode == "ALIGNED":
                self.slots[k]["occupied"] = True
                self.slots[k]["alignment"] = "ALIGNED"
                self.slots[k]["status"] = "STANDBY"
                self.slots[k]["temp"] = 30.2
            elif mode == "TILTED":
                self.slots[k]["occupied"] = True
                self.slots[k]["alignment"] = "TILTED"
                self.slots[k]["status"] = "STANDBY"
                self.slots[k]["temp"] = 30.5
            elif mode == "MISALIGNED":
                self.slots[k]["occupied"] = True
                self.slots[k]["alignment"] = "MISALIGNED"
                self.slots[k]["status"] = "STANDBY"
                self.slots[k]["temp"] = 30.5
            elif mode == "NORMAL":
                self.slots[k]["occupied"] = True
                self.slots[k]["alignment"] = "ALIGNED"
                self.slots[k]["temp"] = 32.0
                self.slots[k]["status"] = "CHARGING"
                self.slots[k]["cable_state"] = "CONNECTED"
                self.slots[k]["cable_connected"] = True
                self.slots[k]["cable_charger"] = "Trụ sạc EV 1" if k in ("Slot 1", "Slot 2") else "Trụ sạc EV 2"
            elif mode == "WARN":
                self.slots[k]["occupied"] = True
                self.slots[k]["alignment"] = "ALIGNED"
                self.slots[k]["temp"] = 48.5
                self.slots[k]["status"] = "WARN_OVERHEAT"
                self.slots[k]["cable_state"] = "CONNECTED"
                self.slots[k]["cable_connected"] = True
                self.slots[k]["cable_charger"] = "Trụ sạc EV 1" if k in ("Slot 1", "Slot 2") else "Trụ sạc EV 2"
            elif mode == "DANGER":
                self.slots[k]["occupied"] = True
                self.slots[k]["alignment"] = "ALIGNED"
                self.slots[k]["temp"] = 65.2
                self.slots[k]["status"] = "DANGER_OVERHEAT"
                self.slots[k]["cable_state"] = "CONNECTED"
                self.slots[k]["cable_connected"] = True
                self.slots[k]["cable_charger"] = "Trụ sạc EV 1" if k in ("Slot 1", "Slot 2") else "Trụ sạc EV 2"

        self.update_telemetry_cards()

    # VẼ ĐÈ OSD ĐA GIÁC BÁM SÁT 1080P
    def apply_osd(self, frame):
        h_frame, w_frame = frame.shape[:2]
        self.raw_w = w_frame
        self.raw_h = h_frame
        blink = (int(time.time() * 3) % 2 == 0)

        if self.var_pccc:
            if blink:
                cv2.rectangle(frame, (8, 8), (w_frame - 8, h_frame - 8), (0, 0, 255), 14)
                overlay = frame.copy()
                cv2.rectangle(overlay, (0, 0), (w_frame, 110), (0, 0, 200), -1)
                cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)
                cv2.putText(frame, "[CANH BAO PCCC: NGUY CO CHAY NO PIN EV]",
                            (40, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 3)
            return frame

        scale_x = w_frame / 1920.0
        scale_y = h_frame / 1080.0

        if self.is_connected:
            has_visible_target = (
                bool(getattr(self, "scene_has_parking_lot", False))
                if self.is_slots_locked
                else bool(getattr(self, "has_detected_target", False) and getattr(self, "scene_has_parking_lot", False))
            )
            if not has_visible_target:
                font = cv2.FONT_HERSHEY_SIMPLEX
                if self.is_slots_locked:
                    border_col = (0, 140, 255) if blink else (0, 80, 220)
                    border_thk = max(6, int(round(10 * scale_x)))
                    cv2.rectangle(frame, (5, 5), (w_frame - 5, h_frame - 5), border_col, border_thk)

                    banner_h = max(64, int(round(88 * scale_y)))
                    banner_roi = frame[0:banner_h, 0:w_frame]
                    banner_overlay = np.full_like(banner_roi, (0, 95, 220))
                    cv2.addWeighted(banner_overlay, 0.78, banner_roi, 0.22, 0, banner_roi)

                    warn_txt = "[CANH BAO: VAT CAN CHE KHUAT CAMERA! VUI LONG KIEM TRA TAM NHIN]"
                    w_scale = 1.05 * scale_x
                    w_thk = max(2, int(round(3 * scale_x)))
                    (tw, th), _ = cv2.getTextSize(warn_txt, font, w_scale, w_thk)
                    tx = max(20, (w_frame - tw) // 2)
                    ty = (banner_h + th) // 2
                    cv2.putText(frame, warn_txt, (tx, ty), font, w_scale, (255, 255, 255), w_thk, cv2.LINE_AA)

                    pill_txt = "[CANH BAO: VAT CAN CHE KHUAT]"
                    pill_col = (0, 165, 255)
                else:
                    pill_txt = "[CHO DOI TUONG: CHUA THAY SA BAN 4 O]"
                    pill_col = (0, 200, 255)

                f_scale = 0.62 * scale_x
                (lw, lh), _ = cv2.getTextSize(pill_txt, font, f_scale, 2)
                px1 = max(12, w_frame - lw - 38)
                py1 = max(12, h_frame - lh - 38)
                px2 = min(w_frame - 12, w_frame - 16)
                py2 = min(h_frame - 12, h_frame - 14)
                cv2.rectangle(frame, (px1, py1), (px2, py2), (20, 24, 33), -1)
                cv2.rectangle(frame, (px1, py1), (px2, py2), pill_col, 1, cv2.LINE_AA)
                cv2.putText(
                    frame, pill_txt, (px1 + 10, py2 - 8),
                    font, f_scale, pill_col, 2, cv2.LINE_AA
                )
                return frame

        badges = []

        for slot_name, info in self.slots.items():
            pts = info["points"]
            scaled_pts = []
            for p in pts:
                px = max(0, min(w_frame - 1, int(round(p[0] * scale_x))))
                py = max(0, min(h_frame - 1, int(round(p[1] * scale_y))))
                scaled_pts.append([px, py])
            np_pts = np.array(scaled_pts, dtype=np.int32).reshape((-1, 1, 2))

            temp = info.get("temp", 30.0)
            status = info.get("status", "STANDBY")
            occupied = info.get("occupied", False)
            align = info.get("alignment", "NONE")
            c_state = info.get("cable_state", "CONNECTED" if info.get("cable_connected", False) else "NONE")
            cable_conn = (c_state == "CONNECTED") and occupied
            cable_in_slot = (c_state == "IN_SLOT_UNPLUGGED")

            is_demo_slot = slot_name in getattr(self, "demo_overrides", set())
            is_mated_live = bool(occupied and align == "ALIGNED" and cable_conn)
            esp_full_osd = bool(info.get("esp_charge_full", False))
            esp_stop_osd = str(info.get("esp_stop_reason") or "")
            esp_chg_osd = bool(info.get("esp_charging", False))

            if status == "DANGER_OVERHEAT" or temp >= 60.0:
                is_dashed = False
                color = (0, 0, 255) if blink else (100, 100, 255)
                status_txt = "OVERHEAT"
                border_thick = 4
                fill_color = (0, 0, 200)
                fill_alpha = 0.25
            elif status == "WARN_OVERHEAT" or temp >= 40.0:
                is_dashed = False
                color = (0, 165, 255)
                status_txt = "HOT"
                border_thick = 3
                fill_color = (0, 140, 255)
                fill_alpha = 0.18
            elif occupied and esp_stop_osd and not cable_conn and not info.get("esp_charging") and self._is_esp_edge_fresh():
                # 22/12: DISCHARGED chi khi KHONG con cam / khong sac (truoc: co stop cu tu lan bao rut nham -> che CHARGING)
                # Ngat sac giua chung (ESP32 "stop": MANUAL / UNPLUG / RELAY) -> ly do chi giu trong du lieu
                is_dashed = False
                color = (0, 140, 255)
                status_txt = "DISCHARGED"
                border_thick = 3
                fill_color = (0, 120, 255)
                fill_alpha = 0.14
            elif occupied and esp_full_osd and self._is_esp_edge_fresh():
                # Da sac toi moc (ESP32 "full": true)
                is_dashed = False
                color = (255, 200, 0)
                status_txt = "CHARGED"
                border_thick = 3
                fill_color = (255, 180, 0)
                fill_alpha = 0.14
            elif (status == "CHARGING" and (is_demo_slot or is_mated_live)) or (
                    occupied and esp_chg_osd and self._is_esp_edge_fresh()):
                # Dang sac THAT: lay tu ESP32 (truoc 21/12 chi che do demo moi hien CHARGING)
                is_dashed = False
                color = (0, 255, 0)
                status_txt = "CHARGING"
                border_thick = 3
                fill_color = (0, 200, 0)
                fill_alpha = 0.15
            elif is_mated_live or (status == "PLUGGED" and is_demo_slot):
                is_dashed = False
                color = (0, 255, 160)
                status_txt = "PLUGGED"
                border_thick = 3
                fill_color = (0, 220, 140)
                fill_alpha = 0.14
            else:
                is_dashed = True
                if not occupied:
                    enc_by = info.get("encroached_by")
                    if enc_by:
                        color = (0, 165, 255)
                        status_txt = "BLOCKED"
                        border_thick = 3
                        fill_color = (0, 140, 255)
                        fill_alpha = 0.12
                    elif cable_in_slot:
                        color = (0, 215, 255)
                        status_txt = "EMPTY"
                        border_thick = 2
                        fill_color = (0, 180, 255)
                        fill_alpha = 0.08
                    else:
                        color = (255, 255, 255)
                        status_txt = "EMPTY"
                        border_thick = 2
                        fill_color = None
                        fill_alpha = 0.0
                elif align == "MISALIGNED":
                    color = (0, 0, 255)
                    status_txt = "MISALIGNED"
                    border_thick = 3
                    fill_color = (0, 0, 220)
                    fill_alpha = 0.14
                elif align == "TILTED":
                    color = (0, 215, 255)
                    status_txt = "TILTED"
                    border_thick = 3
                    fill_color = (0, 215, 255)
                    fill_alpha = 0.14
                else:
                    if cable_in_slot:
                        color = (255, 215, 0)
                        status_txt = "UNPLUGGED"
                        border_thick = 3
                        fill_color = (255, 200, 0)
                        fill_alpha = 0.14
                    else:
                        color = (0, 255, 0)
                        status_txt = "UNPLUGGED"
                        border_thick = 3
                        fill_color = (0, 220, 0)
                        fill_alpha = 0.14

            if fill_color is not None and fill_alpha > 0:
                rx, ry, rw, rh = cv2.boundingRect(np_pts)
                rx2 = min(w_frame, rx + rw)
                ry2 = min(h_frame, ry + rh)
                if rx2 > rx and ry2 > ry:
                    roi = frame[ry:ry2, rx:rx2]
                    roi_overlay = roi.copy()
                    cv2.fillPoly(roi_overlay, [np_pts - [rx, ry]], fill_color)
                    cv2.addWeighted(roi_overlay, fill_alpha, roi, 1.0 - fill_alpha, 0, roi)

            if is_dashed:
                draw_dashed_polygon(frame, scaled_pts, color, thickness=border_thick, dash_len=14, gap_len=8)
            else:
                cv2.polylines(frame, [np_pts], True, color, border_thick, cv2.LINE_AA)

            if bool(info.get("esp_locked", False)) and self._is_esp_edge_fresh():
                # O bi KHOA: bieu tuong o khoa o GIUA o do (cac o khac giu nguyen)
                l_cx = int(np.mean([p[0] for p in scaled_pts]))
                l_cy = int(np.mean([p[1] for p in scaled_pts]))
                _, _, l_w, l_h = cv2.boundingRect(np_pts)
                l_size = int(max(26, min(90, 0.34 * min(l_w, l_h))))
                draw_lock_icon(frame, l_cx, l_cy, l_size, "")   # Ly do khoa chi giu trong du lieu (esp_lock_reason)
                status_txt = "LOCKED"

            pts_sorted_y = sorted(scaled_pts, key=lambda p: p[1])
            bot_pts = pts_sorted_y[-2:] if len(pts_sorted_y) >= 2 else scaled_pts
            cx = int(np.mean([p[0] for p in bot_pts]))
            max_y = max([p[1] for p in scaled_pts])
            # Quy tac nhan toi gian (chot 21/12): "A01 <TRANG THAI>", nhiet do / khoang cach nam o dong phu
            slot_id_osd = ("A0" + slot_name[-1]) if slot_name[-1:].isdigit() else slot_name
            badge_txt = f"{slot_id_osd} {status_txt}"
            font = cv2.FONT_HERSHEY_SIMPLEX
            font_scale = 0.52 * scale_x
            thickness = 2
            (tw, th), _ = cv2.getTextSize(badge_txt, font, font_scale, thickness)

            bx1 = max(5, min(w_frame - tw - 21, cx - tw // 2 - 8))
            by1 = max(5, min(h_frame - th - 15, max_y + 8))
            bx2 = bx1 + tw + 16
            by2 = by1 + th + 10

            esp_live_osd = self._is_esp_edge_fresh()
            sub_txt = ""
            sub_col = (200, 220, 240)
            if esp_live_osd:
                e_d = info.get("esp_dist_cm")
                e_uok = info.get("esp_ultra_ok")
                e_uoor = bool(info.get("esp_ultra_oor", False))
                e_t = info.get("esp_temp_c")
                e_tok = info.get("esp_temp_ok")
                d_bad = (e_uok is False) or (e_d is None) or (e_d <= 0.0)
                t_bad = (e_tok is False) or (e_t is None)
                d_part = "ERR" if d_bad else (">200cm" if (e_uoor or e_d >= 199.5) else f"{e_d:.1f}cm")
                t_part = "ERR" if (e_tok is False) else ("--C" if e_t is None else f"{e_t:.1f}C")
                sub_txt = f"{d_part} | {t_part}"
                sub_col = (60, 60, 255) if (d_bad or t_bad) else (120, 255, 160)
            # 22/12/2026: % pin (SOC) cua xe trong o - doc tu Hub /api/fused-state (ESP32 -> ESP8266 -> MQTT -> Hub)
            _soc_fn = getattr(self, "_hub_soc_for", None)
            soc_v = _soc_fn(slot_name) if (occupied and callable(_soc_fn)) else None
            if soc_v is not None:
                sub_txt = f"{sub_txt} | {soc_v}%" if sub_txt else f"{soc_v}%"

            badges.append({
                "txt": badge_txt, "col": color, "rect": [bx1, by1, bx2, by2],
                "font": font, "scale": font_scale, "thk": thickness, "cx": cx, "by2": by2,
                "th": th, "sub_txt": sub_txt, "sub_col": sub_col,
            })

        for i in range(len(badges)):
            b1 = badges[i]
            for j in range(i + 1, len(badges)):
                b2 = badges[j]
                if abs(b1["cx"] - b2["cx"]) < (b1["rect"][2] - b1["rect"][0] + b2["rect"][2] - b2["rect"][0]) // 2 + 8:
                    if abs(b1["rect"][1] - b2["rect"][1]) < 28:
                        diff = 28 - abs(b1["rect"][1] - b2["rect"][1])
                        b2["rect"][1] = min(h_frame - b2["th"] - 15, b2["rect"][1] + diff)
                        b2["rect"][3] = b2["rect"][1] + (b2["th"] + 10)
                        b2["by2"] = b2["rect"][3]

        for b in badges:
            bx1, by1, bx2, by2 = b["rect"]
            cv2.rectangle(frame, (bx1, by1), (bx2, by2), (20, 24, 33), -1)
            cv2.rectangle(frame, (bx1, by1), (bx2, by2), b["col"], 1, cv2.LINE_AA)
            cv2.putText(frame, b["txt"], (bx1 + 8, b["by2"] - 5), b["font"], b["scale"], (255, 255, 255), b["thk"], cv2.LINE_AA)
            sub_t = b.get("sub_txt")
            if sub_t:
                s_scale = max(0.38, 0.43 * scale_x)
                (stw, sth), _ = cv2.getTextSize(sub_t, b["font"], s_scale, 1)
                sx1 = max(5, min(w_frame - stw - 14, b["cx"] - stw // 2 - 6))
                sy1 = min(h_frame - sth - 8, by2 + 2)
                sx2 = sx1 + stw + 12
                sy2 = sy1 + sth + 6
                cv2.rectangle(frame, (sx1, sy1), (sx2, sy2), (12, 18, 30), -1)
                cv2.rectangle(frame, (sx1, sy1), (sx2, sy2), b["sub_col"], 1, cv2.LINE_AA)
                cv2.putText(frame, sub_t, (sx1 + 6, sy2 - 3), b["font"], s_scale, b["sub_col"], 1, cv2.LINE_AA)

        if (self._is_ev_detection_enabled() and overlay_visible(self.config, "show_ev_charger_osd")
                and hasattr(self, "ev_chargers") and self.ev_chargers):
            blue_color = (255, 120, 0)
            border_thick = max(2, int(round(2.5 * scale_x)))
            for ev_name, ev_info in self.ev_chargers.items():
                pts = ev_info.get("points", [])
                if len(pts) >= 4:
                    scaled_ev_pts = []
                    for p in pts:
                        px = max(0, min(w_frame - 1, int(round(p[0] * scale_x))))
                        py = max(0, min(h_frame - 1, int(round(p[1] * scale_y))))
                        scaled_ev_pts.append([px, py])
                    np_ev_pts = np.array(scaled_ev_pts, dtype=np.int32).reshape((-1, 1, 2))

                    cv2.polylines(frame, [np_ev_pts], isClosed=True, color=blue_color,
                                  thickness=border_thick, lineType=cv2.LINE_AA)

                    ev_cx = int(np.mean([p[0] for p in scaled_ev_pts]))
                    ev_max_y = max([p[1] for p in scaled_ev_pts])
                    ev_badge_txt = f"[{to_ascii_osd(ev_name)}]"
                    font = cv2.FONT_HERSHEY_SIMPLEX
                    font_scale = 0.50 * scale_x
                    thickness = 2
                    (tw, th), _ = cv2.getTextSize(ev_badge_txt, font, font_scale, thickness)
                    bx1 = max(5, min(w_frame - tw - 21, ev_cx - tw // 2 - 8))
                    by1 = max(5, min(h_frame - th - 13, ev_max_y + 8))
                    bx2 = bx1 + tw + 16
                    by2 = by1 + th + 8
                    cv2.rectangle(frame, (bx1, by1), (bx2, by2), (20, 24, 33), -1)
                    cv2.rectangle(frame, (bx1, by1), (bx2, by2), blue_color, 1, cv2.LINE_AA)
                    cv2.putText(frame, ev_badge_txt, (bx1 + 8, by2 - 5), font, font_scale,
                                (255, 255, 255), thickness, cv2.LINE_AA)

        show_car_detect = (
            self.is_slots_locked
            and hasattr(self, "switch_show_car_detect")
            and bool(self.switch_show_car_detect.get())
        )
        if show_car_detect:
            font_car = cv2.FONT_HERSHEY_SIMPLEX
            yolo_box_color = (255, 190, 0)
            for slot_name, info in self.slots.items():
                if not info.get("occupied", False):
                    continue
                det_sc = float(info.get("car_det_score", 0.0))
                if det_sc <= 0.0:
                    det_sc = float(info.get("car_confidence", 0.0))

                c_quad = info.get("car_quad")
                thk_b = max(2, int(round(2.5 * scale_x)))
                if c_quad is not None and len(c_quad) == 4:
                    sc_quad = np.array(
                        [
                            [
                                max(2, min(w_frame - 3, int(round(p[0] * scale_x)))),
                                max(2, min(h_frame - 3, int(round(p[1] * scale_y)))),
                            ]
                            for p in c_quad
                        ],
                        dtype=np.int32,
                    )
                    cv2.polylines(frame, [sc_quad.reshape((-1, 1, 2))], True, (16, 20, 28), thk_b + 2, cv2.LINE_AA)
                    cv2.polylines(frame, [sc_quad.reshape((-1, 1, 2))], True, yolo_box_color, thk_b, cv2.LINE_AA)
                    lbl_anchor_x = int(sc_quad[0, 0])
                    lbl_anchor_y = int(min(sc_quad[0, 1], sc_quad[1, 1]))
                else:
                    c_bbox = info.get("car_bbox")
                    if c_bbox is None or len(c_bbox) != 4:
                        continue
                    bx1 = max(2, min(w_frame - 3, int(round(c_bbox[0] * scale_x))))
                    by1 = max(2, min(h_frame - 3, int(round(c_bbox[1] * scale_y))))
                    bx2 = max(bx1 + 6, min(w_frame - 2, int(round(c_bbox[2] * scale_x))))
                    by2 = max(by1 + 6, min(h_frame - 2, int(round(c_bbox[3] * scale_y))))
                    cv2.rectangle(frame, (bx1, by1), (bx2, by2), (16, 20, 28), thk_b + 2, cv2.LINE_AA)
                    cv2.rectangle(frame, (bx1, by1), (bx2, by2), yolo_box_color, thk_b, cv2.LINE_AA)
                    lbl_anchor_x, lbl_anchor_y = bx1, by1

                car_tag = f"car {det_sc:.2f}" if det_sc > 0 else "car"
                f_car = max(0.42, 0.50 * scale_x)
                thk_t = max(1, int(round(1.6 * scale_x)))
                (ctw, cth), _ = cv2.getTextSize(car_tag, font_car, f_car, thk_t)
                pad_x = max(5, int(round(6 * scale_x)))
                pad_y = max(4, int(round(5 * scale_y)))
                lbl_x1 = max(2, min(w_frame - ctw - 2 * pad_x - 2, lbl_anchor_x))
                lbl_x2 = min(w_frame - 2, lbl_x1 + ctw + 2 * pad_x)
                lbl_y2 = lbl_anchor_y
                lbl_y1 = lbl_y2 - (cth + 2 * pad_y)
                if lbl_y1 < 2:
                    lbl_y1 = lbl_anchor_y
                    lbl_y2 = min(h_frame - 2, lbl_anchor_y + cth + 2 * pad_y)
                cv2.rectangle(frame, (lbl_x1, lbl_y1), (lbl_x2, lbl_y2), yolo_box_color, -1)
                cv2.putText(
                    frame,
                    car_tag,
                    (lbl_x1 + pad_x, lbl_y2 - pad_y),
                    font_car,
                    f_car,
                    (15, 20, 28),
                    thk_t,
                    cv2.LINE_AA,
                )

        if self.is_slots_locked and hasattr(self, "_cable_osd_lock"):
            with self._cable_osd_lock:
                plug_markers = list(self.detected_cables_osd.get("plug_markers", []))
                port_markers = list(self.detected_cables_osd.get("port_markers", []))
                conn_lines = list(self.detected_cables_osd.get("connected", []))
                in_slot_lines = list(self.detected_cables_osd.get("in_slot_unplugged", []))
                out_lines = list(self.detected_cables_osd.get("outside_unplugged", []))

            show_wire = hasattr(self, "switch_show_cable_wire") and bool(self.switch_show_cable_wire.get())
            if show_wire:
                def _scale_pls(pls):
                    if abs(scale_x - 1.0) < 1e-3 and abs(scale_y - 1.0) < 1e-3:
                        return pls
                    return [np.round(p.astype(np.float32) * [scale_x, scale_y]).astype(np.int32) for p in pls]

                if conn_lines:
                    thk_c = max(2, int(round(3.0 * scale_x)))
                    s_pls = _scale_pls(conn_lines)
                    cv2.polylines(frame, s_pls, isClosed=False, color=(12, 22, 20), thickness=thk_c + 2, lineType=cv2.LINE_AA)
                    cv2.polylines(frame, s_pls, isClosed=False, color=(0, 255, 180), thickness=thk_c, lineType=cv2.LINE_AA)
                if in_slot_lines:
                    thk_u = max(2, int(round(2.5 * scale_x)))
                    s_pls = _scale_pls(in_slot_lines)
                    cv2.polylines(frame, s_pls, isClosed=False, color=(18, 22, 28), thickness=thk_u + 2, lineType=cv2.LINE_AA)
                    cv2.polylines(frame, s_pls, isClosed=False, color=(0, 215, 255), thickness=thk_u, lineType=cv2.LINE_AA)
                if out_lines:
                    thk_o = max(2, int(round(2.5 * scale_x)))
                    s_pls = _scale_pls(out_lines)
                    cv2.polylines(frame, s_pls, isClosed=False, color=(18, 22, 28), thickness=thk_o + 2, lineType=cv2.LINE_AA)
                    cv2.polylines(frame, s_pls, isClosed=False, color=(0, 140, 255), thickness=thk_o, lineType=cv2.LINE_AA)

            show_port = (
                not hasattr(self, "switch_show_charging_port")
                or bool(self.switch_show_charging_port.get())
            )

            # Port / EVGun moi (plug_port_locator): thay khung cong / sung cu
            show_gun = (
                not hasattr(self, "switch_show_charging_gun")
                or bool(self.switch_show_charging_gun.get())
            )
            # Cong tac "Hien thi cong sac" / "Hien thi sung sac" chi an / hien lop ve; nhan dien va trang thai cam van chay
            pp_snap = dict(getattr(self, "pp_osd", None) or {}) if (ppl is not None and (show_port or show_gun)) else {}
            if ppl is not None:
                # Bo Port/EVGun la nguon duy nhat: KHONG ve khung cong / sung / "[DA CAM SAC]" cua bo do day cu,
                # ke ca khi pp_osd tam rong (tranh 2 lop thay nhau hien -> nhap nhay)
                port_markers, plug_markers = [], []
            if pp_snap:
                for pp_slot, (pp_loc, pp_conn) in pp_snap.items():
                    if pp_slot not in self.slots or not self.slots[pp_slot].get("occupied", False):
                        continue
                    sl = dict(pp_loc)
                    for k_poly in ("port_poly", "gun_poly"):
                        if sl.get(k_poly) is not None:
                            sl[k_poly] = np.asarray(sl[k_poly], np.float32) * np.array([scale_x, scale_y], np.float32)
                    if sl.get("pin_tip") is not None:
                        sl["pin_tip"] = (sl["pin_tip"][0] * scale_x, sl["pin_tip"][1] * scale_y)
                    try:
                        ppl.draw_plug_port(frame, sl, pp_conn, False, label_prefix=pp_slot.replace("Slot ", "A0"),
                                           show_port=show_port, show_gun=show_gun)
                    except Exception as e_pp:
                        print(f"[CAM] [PlugPort] Loi ve OSD {pp_slot}: {e_pp}")

            # Khi đã cắm (CONNECTED): gom cổng sạc + súng sạc thành 1 hình chữ nhật duy nhất theo từng ô
            merged_connected_slots = {}
            for pm in port_markers:
                pm_slot = pm.get("slot")
                if not pm_slot or pm_slot not in self.slots:
                    continue
                s_info = self.slots[pm_slot]
                if (not s_info.get("occupied", False)) or s_info.get("alignment", "NONE") != "ALIGNED":
                    continue
                if pm.get("state") == "CONNECTED" or s_info.get("cable_connected", False):
                    entry = merged_connected_slots.setdefault(pm_slot, {"boxes": [], "charger": s_info.get("cable_charger")})
                    p_poly = pm.get("port_poly")
                    p_bbox = pm.get("port_bbox")
                    p_pt = pm.get("port_point")
                    if p_poly is not None and len(p_poly) == 4:
                        xs_p = [float(pt_v[0]) for pt_v in p_poly]
                        ys_p = [float(pt_v[1]) for pt_v in p_poly]
                        entry["boxes"].append([min(xs_p), min(ys_p), max(xs_p), max(ys_p)])
                    elif p_bbox is not None and len(p_bbox) == 4:
                        entry["boxes"].append([float(v) for v in p_bbox])
                    elif p_pt is not None:
                        entry["boxes"].append([float(p_pt[0]) - 18.0, float(p_pt[1]) - 12.0, float(p_pt[0]) + 18.0, float(p_pt[1]) + 12.0])

            for mk in plug_markers:
                mk_slot = mk.get("slot")
                if not mk_slot or mk_slot not in self.slots:
                    continue
                s_info = self.slots[mk_slot]
                if (not s_info.get("occupied", False)) or s_info.get("alignment", "NONE") != "ALIGNED":
                    continue
                if mk.get("state") == "CONNECTED" or s_info.get("cable_connected", False):
                    entry = merged_connected_slots.setdefault(mk_slot, {"boxes": [], "charger": s_info.get("cable_charger")})
                    if mk.get("charger"):
                        entry["charger"] = mk.get("charger")
                    bbox = mk.get("plug_bbox")
                    pt = mk.get("plug_point")
                    if bbox is not None and len(bbox) == 4:
                        entry["boxes"].append([float(v) for v in bbox])
                    elif pt is not None:
                        entry["boxes"].append([float(pt[0]) - 18.0, float(pt[1]) - 14.0, float(pt[0]) + 18.0, float(pt[1]) + 14.0])

            for c_slot, m_info in merged_connected_slots.items():
                boxes = m_info.get("boxes", [])
                if not boxes:
                    continue
                pad_m = max(2, int(round(3.0 * scale_x)))
                ux1 = max(2, min(w_frame - 3, int(round(min(b[0] for b in boxes) * scale_x)) - pad_m))
                uy1 = max(2, min(h_frame - 3, int(round(min(b[1] for b in boxes) * scale_y)) - pad_m))
                ux2 = max(ux1 + 14, min(w_frame - 2, int(round(max(b[2] for b in boxes) * scale_x)) + pad_m))
                uy2 = max(uy1 + 10, min(h_frame - 2, int(round(max(b[3] for b in boxes) * scale_y)) + pad_m))

                col_m = (0, 255, 160)
                thk_m = max(2, int(round(2.5 * scale_x)))
                cv2.rectangle(frame, (ux1, uy1), (ux2, uy2), (15, 20, 25), thk_m + 2, cv2.LINE_AA)
                cv2.rectangle(frame, (ux1, uy1), (ux2, uy2), col_m, thk_m, cv2.LINE_AA)

                chg = m_info.get("charger")
                ev_tag = to_ascii_osd(chg[-4:]) if chg else "EV"
                lbl_m = f"[DA CAM SAC: {ev_tag}]"
                f_m = 0.42 * scale_x
                (mtw, mth), _ = cv2.getTextSize(lbl_m, cv2.FONT_HERSHEY_SIMPLEX, f_m, 1)
                mcx = (ux1 + ux2) // 2
                mtx = max(6, min(w_frame - mtw - 10, mcx - mtw // 2))
                mty = max(mth + 10, uy1 - 6)
                cv2.rectangle(frame, (mtx - 5, mty - mth - 5), (mtx + mtw + 5, mty + 4), (20, 24, 33), -1)
                cv2.rectangle(frame, (mtx - 5, mty - mth - 5), (mtx + mtw + 5, mty + 4), col_m, 1, cv2.LINE_AA)
                cv2.putText(frame, lbl_m, (mtx, mty), cv2.FONT_HERSHEY_SIMPLEX, f_m, col_m, 1, cv2.LINE_AA)

            # Khi chưa cắm: vẽ riêng lẻ CỔNG SẠC và SÚNG SẠC
            for pm in (port_markers if show_port else []):
                pm_slot = pm.get("slot")
                if pm_slot and pm_slot in merged_connected_slots:
                    continue
                if pm_slot and pm_slot in self.slots:
                    s_info = self.slots[pm_slot]
                    if (not s_info.get("occupied", False)) or s_info.get("alignment", "NONE") != "ALIGNED":
                        continue
                p_pt = pm.get("port_point")
                p_bbox = pm.get("port_bbox")
                p_poly = pm.get("port_poly")
                p_state = pm.get("state", "READY")
                if p_state == "CONNECTED" or p_pt is None or p_bbox is None or len(p_bbox) != 4:
                    continue
                p_col = (255, 110, 235)
                p_lbl = "[Port]"

                px1 = max(2, min(w_frame - 3, int(round(p_bbox[0] * scale_x))))
                py1 = max(2, min(h_frame - 3, int(round(p_bbox[1] * scale_y))))
                px2 = max(px1 + 10, min(w_frame - 2, int(round(p_bbox[2] * scale_x))))
                py2 = max(py1 + 6, min(h_frame - 2, int(round(p_bbox[3] * scale_y))))
                ppx = max(6, min(w_frame - 6, int(round(p_pt[0] * scale_x))))
                ppy = max(6, min(h_frame - 6, int(round(p_pt[1] * scale_y))))

                thk_p = max(2, int(round(2.0 * scale_x)))
                if p_poly is not None and len(p_poly) == 4:
                    sc_poly = np.array(
                        [[max(2, min(w_frame - 2, int(round(pt_v[0] * scale_x)))),
                          max(2, min(h_frame - 2, int(round(pt_v[1] * scale_y))))] for pt_v in p_poly],
                        dtype=np.int32,
                    ).reshape((-1, 1, 2))
                    cv2.polylines(frame, [sc_poly], True, (15, 20, 25), thk_p + 2, cv2.LINE_AA)
                    cv2.polylines(frame, [sc_poly], True, p_col, thk_p, cv2.LINE_AA)
                else:
                    cv2.rectangle(frame, (px1, py1), (px2, py2), (15, 20, 25), thk_p + 2, cv2.LINE_AA)
                    cv2.rectangle(frame, (px1, py1), (px2, py2), p_col, thk_p, cv2.LINE_AA)
                cv2.circle(frame, (ppx, ppy), max(3, int(round(4.0 * scale_x))), p_col, -1, cv2.LINE_AA)

                f_sp = 0.38 * scale_x
                (ptw, pth), _ = cv2.getTextSize(p_lbl, cv2.FONT_HERSHEY_SIMPLEX, f_sp, 1)
                ptx = max(6, min(w_frame - ptw - 10, ppx - ptw // 2))
                pty = min(h_frame - 8, py2 + pth + 8)
                cv2.rectangle(frame, (ptx - 4, pty - pth - 4), (ptx + ptw + 4, pty + 3), (20, 24, 33), -1)
                cv2.rectangle(frame, (ptx - 4, pty - pth - 4), (ptx + ptw + 4, pty + 3), p_col, 1, cv2.LINE_AA)
                cv2.putText(frame, p_lbl, (ptx, pty), cv2.FONT_HERSHEY_SIMPLEX, f_sp, p_col, 1, cv2.LINE_AA)

            for mk in plug_markers:
                m_state = mk.get("state", "OUTSIDE")
                if m_state != "IN_SLOT_UNPLUGGED":
                    continue
                mk_slot = mk.get("slot")
                if mk_slot and mk_slot in merged_connected_slots:
                    continue
                if mk_slot and mk_slot in self.slots:
                    s_info = self.slots[mk_slot]
                    if (not s_info.get("occupied", False)) or s_info.get("alignment", "NONE") != "ALIGNED":
                        continue
                pt = mk.get("plug_point")
                bbox = mk.get("plug_bbox")
                if pt is None:
                    continue

                px = max(10, min(w_frame - 10, int(round(pt[0] * scale_x))))
                py = max(10, min(h_frame - 10, int(round(pt[1] * scale_y))))
                col = (0, 215, 255)
                lbl = "[EVGun: CHUA CAM (LO KIM)]" if mk.get("pin_visible", False) else "[EVGun: CHUA CAM]"

                if bbox is not None and len(bbox) == 4:
                    x1 = max(2, min(w_frame - 3, int(round(bbox[0] * scale_x))))
                    y1 = max(2, min(h_frame - 3, int(round(bbox[1] * scale_y))))
                    x2 = max(x1 + 12, min(w_frame - 2, int(round(bbox[2] * scale_x))))
                    y2 = max(y1 + 12, min(h_frame - 2, int(round(bbox[3] * scale_y))))
                    clen = max(7, min(14, (x2 - x1) // 3, (y2 - y1) // 3))
                    thk = max(2, int(round(2.5 * scale_x)))
                    for (ax, ay, bx_c, by_c, cx_c, cy_c) in [
                        (x1, y1 + clen, x1, y1, x1 + clen, y1),
                        (x2 - clen, y1, x2, y1, x2, y1 + clen),
                        (x1, y2 - clen, x1, y2, x1 + clen, y2),
                        (x2 - clen, y2, x2, y2, x2, y2 - clen),
                    ]:
                        pts_c = np.array([[ax, ay], [bx_c, by_c], [cx_c, cy_c]], dtype=np.int32).reshape(-1, 1, 2)
                        cv2.polylines(frame, [pts_c], False, (15, 20, 25), thk + 2, cv2.LINE_AA)
                        cv2.polylines(frame, [pts_c], False, col, thk, cv2.LINE_AA)
                    anchor_y = y1
                else:
                    anchor_y = py - 12

                r_dot = max(4, int(round(5.5 * scale_x)))
                cv2.circle(frame, (px, py), r_dot + 2, (15, 20, 25), -1, cv2.LINE_AA)
                cv2.circle(frame, (px, py), r_dot, col, -1, cv2.LINE_AA)

                f_sc = 0.42 * scale_x
                (utw, uth), _ = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, f_sc, 1)
                tx = max(6, min(w_frame - utw - 10, px - utw // 2))
                ty = max(uth + 10, anchor_y - 6)
                cv2.rectangle(frame, (tx - 5, ty - uth - 5), (tx + utw + 5, ty + 4), (20, 24, 33), -1)
                cv2.rectangle(frame, (tx - 5, ty - uth - 5), (tx + utw + 5, ty + 4), col, 1, cv2.LINE_AA)
                cv2.putText(frame, lbl, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, f_sc, col, 1, cv2.LINE_AA)

        self._draw_barrier_osd(frame, scale_x, scale_y)

        if getattr(self, "is_slots_locked", False):
            lock_txt = ""   # Da khoa 4 o: khong ghi chu (thong tin cau hinh, khong phai trang thai xe)
            lock_col = (0, 230, 0)
        else:
            target_dur = getattr(self, "calib_duration_target", 3.0)
            start_t = getattr(self, "calib_start_time", None)
            if start_t is not None:
                rem_sec = max(0.0, target_dur - (time.time() - start_t))
                lock_txt = f"CALIBRATING {rem_sec:.1f}s"
            else:
                lock_txt = "CALIBRATING"
            lock_col = (0, 180, 255)

        if lock_txt:
            (lw, lh), _ = cv2.getTextSize(lock_txt, cv2.FONT_HERSHEY_SIMPLEX, 0.65 * scale_x, 2)
            cv2.putText(frame, lock_txt, (w_frame - lw - 25, h_frame - 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65 * scale_x, lock_col, 2, cv2.LINE_AA)

        return frame

    def _draw_barrier_osd(self, frame, scale_x: float, scale_y: float):
        """Vẽ trực quan vạch Barie (P1->P2), 3 vùng Trước/Dưới/Sau, xe tự do và chế độ vẽ tương tác."""
        h_frame, w_frame = frame.shape[:2]
        font = cv2.FONT_HERSHEY_SIMPLEX

        if getattr(self, "_barrier_draw_mode", False):
            banner = "[VE VACH BARIE] Click 2 diem P1 -> P2 tren video | Chuot phai de huy"
            (bw, bh), _ = cv2.getTextSize(banner, font, 0.62 * scale_x, 2)
            bx1 = max(10, (w_frame - bw) // 2 - 14)
            cv2.rectangle(frame, (bx1, 14), (bx1 + bw + 28, 14 + bh + 18), (15, 23, 42), -1)
            cv2.rectangle(frame, (bx1, 14), (bx1 + bw + 28, 14 + bh + 18), (255, 190, 0), 2, cv2.LINE_AA)
            cv2.putText(frame, banner, (bx1 + 14, 14 + bh + 8), font, 0.62 * scale_x, (255, 235, 140), 2, cv2.LINE_AA)
            if len(self._barrier_draw_pts) == 1:
                p1 = self._barrier_draw_pts[0]
                s1 = (int(round(p1[0] * scale_x)), int(round(p1[1] * scale_y)))
                cv2.circle(frame, s1, 7, (0, 220, 255), -1, cv2.LINE_AA)
                if self._barrier_hover_pt is not None:
                    hp = self._barrier_hover_pt
                    s2 = (int(round(hp[0] * scale_x)), int(round(hp[1] * scale_y)))
                    cv2.line(frame, s1, s2, (0, 220, 255), 3, cv2.LINE_AA)
                    cv2.circle(frame, s2, 6, (0, 255, 128), -1, cv2.LINE_AA)

        ctrl = getattr(self, "barrier_controller", None)
        if ctrl is None or not overlay_visible(self.config, "show_barrier_osd"):
            return  # che do ve vach (phia tren) van hien; chi an vung Truoc/Duoi/Sau + nhan trang thai

        slot_pts_dict = {
            k: v.get("points", []) for k, v in (getattr(self, "slots", None) or {}).items() if len(v.get("points", [])) == 4
        }
        ev_pts_dict = {
            k: v.get("points", []) for k, v in (getattr(self, "ev_chargers", None) or {}).items() if len(v.get("points", [])) >= 4
        }
        with self._barrier_lock:
            if not bool(ctrl.config.get("enabled", True)):
                return
            b_state = dict(self.latest_barrier_state) if isinstance(self.latest_barrier_state, dict) else {}
            geom = ctrl.get_geometry(1920, 1080, slots_pts=slot_pts_dict, ev_pts=ev_pts_dict)
        if geom is None:
            return

        def _scale_poly(poly):
            return np.array(
                [[max(0, min(w_frame - 1, int(round(p[0] * scale_x)))), max(0, min(h_frame - 1, int(round(p[1] * scale_y))))] for p in poly],
                dtype=np.int32,
            )

        before_p = _scale_poly(geom["before_poly"])
        under_p = _scale_poly(geom["under_poly"])
        after_p = _scale_poly(geom["after_poly"])

        for poly_arr, tint, alpha in (
            (before_p, (255, 200, 0), 0.11),
            (under_p, (0, 175, 255), 0.17),
            (after_p, (255, 110, 60), 0.11),
        ):
            rx, ry, rw, rh = cv2.boundingRect(poly_arr)
            rx2, ry2 = min(w_frame, rx + rw), min(h_frame, ry + rh)
            if rx2 > rx and ry2 > ry:
                sub = frame[ry:ry2, rx:rx2]
                ov = sub.copy()
                cv2.fillPoly(ov, [poly_arr - [rx, ry]], tint)
                cv2.addWeighted(ov, alpha, sub, 1.0 - alpha, 0, sub)

        draw_dashed_polygon(frame, under_p.tolist(), (0, 195, 255), thickness=2, dash_len=10, gap_len=6)
        draw_dashed_polygon(frame, before_p.tolist(), (255, 210, 0), thickness=2, dash_len=12, gap_len=7)
        draw_dashed_polygon(frame, after_p.tolist(), (255, 140, 80), thickness=2, dash_len=12, gap_len=7)

        gate_cmd = str(b_state.get("gateCommand", "CLOSED")).upper()
        status_code = str(b_state.get("statusCode", "IDLE_CLOSED"))
        arm_vis = str(b_state.get("armVisualState", "CALIBRATING")).upper()
        arm_mismatch = bool(b_state.get("armMismatch", False))
        if arm_mismatch:
            bar_col = (0, 60, 255)
        elif status_code == "LOT_FULL_DENIED":
            bar_col = (0, 0, 255)
        elif status_code == "HOLD_UNDER_BARRIER":
            bar_col = (0, 215, 255)
        elif gate_cmd == "OPEN":
            bar_col = (0, 240, 80)
        else:
            bar_col = (60, 70, 255)

        p1_s = (int(round(float(geom["p1"][0]) * scale_x)), int(round(float(geom["p1"][1]) * scale_y)))
        p2_s = (int(round(float(geom["p2"][0]) * scale_x)), int(round(float(geom["p2"][1]) * scale_y)))
        line_thk = max(3, int(round(4.0 * scale_x)))
        if arm_vis == "OPEN" and not arm_mismatch:
            draw_dashed_polygon(frame, [list(p1_s), list(p2_s)], bar_col, thickness=line_thk, dash_len=14, gap_len=10)
        else:
            cv2.line(frame, p1_s, p2_s, bar_col, line_thk, cv2.LINE_AA)
        cv2.circle(frame, p1_s, 5, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(frame, p2_s, 5, (255, 255, 255), -1, cv2.LINE_AA)

        mid_b = np.array([(p1_s[0] + p2_s[0]) * 0.5, (p1_s[1] + p2_s[1]) * 0.5], dtype=np.float32)
        d_vec = geom.get("drive_dir", geom["n_in"])
        n_s = np.array([float(d_vec[0]) * scale_x, float(d_vec[1]) * scale_y], dtype=np.float32)
        n_norm = float(np.linalg.norm(n_s)) + 1e-6
        n_u = n_s / n_norm
        arr_a = (int(round(mid_b[0] - 28 * scale_x * n_u[0])), int(round(mid_b[1] - 28 * scale_y * n_u[1])))
        arr_b = (int(round(mid_b[0] + 28 * scale_x * n_u[0])), int(round(mid_b[1] + 28 * scale_y * n_u[1])))
        cv2.arrowedLine(frame, arr_a, arr_b, (255, 255, 255), 2, cv2.LINE_AA, tipLength=0.35)

        def _draw_zone_tag(poly_pts, label_txt, fg_col):
            cx = int(round(float(np.mean(poly_pts[:, 0]))))
            cy = int(round(float(np.max(poly_pts[:, 1])) - 10 * scale_y))
            (lw, lh), _ = cv2.getTextSize(label_txt, font, 0.44 * scale_x, 1)
            lx = max(6, min(w_frame - lw - 10, cx - lw // 2))
            ly = max(lh + 12, min(h_frame - 8, cy))
            cv2.rectangle(frame, (lx - 5, ly - lh - 4), (lx + lw + 5, ly + 4), (15, 23, 42), -1)
            cv2.putText(frame, label_txt, (lx, ly), font, 0.44 * scale_x, fg_col, 1, cv2.LINE_AA)

        # Dat ten theo VI TRI so voi bai (chot 21/12): vung TRUOC nam ngoai bai = OUT, vung SAU nam trong bai = IN
        _draw_zone_tag(before_p, "OUT", (255, 230, 100))
        _draw_zone_tag(after_p, "IN", (255, 185, 120))

        zone_col = {
            "BEFORE_BARRIER": (255, 220, 0),
            "UNDER_BARRIER": (0, 215, 255),
            "AFTER_BARRIER": (80, 240, 120),
            "FRONT_LANE": (255, 195, 40),
        }
        for car in b_state.get("cars", []):
            bpts = car.get("boxPts")
            if bpts and len(bpts) == 4:
                c_poly = _scale_poly(bpts)
                z = str(car.get("zone", "NONE"))
                if z not in ("BEFORE_BARRIER", "UNDER_BARRIER", "AFTER_BARRIER"):
                    continue
                ccol = zone_col.get(z, (0, 255, 255))
                cv2.polylines(frame, [c_poly], True, ccol, 2, cv2.LINE_AA)   # Chi ve khung xe, khong ghi chu vung

        # Nhan barie toi gian (chot 21/12); ly do chi tiet (statusText, khoa, can) giu trong du lieu / log
        st_txt = barrier_osd_label(b_state, arm_mismatch)
        (stw, sth), _ = cv2.getTextSize(st_txt, font, 0.48 * scale_x, 2)
        sx = max(6, min(w_frame - stw - 18, int(mid_b[0] - stw * 0.5)))
        sy = max(sth + 14, min(p1_s[1], p2_s[1]) - 10)
        bg_col = (20, 20, 95) if arm_mismatch else (15, 23, 42)
        txt_col = (140, 235, 255) if arm_mismatch else (255, 255, 255)
        cv2.rectangle(frame, (sx - 6, sy - sth - 6), (sx + stw + 8, sy + 5), bg_col, -1)
        cv2.rectangle(frame, (sx - 6, sy - sth - 6), (sx + stw + 8, sy + 5), bar_col, 2 if arm_mismatch else 1, cv2.LINE_AA)
        cv2.putText(frame, st_txt, (sx, sy), font, 0.48 * scale_x, txt_col, 2, cv2.LINE_AA)

    # RENDER VIDEO SIÊU MƯỢT
    def update_video_canvas(self):
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if now_str != self._last_clock_str:
            self._last_clock_str = now_str
            self.lbl_clock.configure(text=now_str)

        if self.is_connected and self.stream_thread:
            ret, frame, fid = self.stream_thread.read_if_new(self._last_rendered_frame_id)
            if ret and frame is not None:
                self._last_rendered_frame_id = fid
                with self._raw_frame_lock:
                    self.current_raw_frame = frame.copy()

                fps_str = f"FPS: {self.stream_thread.fps:.1f}"
                if fps_str != self._last_fps_str:
                    self._last_fps_str = fps_str
                    self.lbl_fps_pill.configure(text=fps_str)

                h, w = frame.shape[:2]
                res_str = f"{w}x{h} Full HD"
                if res_str != self._last_res_str:
                    self._last_res_str = res_str
                    self.lbl_res_pill.configure(text=res_str)

                if self.switch_osd.get():
                    frame = self.apply_osd(frame)
                with self._raw_frame_lock:
                    self.current_osd_frame = frame

                canvas_w = self.video_canvas.winfo_width()
                canvas_h = self.video_canvas.winfo_height()

                if canvas_w > 10 and canvas_h > 10:
                    scale = min(canvas_w / float(w), canvas_h / float(h))
                    new_w = max(1, int(w * scale))
                    new_h = max(1, int(h * scale))

                    x_center = canvas_w // 2
                    y_center = canvas_h // 2
                    self._canvas_render_geom = (x_center, y_center, new_w, new_h, w, h)

                    resized_bgr = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
                    resized_rgb = cv2.cvtColor(resized_bgr, cv2.COLOR_BGR2RGB)
                    img_pil = Image.fromarray(resized_rgb)
                    self.cached_img_tk = ImageTk.PhotoImage(image=img_pil)

                    if self.canvas_img_id is None:
                        self.canvas_img_id = self.video_canvas.create_image(
                            x_center, y_center, image=self.cached_img_tk, anchor=tk.CENTER
                        )
                    else:
                        self.video_canvas.coords(self.canvas_img_id, x_center, y_center)
                        self.video_canvas.itemconfig(self.canvas_img_id, image=self.cached_img_tk)

        self.after(15, self.update_video_canvas)

    def take_snapshot(self):
        with self._raw_frame_lock:
            if self.current_raw_frame is None:
                messagebox.showwarning("Cảnh báo", "Chưa có luồng camera để chụp ảnh.")
                return
            save_frame = self.current_raw_frame.copy()

        filename = f"snapshot_1080p_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
        filepath = os.path.join(SNAPSHOT_DIR, filename)

        if self.switch_osd.get():
            save_frame = self.apply_osd(save_frame)

        cv2.imwrite(filepath, save_frame, [cv2.IMWRITE_JPEG_QUALITY, 98])
        self.show_toast("Đã chụp ảnh 1080p", f"Đã lưu ảnh Full HD 1080p vào:\n{filename}")

    def open_snapshot_dir(self):
        if sys.platform == "win32":
            os.startfile(SNAPSHOT_DIR)
        else:
            messagebox.showinfo("Thư mục", SNAPSHOT_DIR)

    def show_toast(self, title, msg):
        messagebox.showinfo(title, msg)


def main():
    embedded = "--embedded" in sys.argv
    app = SmartEVParkingApp(embedded=embedded)

    def on_closing():
        app.is_app_running = False
        if getattr(app, "web_bridge", None) is not None:
            app.web_bridge.stop()
        if app.stream_thread:
            app.stream_thread.stop()
        ai_t = getattr(app, "_ai_thread", None)
        if ai_t is not None and ai_t.is_alive():
            ai_t.join(timeout=1.5)
        app.destroy()

    app.protocol("WM_DELETE_WINDOW", on_closing)
    if embedded and sys.platform == "win32":
        def _emit_embedded_hwnd():
            try:
                import ctypes
                app.update_idletasks()
                top_hwnd = ctypes.windll.user32.GetParent(app.winfo_id()) or app.winfo_id()
                print(f"SEPCS_CAM_HWND:{int(top_hwnd)}", flush=True)
            except Exception as exc:
                print(f"[CAM] Khong lay duoc HWND nhung: {exc}", flush=True)
        app.after(150, _emit_embedded_hwnd)
    if "--auto-connect" in sys.argv:
        app.after(600, app.connect_camera)
    app.mainloop()

if __name__ == "__main__":
    main()
