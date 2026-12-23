"""Bo cong cu cau hinh Wi-Fi SEPCS cho ESP32 / ESP8266 / Hub / Camera (Web khong can).

Nguon duy nhat: firmware/wifi_profiles.local.json (gitignore, co mat khau).
  python scripts/wifi_config_tool.py init                 # tao file nguon tu Secrets.h ESP32 hien tai
  python scripts/wifi_config_tool.py apply [--from-hotspot]  # ghi 5 mang vao Secrets.h ca 2 board
  python scripts/wifi_config_tool.py report [--out DIR]   # xuat cau hinh tung thanh phan (KHONG mat khau)
  python scripts/wifi_config_tool.py check                # loi (exit 1) neu 2 board lech / hotspot sai / ban dung cu
  python scripts/wifi_config_tool.py sync-hotspot [--no-compile]  # (launcher tu goi) hotspot doi -> Secrets.h + bien dich
Sau khi apply: bien dich + nap lai (scripts/flash_boards.ps1).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_FILE = ROOT / "firmware" / "wifi_profiles.local.json"
BOARDS = {
    "ESP32": {"sketch": ROOT / "firmware" / "esp32" / "esp_slave", "bin": ROOT / "firmware" / "build" / "esp32" / "esp_slave.ino.bin"},
    "ESP8266": {"sketch": ROOT / "firmware" / "esp8266" / "esp_master",
                "bin": ROOT / "firmware" / "build" / "esp8266" / "esp_master.ino.bin"},
}
CAMERA_CFG = ROOT / "camera_vision" / "config" / "camera_config.json"
CAMERA_LOCAL_CFG = ROOT / "camera_vision" / "config" / "camera_config.local.json"
HUB_HEALTH_URL = "http://127.0.0.1:18891/api/hub/health"

# 5 o Wi-Fi: thu tu trung voi firmware/*/src/wifi_profiles.cpp
SLOTS = [
    ("nha", "SEPCS_SECRET_WIFI_SSID", "SEPCS_SECRET_WIFI_PASS", "Wi-Fi nhà"),
    ("iotnhom5", "SEPCS_SECRET_WIFI_ALT_SSID", "SEPCS_SECRET_WIFI_ALT_PASS", "Mạng nhóm"),
    ("truong_t3", "SEPCS_SECRET_WIFI_THIRD_SSID", "SEPCS_SECRET_WIFI_THIRD_PASS", "Trường tầng 3"),
    ("truong_t4", "SEPCS_SECRET_WIFI_FOURTH_SSID", "SEPCS_SECRET_WIFI_FOURTH_PASS", "Trường tầng 4"),
    ("hotspot", "SEPCS_SECRET_WIFI_HOTSPOT_SSID", "SEPCS_SECRET_WIFI_HOTSPOT_PASS", "Hotspot máy tính (ưu tiên)"),
]
DEFINE_RE = re.compile(r'^(\s*#define\s+(SEPCS_SECRET_\w+)\s+)"((?:[^"\\]|\\.)*)"(.*)$')


# ---------- Secrets.h ----------
def _unescape(v: str) -> str:
    return v.replace('\\"', '"').replace("\\\\", "\\")


def _escape(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"')


def read_secrets(path: Path) -> dict:
    out = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        m = DEFINE_RE.match(line)
        if m:
            out[m.group(2)] = _unescape(m.group(3))
    return out


def write_secrets(path: Path, values: dict) -> list:
    """Ghi/thay cac #define trong values, giu nguyen dong khac (MQTT, Supabase...). Tra danh sach key da doi."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    seen, changed = set(), []
    for i, line in enumerate(lines):
        m = DEFINE_RE.match(line)
        if m and m.group(2) in values:
            key = m.group(2)
            seen.add(key)
            new_val = values[key]
            if _unescape(m.group(3)) != new_val:
                changed.append(key)
            lines[i] = f'{m.group(1)}"{_escape(new_val)}"{m.group(4)}'
    for key, val in values.items():
        if key not in seen:
            lines.append(f'#define {key} "{_escape(val)}"')
            changed.append(key)
    if changed:   # khong doi thi khong ghi -> ban dung khong bi coi la cu
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return changed


