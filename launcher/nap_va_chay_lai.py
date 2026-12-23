"""SEPCS: dung he thong -> bien dich & nap ESP32 + ESP8266 -> build web -> khoi dong lai.
Ghi ket qua vao launcher/logs/nap_va_chay_lai.log"""
import datetime, glob, os, pathlib, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sepcs_launcher as L  # chi dung ham tien ich, khong mo giao dien

LOG = HERE / "logs" / "nap_va_chay_lai.log"
LOG.parent.mkdir(parents=True, exist_ok=True)
logf = open(LOG, "w", encoding="utf-8")

def log(msg):
    line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    logf.write(line + "\n"); logf.flush()

def run(cmd, cwd=None, tag="", timeout=900):
    log(f"$ {' '.join(map(str, cmd))}")
    try:
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", env=env)
        tail = []
        for line in p.stdout:
            line = line.rstrip()
            tail.append(line); tail = tail[-60:]
            print(f"   {tag} {line}", flush=True)
        rc = p.wait(timeout=timeout)
    except Exception as e:
        log(f"   {tag} LOI chay lenh: {e}"); return False, ""
    out = "\n".join(tail)
    logf.write(out + "\n"); logf.flush()
    log(f"   {tag} exit={rc}")
    return rc == 0, out

def detect_chip(port):
    pats = glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Arduino15\packages\esp32\tools\esptool_py\*\esptool.exe"))
    if not pats:
        return None
    exe = sorted(pats)[-1]
    for sub in ("chip-id", "chip_id"):
        ok, out = run([exe, "--port", port, sub], tag=f"[chip {port}]", timeout=60)
        txt = out.upper()
        if "ESP8266" in txt: return "esp8266"
        if "ESP32" in txt: return "esp32"
    return None

results = {}
log("SEPCS firmware")
# 1. Dung he thong (giai phong cong COM)
run([L.resolve_python_exe(), str(HERE / "sepcs_launcher.py"), "--stop-all"], cwd=str(HERE), tag="[STOP]", timeout=120)
time.sleep(3)

# 2. Do cong COM & xac dinh chip
cli = L.find_arduino_cli()
log(f"arduino-cli: {cli}")
ports = L.detect_esp_com_ports()
log(f"Cong COM: {[(p['port'], p.get('name')) for p in ports]}")
target = {}
for p in ports:
    chip = detect_chip(p["port"])
    log(f"   {p['port']} -> {chip or 'khong nhan dien'}")
    if chip and chip not in target:
        target[chip] = p["port"]
if not target and ports:  # fallback theo ten driver nhu launcher
    for chip in ("esp32", "esp8266"):
        pk = L._pick_default_com_port(ports, chip)
        if pk: target.setdefault(chip, pk["port"])

# 3. Bien dich & nap
jobs = [("esp32", L.ESP32_FQBN, L.ESP32_FQBN, L.FIRMWARE_DIR),
        ("esp8266", L.ESP8266_FQBN, L.ESP8266_UPLOAD_FQBN, L.ESP8266_DIR)]
for chip, fqbn, upfqbn, sketch in jobs:
    if not cli:
        results[chip] = "KHONG CO arduino-cli"; continue
    ok, _ = run(L._arduino_cli_cmd(cli, "compile", "--fqbn", fqbn, str(sketch)), tag=f"[{chip} build]")
    if not ok:
        results[chip] = "BIEN DICH LOI"; continue
    port = target.get(chip)
    if not port:
        results[chip] = "Bien dich OK - CHUA CAM bo (khong nap)"; continue
    ok, _ = run(L._arduino_cli_cmd(cli, "upload", "-p", port, "--fqbn", upfqbn, str(sketch)), tag=f"[{chip} upload]")
    results[chip] = f"NAP OK ({port})" if ok else f"NAP LOI ({port})"

# 4. Build web (vite)
root = L.PROJECT_ROOT
node = L.resolve_node_exe()
vite = root / "node_modules" / "vite" / "bin" / "vite.js"
if node and vite.is_file():
    ok, _ = run([node, str(vite), "build"], cwd=str(root), tag="[web build]")
else:
    ok, _ = run(["cmd", "/c", "yarn", "build"], cwd=str(root), tag="[web build]")
results["web"] = "BUILD OK" if ok else "BUILD LOI"

# 5. Khoi dong lai toan bo
bat = HERE / "START_HARDWARE.bat"
subprocess.Popen(["cmd", "/c", "start", "", str(bat)], cwd=str(HERE))
log("Da goi START_HARDWARE.bat")
log("KET QUA: " + " | ".join(f"{k}: {v}" for k, v in results.items()))
logf.close()
