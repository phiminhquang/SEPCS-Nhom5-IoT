"""Chuyen SEPCS sang broker MQTT noi bo (Mosquitto) - 22/12/2026.

Viec lam (khong bao gio in mat khau ra man hinh):
  1. Sinh mat khau ngau nhien cho tai khoan `sepcs_device` (giu nguyen neu da co).
  2. Ghi file bam broker/passwd bang mosquitto_passwd -U (mat khau khong nam tren dong lenh).
  3. Dong bo cau hinh:
       cloud_hub/.env.local : EMQX_HOST/PORT/USER/PASS/TLS   (Hub Python)
       .env                 : MQTT_HOST/PORT/USER/PASS/TLS   (Web Node)
       firmware/esp8266/esp_master/Secrets.h : SEPCS_SECRET_MQTT_PASS (ESP8266)
     Gia tri EMQX Cloud cu duoc giu lai duoi dang dong chu thich "# CLOUD_BACKUP " de quay lai khi can.

Dung:
  python scripts/mqtt_local_setup.py apply      # thiet lap / dong bo (chay lai bao nhieu lan cung duoc)
  python scripts/mqtt_local_setup.py status     # xem trang thai (khong in mat khau)
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import secrets
import string
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Tuple

ROOT = pathlib.Path(__file__).resolve().parents[1]
BROKER_DIR = ROOT / "broker"
PASSWD_FILE = BROKER_DIR / "passwd"
HUB_ENV = ROOT / "cloud_hub" / ".env.local"
WEB_ENV = ROOT / ".env"
ESP8266_SECRETS = ROOT / "firmware" / "esp8266" / "esp_master" / "Secrets.h"
MOSQUITTO_DIR = pathlib.Path(os.environ.get("MOSQUITTO_DIR", r"C:\Program Files\mosquitto"))
USER = "sepcs_device"
LOCAL_HOST = "127.0.0.1"
LOCAL_PORT = 1883
BACKUP_TAG = "# CLOUD_BACKUP "

HUB_KEYS = {"host": "EMQX_HOST", "port": "EMQX_PORT", "user": "EMQX_USER", "pass": "EMQX_PASS", "tls": "EMQX_TLS"}
WEB_KEYS = {"host": "MQTT_HOST", "port": "MQTT_PORT", "user": "MQTT_USER", "pass": "MQTT_PASS", "tls": "MQTT_TLS"}


def gen_password(n: int = 24) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(n))
        if any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw):
            return pw


def read_env(path: pathlib.Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def update_env(path: pathlib.Path, values: Dict[str, str]) -> bool:
    """Ghi KEY=VALUE; gia tri cu khac (vd EMQX Cloud) duoc giu thanh dong '# CLOUD_BACKUP KEY=...'. Tra True neu file doi."""
    text = path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""
    lines = text.splitlines()
    new_lines: List[str] = []
    seen = set()
    backed = {ln[len(BACKUP_TAG):].split("=", 1)[0] for ln in lines if ln.startswith(BACKUP_TAG)}
    for ln in lines:
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", ln)
        if m and m.group(1) in values:
            key, old = m.group(1), m.group(2).strip()
            if key in seen:
                continue
            seen.add(key)
            if old.strip('"').strip("'") != values[key] and key not in backed:
                new_lines.append(f"{BACKUP_TAG}{key}={old}")
            new_lines.append(f"{key}={values[key]}")
        else:
            new_lines.append(ln)
    for key, val in values.items():
        if key not in seen:
            new_lines.append(f"{key}={val}")
    new_text = "\n".join(new_lines) + "\n"
    if new_text == (text if text.endswith("\n") or not text else text + "\n"):
        return False
    path.write_text(new_text, encoding="utf-8")
    return True


def _c_escape(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"')


def update_secret_define(path: pathlib.Path, macro: str, value: str) -> bool:
    text = path.read_text(encoding="utf-8", errors="ignore")
    pat = re.compile(rf'^(\s*#define\s+{macro}\s+")((?:\\.|[^"\\])*)(".*)$', re.MULTILINE)
    m = pat.search(text)
    esc = _c_escape(value)
    if m:
        if m.group(2) == esc:
            return False
        if BACKUP_TAG.strip() not in text:
            text = text.replace(m.group(0), f"// CLOUD_BACKUP: mat khau EMQX cu da thay bang broker noi bo 22/12\n{m.group(0)}", 1)
            m = pat.search(text)
        text = text[: m.start()] + f"{m.group(1)}{esc}{m.group(3)}" + text[m.end():]
    else:
        text = text.rstrip("\n") + f'\n#define {macro} "{esc}"\n'
    path.write_text(text, encoding="utf-8")
    return True


def write_passwd(password: str, mosquitto_dir: pathlib.Path = MOSQUITTO_DIR, dest: pathlib.Path = PASSWD_FILE) -> Tuple[bool, str]:
    tool = mosquitto_dir / "mosquitto_passwd.exe"
    if not tool.is_file():
        return False, f"Khong thay {tool}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="sepcs_pw_", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{USER}:{password}\n")
        r = subprocess.run([str(tool), "-U", tmp], capture_output=True, text=True)
        if r.returncode != 0:
            return False, (r.stderr or r.stdout).strip()[:200]
        os.replace(tmp, dest)
        return True, "OK"
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def current_local_password() -> Optional[str]:
    hub = read_env(HUB_ENV)
    if hub.get(HUB_KEYS["host"]) == LOCAL_HOST and hub.get(HUB_KEYS["pass"]):
        return hub[HUB_KEYS["pass"]]
    return None


def apply() -> Dict[str, object]:
    pw = current_local_password() or gen_password()
    ok, msg = write_passwd(pw)
    if not ok:
        return {"ok": False, "error": f"mosquitto_passwd: {msg}"}
    common = {"host": LOCAL_HOST, "port": str(LOCAL_PORT), "user": USER, "pass": pw}
    changed = {
        "hub_env": update_env(HUB_ENV, {HUB_KEYS[k]: v for k, v in common.items()} | {HUB_KEYS["tls"]: "0"}),
        "web_env": update_env(WEB_ENV, {WEB_KEYS[k]: v for k, v in common.items()} | {WEB_KEYS["tls"]: "false", "MQTT_ENABLED": "true"}),
        "esp8266_secrets": update_secret_define(ESP8266_SECRETS, "SEPCS_SECRET_MQTT_PASS", pw) if ESP8266_SECRETS.is_file() else False,
    }
    return {"ok": True, "user": USER, "host": f"{LOCAL_HOST}:{LOCAL_PORT}", "passwd_file": str(PASSWD_FILE.relative_to(ROOT)), "changed": changed}


def status() -> Dict[str, object]:
    hub, web = read_env(HUB_ENV), read_env(WEB_ENV)
    pw = hub.get(HUB_KEYS["pass"], "")
    esp = ESP8266_SECRETS.read_text(encoding="utf-8", errors="ignore") if ESP8266_SECRETS.is_file() else ""
    return {
        "hub": f"{hub.get(HUB_KEYS['host'])}:{hub.get(HUB_KEYS['port'])} tls={hub.get(HUB_KEYS['tls'], '?')}",
        "web": f"{web.get(WEB_KEYS['host'])}:{web.get(WEB_KEYS['port'])} tls={web.get(WEB_KEYS['tls'], '?')}",
        "passwords_match": bool(pw) and pw == web.get(WEB_KEYS["pass"]) and f'"{_c_escape(pw)}"' in esp,
        "passwd_file": PASSWD_FILE.is_file(),
        "mosquitto": (MOSQUITTO_DIR / "mosquitto.exe").is_file(),
    }


def main(argv: List[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    res = apply() if cmd == "apply" else status()
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