def profiles_from_secrets(sec: dict) -> list:
    return [{"slot": i, "id": sid, "label": label, "ssid": sec.get(ks, ""), "password": sec.get(kp, "")}
            for i, (sid, ks, kp, label) in enumerate(SLOTS)]


def profiles_to_defines(profiles: list) -> dict:
    by_id = {p["id"]: p for p in profiles}
    out = {}
    for sid, ks, kp, _ in SLOTS:
        p = by_id.get(sid, {})
        out[ks] = str(p.get("ssid", "") or "")
        out[kp] = str(p.get("password", "") or "")
    return out


def public_profile(p: dict) -> dict:
    """Ban khong mat khau de xuat bao cao."""
    pw = p.get("password", "")
    return {"slot": p["slot"], "id": p["id"], "label": p["label"], "ssid": p.get("ssid", ""),
            "mat_khau": ("mạng mở" if not pw else f"có ({len(pw)} ký tự)") if p.get("ssid") else "—"}


# ---------- Hotspot Windows ----------
_HOTSPOT_PS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType = WindowsRuntime]
[void][Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]
$p = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
if (-not $p) { '{"available":false}'; exit }
$m = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($p)
$c = $m.GetCurrentAccessPointConfiguration()
@{available=$true; ssid=$c.Ssid; password=$c.Passphrase; band="$($c.Band)"; state="$($m.TetheringOperationalState)";
  clients=$m.ClientCount; share_from=$p.ProfileName} | ConvertTo-Json -Compress
