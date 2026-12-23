#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HỆ THỐNG QUẢN LÝ TIẾN TRÌNH VÀ BỘ NHỚ ĐỆM DEBUG TỰ ĐỘNG"""

import os
import sys
import time
import shutil
import subprocess
import argparse

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

CAMERA_VISION_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT_DIR = os.path.dirname(CAMERA_VISION_DIR)
AI_VISION_DIR = CAMERA_VISION_DIR

def kill_running_app_instances():
    """Tắt hoàn toàn tất cả tiến trình python đang chạy app.py."""
    current_pid = os.getpid()
    killed = []
    try:
        cmd = [
            "powershell", "-NoProfile", "-Command",
            "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
            "Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress"
        ]
        output = subprocess.check_output(cmd, text=True, errors="replace").strip()
        if output:
            import json
            try:
                data = json.loads(output)
            except Exception:
                data = []
            if isinstance(data, dict):
                data = [data]
            for proc in data:
                pid = proc.get("ProcessId")
                cmd_line = proc.get("CommandLine", "") or ""
                if pid and pid != current_pid:
                    if "app.py" in cmd_line or "test_suite" in cmd_line:
                        try:
                            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                                           capture_output=True, check=False)
                            killed.append((pid, cmd_line))
                        except Exception as e:
                            print(f"  [CANH BAO] Khong the dung PID {pid}: {e}")
    except Exception as e:
        print(f"  [LOI] Truy van tien trinh that bai: {e}")
    return killed

def clear_all_caches(target_dirs=None):
    """Xóa toàn bộ các thư mục __pycache__ và file *.pyc."""
    if target_dirs is None:
        target_dirs = [AI_VISION_DIR]

    cleared = []
    seen = set()
    for base in target_dirs:
        if not os.path.isdir(base):
            continue
        for root, dirs, files in os.walk(base):
            if "__pycache__" in dirs:
                p = os.path.join(root, "__pycache__")
                if p not in seen:
                    try:
                        shutil.rmtree(p)
                        cleared.append(p)
                        seen.add(p)
                    except Exception:
                        pass
            for f in files:
                if f.endswith(".pyc") or f.endswith(".pyo"):
                    p = os.path.join(root, f)
                    if p not in seen:
                        try:
                            os.remove(p)
                            cleared.append(p)
                            seen.add(p)
                        except Exception:
                            pass
    return cleared

def run_tests():
    """Chạy bộ kiểm thử tự động."""
    test_file = os.path.join(AI_VISION_DIR, "tests", "test_suite_parking_detection.py")
    if os.path.exists(test_file):
        print("\n--- DANG CHAY BO KIEM THU TU DONG (REGRESSION TEST SUITE) ---")
        res = subprocess.run([sys.executable, test_file], cwd=AI_VISION_DIR)
        return res.returncode == 0
    return True

def start_app_detached():
    """Khởi động app.py ở tiến trình độc lập mới (detached process)."""
    app_path = os.path.join(AI_VISION_DIR, "app.py")
    print(f"\n--- KHOI DONG LAI UNG DUNG APP.PY MOI: {app_path} ---")
    proc = subprocess.Popen(
        [sys.executable, "app.py"],
        cwd=AI_VISION_DIR,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, 'DETACHED_PROCESS', 0x00000008)
    )
    print(f"  [THANH CONG] Ung dung app.py da khoi chay voi PID: {proc.pid}")
    return proc.pid

def main():
    parser = argparse.ArgumentParser(description="Clean Restart & Process Manager for EV Parking System")
    parser.add_argument("--kill", action=argparse.BooleanOptionalAction, default=True, help="Tat/bo qua tien trinh app.py cu")
    parser.add_argument("--clear", action=argparse.BooleanOptionalAction, default=True, help="Xoa/giu cache __pycache__")
    parser.add_argument("--test", action="store_true", help="Chay bo kiem thu tu dong")
    parser.add_argument("--restart", action="store_true", help="Khoi dong lai app.py moi")
    parser.add_argument("--verbose", action="store_true", help="In chi tiet debug")
    args = parser.parse_args()

    if args.kill:
        killed = kill_running_app_instances()
        if args.verbose and killed:
            for pid, cmd in killed:
                print(f"    -> Da tat PID {pid}: {cmd[:80]}...")
        print("[*] Kiem tra va dong cac tien trinh cu...  [OK]")

    if args.clear:
        cleared = clear_all_caches()
        if args.verbose:
            print(f"    => Da don dep {len(cleared)} file/thu muc cache.")
        print("[*] Don dep bo nho dem bytecode cache...   [OK]")

    if args.test:
        print("[*] Chay bo kiem thu tu dong (Test Suite)...")
        passed = run_tests()
        if not passed:
            print("    [!] Canh bao: Mot so bai test khong dat!")
            return
        else:
            print("    => Tat ca bai test deu DAT.")

    if args.restart:
        time.sleep(0.5)
        start_app_detached()
        print("[*] Khoi chay ung dung Camera Vision...    [DANG CHAY]")

if __name__ == "__main__":
    main()
