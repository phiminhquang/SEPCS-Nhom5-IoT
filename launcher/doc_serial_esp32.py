"""Ghi Serial ESP32 trong N giay vao launcher/logs/serial_esp32.log de chan doan.
Dung pyserial neu co; neu khong co thi dung 'arduino-cli monitor' (co san trong Arduino IDE)."""
import datetime, pathlib, subprocess, sys, threading, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
LOG = HERE / "logs" / "serial_esp32.log"
LOG.parent.mkdir(parents=True, exist_ok=True)
port = sys.argv[1] if len(sys.argv) > 1 else "COM3"
secs = int(sys.argv[2]) if len(sys.argv) > 2 else 120
f = open(LOG, "w", encoding="utf-8")

def out(txt):
    stamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
    f.write(f"[{stamp}] {txt}\n"); f.flush()
    print(txt, flush=True)

print(f"Serial {port} · {secs}s")
try:
    import serial  # pyserial
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.5
    s.dtr = False; s.rts = False   # khong reset ESP32 khi mo cong
    s.open()
    t0 = time.time()
    while time.time() - t0 < secs:
        line = s.readline()
        if line:
            out(line.decode("utf-8", "replace").rstrip())
    s.close()
except ImportError:
    import sepcs_launcher as L
    cli = L.find_arduino_cli()
    if not cli:
        out("LOI: khong co pyserial va khong tim thay arduino-cli."); sys.exit(1)
    cmd = L._arduino_cli_cmd(cli, "monitor", "-p", port, "--config", "baudrate=115200", "--quiet")
    
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace")
    threading.Timer(secs, p.kill).start()
    for line in p.stdout:
        out(line.rstrip())
    p.wait()

f.close()
print("Log:", LOG)