"""


def read_windows_hotspot() -> dict:
    if sys.platform != "win32":
        return {"available": False}
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _HOTSPOT_PS],
                             capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace").stdout
        return json.loads(out.strip().splitlines()[-1])
    except Exception:
        return {"available": False}


# ---------- Camera / Hub / ban dung ----------
def read_camera() -> dict:
    cfg = {}
    for p in (CAMERA_CFG, CAMERA_LOCAL_CFG):
        if p.is_file():
            try:
                cfg.update(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                pass
    return {"active_ip_profile": cfg.get("active_ip_profile", ""), "camera_ip": cfg.get("camera_ip", ""),
            "ip_presets": cfg.get("ip_presets", {}), "esp_lan_ips": cfg.get("esp_lan_ips", {}),
            "esp_lan_ip": cfg.get("esp_lan_ip", "")}


def read_hub(url: str = HUB_HEALTH_URL) -> dict:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=2) as r:
            d = json.loads(r.read().decode("utf-8"))
        edge = d.get("edgeHandshake") or {}
        master = d.get("esp8266Master") or {}
        return {"running": True, "esp32_lan_ip": edge.get("espLanIp", ""), "esp8266_ip": master.get("masterIp", ""),
                "espFresh": d.get("espFresh"), "cameraFresh": d.get("cameraFresh"), "emqx": d.get("emqxConnected")}
    except Exception:
        return {"running": False}


def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def build_state(board: str) -> dict:
    info = BOARDS[board]
    b = info["bin"]
    newest = max((p for p in info["sketch"].rglob("*") if p.is_file() and p.suffix in (".ino", ".h", ".cpp", ".c")),
                 key=lambda p: p.stat().st_mtime, default=None)
    if not b.is_file():
        return {"bin": _rel(b), "exists": False, "fresh": False}
    fresh = newest is None or b.stat().st_mtime >= newest.stat().st_mtime
    return {"bin": _rel(b), "exists": True, "fresh": fresh,
            "built_at": datetime.fromtimestamp(b.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "newest_source": newest.name if newest else ""}


# ---------- Kiem tra ----------
def collect(hotspot: dict | None = None, hub: dict | None = None) -> dict:
    boards = {name: profiles_from_secrets(read_secrets(info["sketch"] / "Secrets.h")) for name, info in BOARDS.items()}
    hotspot = read_windows_hotspot() if hotspot is None else hotspot
    return {"boards": boards, "hotspot": hotspot, "camera": read_camera(),
            "hub": read_hub() if hub is None else hub, "builds": {n: build_state(n) for n in BOARDS}}


def find_issues(state: dict) -> list:
    issues = []
    b32, b8266 = state["boards"]["ESP32"], state["boards"]["ESP8266"]
    for p32, p8 in zip(b32, b8266):
        if p32["ssid"] != p8["ssid"] or p32["password"] != p8["password"]:
            issues.append(f"Ô {p32['slot']} ({p32['label']}): ESP32 và ESP8266 KHÁC nhau")
    hs = state.get("hotspot") or {}
    slot_hs = b32[4]
    if hs.get("available"):
        if hs.get("ssid") != slot_hs["ssid"]:
            issues.append(f"Hotspot Windows tên '{hs.get('ssid')}' ≠ firmware '{slot_hs['ssid']}'")
        elif hs.get("password") != slot_hs["password"]:
            issues.append("Hotspot Windows mật khẩu ≠ firmware")
        if hs.get("band") and "TwoPointFour" not in hs["band"] and hs["band"] != "Auto":
            issues.append(f"Hotspot đang ở băng tần {hs['band']} - camera/ESP chỉ dùng 2.4 GHz")
    if not slot_hs["ssid"]:
        issues.append("Ô hotspot (4) đang trống trong firmware")
    for name, b in state["builds"].items():
        if not b["exists"]:
            issues.append(f"{name}: chưa có bản dựng {b['bin']}")
        elif not b["fresh"]:
            issues.append(f"{name}: bản dựng cũ hơn mã nguồn ({b['newest_source']}) - cần biên dịch lại")
    cam_hs = str((state["camera"].get("ip_presets") or {}).get("Hotspot", ""))
    if cam_hs and not cam_hs.startswith("192.168.137."):
        issues.append(f"Camera: IP chế độ Hotspot {cam_hs} không thuộc 192.168.137.x")
    return issues


# ---------- Xuat bao cao ----------
def render_report(state: dict, issues: list) -> str:
    L = [f"# Cấu hình Wi-Fi SEPCS ({datetime.now():%d/%m/%Y %H:%M})", "",
         "Không chứa mật khẩu. Web không cần cấu hình Wi-Fi (chạy trên máy tính, nói chuyện với Hub/EMQX/Supabase).", "",
         "## 1. Firmware (5 mạng, ô 4 = hotspot được ưu tiên)", "",
         "| Ô | Mạng | ESP32 SSID | ESP8266 SSID | Mật khẩu | Khớp 2 board |", "|---|---|---|---|---|---|"]
    for p32, p8 in zip(state["boards"]["ESP32"], state["boards"]["ESP8266"]):
        same = p32["ssid"] == p8["ssid"] and p32["password"] == p8["password"]
        L.append(f"| {p32['slot']} | {p32['label']} | {p32['ssid'] or '—'} | {p8['ssid'] or '—'} | "
                 f"{public_profile(p32)['mat_khau']} | {'✓' if same else '✗'} |")
    hs = state["hotspot"]
    L += ["", "## 2. Hotspot máy tính (Windows)", ""]
    if hs.get("available"):
        L += [f"- Tên: **{hs.get('ssid')}** · trạng thái: {hs.get('state')} · băng tần: {hs.get('band')} · "
              f"đang nối: {hs.get('clients')} · chia sẻ từ: {hs.get('share_from')}",
              f"- Khớp firmware: {'✓' if hs.get('ssid') == state['boards']['ESP32'][4]['ssid'] and hs.get('password') == state['boards']['ESP32'][4]['password'] else '✗'}"]
    else:
        L.append("- Không đọc được (máy không có Internet để chia sẻ hoặc không phải Windows).")
    cam = state["camera"]
    L += ["", "## 3. Camera AI", "", f"- Chế độ đang chọn: **{cam.get('active_ip_profile') or '—'}** · IP camera: {cam.get('camera_ip') or '—'}", "",
          "| Chế độ | IP camera | IP ESP32 |", "|---|---|---|"]
    for prof in ("Hotspot", "Nhà", "Trường"):
        L.append(f"| {prof} | {(cam.get('ip_presets') or {}).get(prof, '—')} | {(cam.get('esp_lan_ips') or {}).get(prof, '—')} |")
    hub = state["hub"]
    L += ["", "## 4. Hub", ""]
    L.append(f"- Đang chạy: IP ESP32 Hub đang dùng {hub.get('esp32_lan_ip') or '—'} · IP ESP8266 gần nhất {hub.get('esp8266_ip') or '—'} · "
             f"espFresh={hub.get('espFresh')} · cameraFresh={hub.get('cameraFresh')} · EMQX={hub.get('emqx')}"
             if hub.get("running") else "- Hub không chạy (không đọc được /api/hub/health).")
    L.append("- Hub không lưu Wi-Fi: chỉ dùng IP ESP32 thật do Camera AI / gói báo hiệu báo lên.")
    L += ["", "## 5. Bản dựng firmware", "", "| Board | File | Dựng lúc | Mới hơn mã nguồn |", "|---|---|---|---|"]
    for name, b in state["builds"].items():
        L.append(f"| {name} | {b['bin']} | {b.get('built_at', '—')} | {'✓' if b['fresh'] else '✗'} |")
    L += ["", "## 6. Vấn đề", ""] + ([f"- {x}" for x in issues] or ["- Không có."])
    return "\n".join(L) + "\n"


def export_report(state: dict, issues: list, out_dir: Path) -> list:
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    md = out_dir / "wifi_config_report.md"
    md.write_text(render_report(state, issues), encoding="utf-8")
    files.append(md)
    pub = {"boards": {n: [public_profile(p) for p in ps] for n, ps in state["boards"].items()},
           "hotspot": {k: v for k, v in (state["hotspot"] or {}).items() if k != "password"},
           "camera": state["camera"], "hub": state["hub"], "builds": state["builds"], "issues": issues}
    js = out_dir / "wifi_config_report.json"
    js.write_text(json.dumps(pub, ensure_ascii=False, indent=2), encoding="utf-8")
    files.append(js)
    cs = out_dir / "wifi_profiles_public.csv"
    with cs.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Ô", "Mạng", "ESP32 SSID", "ESP8266 SSID", "Mật khẩu", "Khớp 2 board"])
        for p32, p8 in zip(state["boards"]["ESP32"], state["boards"]["ESP8266"]):
            w.writerow([p32["slot"], p32["label"], p32["ssid"], p8["ssid"], public_profile(p32)["mat_khau"],
                        "Có" if (p32["ssid"], p32["password"]) == (p8["ssid"], p8["password"]) else "Không"])
    files.append(cs)
    return files


# ---------- Tu dong bo hotspot + bien dich (launcher goi khi khoi dong) ----------
FQBN = {"ESP32": "esp32:esp32:esp32", "ESP8266": "esp8266:esp8266:nodemcuv2"}
ARDUINO_CLI_CONFIG = Path.home() / ".arduinoIDE" / "arduino-cli.yaml"


def find_arduino_cli() -> str | None:
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
        if not base:
            continue
        for sub in (("Programs", "Arduino IDE"), ("Arduino IDE",)):
            p = Path(base, *sub, "resources", "app", "lib", "backend", "resources", "arduino-cli.exe")
            if p.is_file():
                return str(p)
    import shutil
    return shutil.which("arduino-cli")


def compile_board(name: str, cli: str | None = None, runner=subprocess.run) -> dict:
    """Bien dich 1 board vao firmware/build/<board>/ (gitignore). Tra {ok, msg}."""
    cli = cli or find_arduino_cli()
    if not cli:
        return {"ok": False, "msg": "không tìm thấy arduino-cli (cài Arduino IDE)"}
    cmd = [cli]
    if ARDUINO_CLI_CONFIG.is_file():
        cmd += ["--config-file", str(ARDUINO_CLI_CONFIG)]
    cmd += ["compile", "-b", FQBN[name], "--build-path", str(BOARDS[name]["bin"].parent), str(BOARDS[name]["sketch"])]
    try:
        r = runner(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        return {"ok": False, "msg": f"lỗi chạy arduino-cli: {exc}"}
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        err = next((ln.strip() for ln in out.splitlines() if "error" in ln.lower()), f"mã lỗi {r.returncode}")
        return {"ok": False, "msg": err[:200]}
    size = next((ln.strip() for ln in out.splitlines() if "Sketch uses" in ln or "code in flash" in ln), "")
    return {"ok": True, "msg": size or "OK"}


def sync_hotspot(compile_fw: bool = True, hotspot: dict | None = None, compiler=compile_board, log=print) -> dict:
    """So hotspot Windows voi o 4 firmware. Khac -> ghi Secrets.h 2 board (+ file nguon) roi bien dich lai.
    Khong bao gio in mat khau."""
    hs = read_windows_hotspot() if hotspot is None else hotspot
    if not hs.get("available") or not hs.get("ssid"):
        log("[WIFI] Không đọc được hotspot Windows (máy chưa có Internet để chia sẻ?) - bỏ qua đồng bộ.")
        return {"status": "no_hotspot"}
    secrets = {n: read_secrets(info["sketch"] / "Secrets.h") for n, info in BOARDS.items()}
    _, ks, kp, _ = SLOTS[4]
    old_ssid = secrets["ESP32"].get(ks, "")
    changed = any(s.get(ks, "") != hs["ssid"] or s.get(kp, "") != hs.get("password", "") for s in secrets.values())
    pass_changed = any(s.get(kp, "") != hs.get("password", "") for s in secrets.values())
    result = {"status": "unchanged", "ssid": hs["ssid"], "changed": changed, "builds": {}}

    if changed:
        if SOURCE_FILE.exists():
            profiles = json.loads(SOURCE_FILE.read_text(encoding="utf-8")).get("profiles", [])
        else:
            profiles = profiles_from_secrets(secrets["ESP32"])
        for p in profiles:
            if p["id"] == "hotspot":
                p["ssid"], p["password"] = hs["ssid"], hs.get("password", "")
        SOURCE_FILE.parent.mkdir(parents=True, exist_ok=True)
        SOURCE_FILE.write_text(json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2), encoding="utf-8")
        defines = profiles_to_defines(profiles)
        for info in BOARDS.values():
            write_secrets(info["sketch"] / "Secrets.h", defines)
        log(f"[WIFI] Hotspot Windows đã đổi: '{old_ssid or '—'}' -> '{hs['ssid']}'"
            f"{' (đổi cả mật khẩu)' if pass_changed else ''}. Đã cập nhật Secrets.h của ESP32 và ESP8266.")
        result["status"] = "updated"

    # Hotspot doi -> luon bien dich lai ca 2 board (khong chi dua vao gio sua file);
    # khong doi -> chi bien dich board co ban dung cu hon ma nguon (vd lan truoc bi tat giua chung).
    stale = list(BOARDS) if changed else [n for n in BOARDS if not build_state(n)["fresh"]]
    if not changed and not stale:
        log(f"[WIFI] Hotspot '{hs['ssid']}' khớp firmware, bản dựng đã mới - không cần làm gì.")
        return result
    if not compile_fw:
        log(f"[WIFI] Cần biên dịch lại: {', '.join(stale)} (đang tắt tự biên dịch).")
        result["status"] = "needs_compile"
        return result

    for name in stale:
        log(f"[WIFI] Đang biên dịch lại {name} (vài phút, chạy nền)...")
        r = compiler(name)
        result["builds"][name] = r
        log(f"[WIFI] {name}: {'xong - ' if r['ok'] else 'LỖI - '}{r['msg']}")
    if all(r["ok"] for r in result["builds"].values()):
        log("[WIFI] Firmware mới đã sẵn sàng. Cắm 2 board rồi nạp: "
            "powershell -ExecutionPolicy Bypass -File scripts\\flash_boards.ps1 -Esp32Port COMx -Esp8266Port COMy -Flash")
        result["status"] = "built" if result["status"] == "unchanged" else "updated_built"
    else:
        result["status"] = "compile_failed"
    return result


# ---------- API cho form Wi-Fi cua launcher ----------
def validate_profiles(profiles: list) -> list:
    """Loi nhap lieu (rong = hop le). SSID <= 32 byte; mat khau: trong (mang mo) hoac 8..63 ky tu (WPA2)."""
    errs = []
    if not any(str(p.get("ssid", "")).strip() for p in profiles):
        errs.append("Cần ít nhất 1 mạng Wi-Fi.")
    for p in profiles:
        ssid, pw = str(p.get("ssid", "")), str(p.get("password", ""))
        name = f"Ô {p.get('slot')} ({p.get('label', '')})"
        if any(c in ssid + pw for c in "\r\n"):
            errs.append(f"{name}: không được xuống dòng.")
        if len(ssid.encode("utf-8")) > 32:
            errs.append(f"{name}: tên mạng quá 32 byte.")
        if not ssid and pw:
            errs.append(f"{name}: có mật khẩu nhưng chưa có tên mạng.")
        if ssid and pw and not (8 <= len(pw) <= 63) and not p.get("password_from_windows"):
            errs.append(f"{name}: mật khẩu phải 8–63 ký tự (hoặc để trống nếu là mạng mở).")
    return errs


def load_profiles() -> list:
    """5 mang hien tai: tu file nguon, chua co thi tu Secrets.h ESP32."""
    if SOURCE_FILE.exists():
        try:
            profs = json.loads(SOURCE_FILE.read_text(encoding="utf-8")).get("profiles", [])
            if len(profs) == len(SLOTS):
                return profs
        except Exception:
            pass
    return profiles_from_secrets(read_secrets(BOARDS["ESP32"]["sketch"] / "Secrets.h"))


def save_profiles(profiles: list, hotspot: dict | None = None) -> dict:
    """Luu tu form: kiem tra -> (lay mat khau hotspot tu Windows neu duoc yeu cau) -> ghi file nguon + Secrets.h 2 board.
    Tra {ok, errors, changed:{board:[key]}}. Khong tra mat khau."""
    by_slot = {int(p.get("slot", -1)): dict(p) for p in profiles}
    clean = []
    for i, (sid, _, _, label) in enumerate(SLOTS):
        p = by_slot.get(i, {})
        clean.append({"slot": i, "id": sid, "label": label, "ssid": str(p.get("ssid", "")).strip(),
                      "password": str(p.get("password", "")), "password_from_windows": bool(p.get("password_from_windows"))})
    hs_row = clean[4]
    if hs_row["password_from_windows"]:
        hs = read_windows_hotspot() if hotspot is None else hotspot
        if not hs.get("available"):
            return {"ok": False, "errors": ["Không đọc được hotspot Windows để lấy mật khẩu."], "changed": {}}
        hs_row["ssid"] = hs_row["ssid"] or hs.get("ssid", "")
        hs_row["password"] = hs.get("password", "")
    errs = validate_profiles(clean)
    if errs:
        return {"ok": False, "errors": errs, "changed": {}}
    for p in clean:
        p.pop("password_from_windows", None)
    SOURCE_FILE.parent.mkdir(parents=True, exist_ok=True)
    SOURCE_FILE.write_text(json.dumps({"profiles": clean}, ensure_ascii=False, indent=2), encoding="utf-8")
    defines = profiles_to_defines(clean)
    changed = {n: write_secrets(info["sketch"] / "Secrets.h", defines) for n, info in BOARDS.items()}
    return {"ok": True, "errors": [], "changed": changed}


# ---------- Lenh ----------
def cmd_form_load(_args) -> int:
    """(launcher) In 5 mang dang JSON de dien form. Mat khau duoc in de form hien dau '*' - chi dung qua ong noi."""
    print(json.dumps({"profiles": load_profiles()}, ensure_ascii=False))
    return 0


def cmd_form_save(_args) -> int:
    """(launcher) Doc {profiles:[...]} tu stdin, luu. In ket qua JSON khong co mat khau."""
    data = json.loads(sys.stdin.read() or "{}")
    res = save_profiles(data.get("profiles", []))
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["ok"] else 1


def cmd_hotspot_info(_args) -> int:
    """(launcher) Ten/bang tan/trang thai hotspot Windows - KHONG in mat khau."""
    hs = read_windows_hotspot()
    print(json.dumps({k: v for k, v in hs.items() if k != "password"}, ensure_ascii=False))
    return 0 if hs.get("available") else 1


def cmd_sync_hotspot(args) -> int:
    r = sync_hotspot(compile_fw=not args.no_compile)
    return 1 if r["status"] == "compile_failed" else 0


def cmd_init(args) -> int:
    if SOURCE_FILE.exists() and not args.force:
        print(f"Đã có {SOURCE_FILE.relative_to(ROOT)} (dùng --force để tạo lại).")
        return 0
    profiles = profiles_from_secrets(read_secrets(BOARDS["ESP32"]["sketch"] / "Secrets.h"))
    SOURCE_FILE.write_text(json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Đã tạo {SOURCE_FILE.relative_to(ROOT)} từ Secrets.h ESP32 (có mật khẩu - không đưa lên git):")
    for p in profiles:
        print(f"  ô {p['slot']} {p['label']:28s} {p['ssid'] or '—'}")
    return 0


def cmd_apply(args) -> int:
    if not SOURCE_FILE.exists():
        print("Chưa có file nguồn. Chạy: python scripts/wifi_config_tool.py init")
        return 2
    data = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
    profiles = data.get("profiles", [])
    if args.from_hotspot:
        hs = read_windows_hotspot()
        if not hs.get("available"):
            print("Không đọc được hotspot Windows.")
            return 2
        for p in profiles:
            if p["id"] == "hotspot":
                p["ssid"], p["password"] = hs["ssid"], hs["password"]
        SOURCE_FILE.write_text(json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Đã lấy hotspot Windows '{hs['ssid']}' vào ô 4.")
    defines = profiles_to_defines(profiles)
    for name, info in BOARDS.items():
        changed = write_secrets(info["sketch"] / "Secrets.h", defines)
        print(f"{name}: {'đổi ' + ', '.join(changed) if changed else 'không đổi'}")
    print("Tiếp theo: biên dịch lại và nạp (scripts/flash_boards.ps1).")
    return 0


def cmd_report(args) -> int:
    state = collect()
    issues = find_issues(state)
    if args.out:
        for f in export_report(state, issues, Path(args.out)):
            print(f"Đã xuất {f}")
    else:
        print(render_report(state, issues))
    return 0


def cmd_check(_args) -> int:
    issues = find_issues(collect())
    print("\n".join(f"✗ {x}" for x in issues) if issues else "✓ Cấu hình Wi-Fi khớp ở mọi thành phần.")
    return 1 if issues else 0


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init"); p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_init)
    p = sub.add_parser("apply"); p.add_argument("--from-hotspot", action="store_true"); p.set_defaults(fn=cmd_apply)
    p = sub.add_parser("report"); p.add_argument("--out"); p.set_defaults(fn=cmd_report)
    p = sub.add_parser("check"); p.set_defaults(fn=cmd_check)
    p = sub.add_parser("sync-hotspot", help="launcher goi khi khoi dong: hotspot doi -> cap nhat Secrets.h + bien dich")
    p.add_argument("--no-compile", action="store_true"); p.set_defaults(fn=cmd_sync_hotspot)
    # 3 lenh noi bo cho form Wi-Fi cua launcher (giao tiep JSON qua ong noi)
    sub.add_parser("form-load").set_defaults(fn=cmd_form_load)
    sub.add_parser("form-save").set_defaults(fn=cmd_form_save)
    sub.add_parser("hotspot-info").set_defaults(fn=cmd_hotspot_info)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
