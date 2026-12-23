"""Ghi log Serial ESP32 ra file TXT THO (nguyen van tung byte nhan duoc), khong lam reset bo (DTR/RTS tat).

Cach dung (PowerShell, tai thu muc Project):
    python scripts/esp32_serial_logger.py COM3
    python scripts/esp32_serial_logger.py COM3 --out logs_serial --send "TN2 ON" --seconds 60 --send-end "TN2 OFF"
Trong luc chay (che do tuong tac): go lenh roi Enter de gui xuong bo, vi du: TN2 ON / TN2 OFF / DIAG / XTALK.
Go  :q  de dung.
File ra:
    <ten>_raw.txt   : nguyen van byte tu Serial (khong them, khong bot)
    <ten>_ts.txt    : cung noi dung nhung moi dong co them gio may tinh [HH:MM:SS.mmm] (de canh thoi gian thao tac)
"""
import argparse, datetime, os, sys, threading, time
import serial  # pyserial


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--out", default="serial_logs")
    ap.add_argument("--name", default="")
    ap.add_argument("--send", action="append", default=[], help="Lenh gui ngay sau khi mo cong (co the lap lai)")
    ap.add_argument("--seconds", type=float, default=0, help=">0: tu dung sau so giay nay (khong tuong tac)")
    ap.add_argument("--send-end", action="append", default=[], help="Lenh gui truoc khi dung")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    base = os.path.join(a.out, f"{stamp}_{a.name or 'esp32'}")
    raw_f = open(base + "_raw.txt", "wb")
    ts_f = open(base + "_ts.txt", "w", encoding="utf-8", newline="\n")

    ser = serial.Serial()
    ser.port, ser.baudrate, ser.timeout = a.port, a.baud, 0.2
    ser.dtr = False   # Khong keo EN/IO0 -> ESP32 KHONG khoi dong lai khi mo cong
    ser.rts = False
    ser.open()
    stop = threading.Event()
    line_buf = bytearray()

    def ts():
        return datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]

    def reader():
        while not stop.is_set():
            chunk = ser.read(4096)
            if not chunk:
                continue
            raw_f.write(chunk); raw_f.flush()
            line_buf.extend(chunk)
            while b"\n" in line_buf:
                i = line_buf.index(b"\n")
                ln = bytes(line_buf[:i]).rstrip(b"\r").decode("utf-8", "replace")
                del line_buf[: i + 1]
                ts_f.write(f"[{ts()}] {ln}\n"); ts_f.flush()

    def send(cmd):
        ser.write((cmd.strip() + "\n").encode())
        ts_f.write(f"[{ts()}] >>> GUI LENH: {cmd.strip()}\n"); ts_f.flush()

    th = threading.Thread(target=reader, daemon=True); th.start()
    print(f"Dang ghi {a.port} -> {base}_raw.txt (va _ts.txt). Go lenh + Enter de gui, ':q' de dung.", flush=True)
    time.sleep(0.5)
    for c in a.send:
        send(c)
    try:
        if a.seconds > 0:
            time.sleep(a.seconds)
        else:
            for line in sys.stdin:
                if line.strip() == ":q":
                    break
                if line.strip():
                    send(line)
    except KeyboardInterrupt:
        pass
    for c in a.send_end:
        send(c); time.sleep(0.5)
    time.sleep(0.5)
    stop.set(); th.join(1.0); ser.close(); raw_f.close(); ts_f.close()
    print("Da luu:", base + "_raw.txt", "|", base + "_ts.txt")


if __name__ == "__main__":
    main()
