"""Test bo cong cu cau hinh Wi-Fi (scripts/wifi_config_tool.py) - chi dung file tam, khong dong vao Secrets.h that."""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("wifi_config_tool", ROOT / "scripts" / "wifi_config_tool.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)

SECRETS = '''#define SEPCS_SECRET_WIFI_SSID "Nha"
#define SEPCS_SECRET_WIFI_PASS "matkhau1"
#define SEPCS_SECRET_WIFI_ALT_SSID "iotnhom5"
#define SEPCS_SECRET_WIFI_ALT_PASS "12345678"
#define SEPCS_SECRET_WIFI_THIRD_SSID "UET-Wifi-T3 2.4Ghz"
#define SEPCS_SECRET_WIFI_THIRD_PASS ""
#define SEPCS_SECRET_MQTT_PASS "mqtt-bi-mat"
#define SEPCS_SECRET_WIFI_FOURTH_SSID "UET-Wifi-T4 2.4Ghz"   // Mang MO
#define SEPCS_SECRET_WIFI_FOURTH_PASS ""
#define SEPCS_SECRET_WIFI_HOTSPOT_SSID "ShirokoKien"
#define SEPCS_SECRET_WIFI_HOTSPOT_PASS "hs-pass-10"
'''


@pytest.fixture
def fake_project(tmp_path, monkeypatch):
    boards = {}
    for name, sketch, binname in (("ESP32", "esp32/esp_slave", "esp_slave.ino.bin"), ("ESP8266", "esp8266/esp_master", "esp_master.ino.bin")):
        d = tmp_path / "firmware" / sketch
        d.mkdir(parents=True)
        (d / "Secrets.h").write_text(SECRETS, encoding="utf-8")
        (d / f"{Path(sketch).name}.ino").write_text("void setup(){}\nvoid loop(){}\n", encoding="utf-8")
        b = tmp_path / "firmware" / "build" / name.lower() / binname
        b.parent.mkdir(parents=True)
        b.write_bytes(b"\0")
        boards[name] = {"sketch": d, "bin": b}
    monkeypatch.setattr(W, "ROOT", tmp_path)
    monkeypatch.setattr(W, "BOARDS", boards)
    monkeypatch.setattr(W, "SOURCE_FILE", tmp_path / "firmware" / "wifi_profiles.local.json")
    monkeypatch.setattr(W, "CAMERA_CFG", tmp_path / "cam.json")
    monkeypatch.setattr(W, "CAMERA_LOCAL_CFG", tmp_path / "cam.local.json")
    (tmp_path / "cam.json").write_text(json.dumps({"active_ip_profile": "Hotspot", "camera_ip": "192.168.137.48",
                                                   "ip_presets": {"Hotspot": "192.168.137.48"}}), encoding="utf-8")
    now = time.time() + 5
    for b in boards.values():
        os.utime(b["bin"], (now, now))   # ban dung moi hon ma nguon
    return tmp_path, boards


HS_OK = {"available": True, "ssid": "ShirokoKien", "password": "hs-pass-10", "band": "TwoPointFourGigahertz",
         "state": "On", "clients": 2, "share_from": "Nha"}
HUB_OFF = {"running": False}


def test_read_and_map_five_slots(fake_project):
    _, boards = fake_project
    profs = W.profiles_from_secrets(W.read_secrets(boards["ESP32"]["sketch"] / "Secrets.h"))
    assert [p["ssid"] for p in profs] == ["Nha", "iotnhom5", "UET-Wifi-T3 2.4Ghz", "UET-Wifi-T4 2.4Ghz", "ShirokoKien"]
    assert W.public_profile(profs[2])["mat_khau"] == "mạng mở"
    assert W.public_profile(profs[4])["mat_khau"] == "có (10 ký tự)"
    assert "password" not in W.public_profile(profs[4])


def test_write_keeps_other_keys_and_comments_and_is_idempotent(fake_project):
    _, boards = fake_project
    p = boards["ESP32"]["sketch"] / "Secrets.h"
    mtime = p.stat().st_mtime_ns
    assert W.write_secrets(p, {"SEPCS_SECRET_WIFI_HOTSPOT_SSID": "ShirokoKien"}) == []
    assert p.stat().st_mtime_ns == mtime, "khong doi thi khong ghi file"
    changed = W.write_secrets(p, {"SEPCS_SECRET_WIFI_FOURTH_SSID": 'T4 "moi"', "SEPCS_SECRET_WIFI_NEW": "x"})
    assert changed == ["SEPCS_SECRET_WIFI_FOURTH_SSID", "SEPCS_SECRET_WIFI_NEW"]
    txt = p.read_text(encoding="utf-8")
    assert 'SEPCS_SECRET_MQTT_PASS "mqtt-bi-mat"' in txt
    assert '// Mang MO' in txt
    assert W.read_secrets(p)["SEPCS_SECRET_WIFI_FOURTH_SSID"] == 'T4 "moi"'


def test_check_ok_then_detects_mismatches(fake_project):
    tmp, boards = fake_project
    state = W.collect(hotspot=HS_OK, hub=HUB_OFF)
    assert W.find_issues(state) == []
    # 2 board lech + hotspot doi ten + ban dung cu
    W.write_secrets(boards["ESP8266"]["sketch"] / "Secrets.h", {"SEPCS_SECRET_WIFI_ALT_PASS": "khac"})
    os.utime(boards["ESP8266"]["bin"], (1, 1))   # ban dung ESP8266 cu hon Secrets.h vua sua
    issues = W.find_issues(W.collect(hotspot=dict(HS_OK, ssid="TenMoi"), hub=HUB_OFF))
    text = "\n".join(issues)
    assert "Ô 1" in text and "KHÁC" in text
    assert "TenMoi" in text
    assert "ESP8266: bản dựng cũ" in text


def test_init_apply_from_hotspot_updates_both_boards(fake_project, monkeypatch, capsys):
    tmp, boards = fake_project
    monkeypatch.setattr(W, "read_windows_hotspot", lambda: dict(HS_OK, ssid="HotspotMoi", password="newpass99"))
    assert W.main(["init"]) == 0
    src = json.loads((tmp / "firmware" / "wifi_profiles.local.json").read_text(encoding="utf-8"))
    assert src["profiles"][4]["ssid"] == "ShirokoKien"
    assert W.main(["apply", "--from-hotspot"]) == 0
    for b in boards.values():
        sec = W.read_secrets(b["sketch"] / "Secrets.h")
        assert sec["SEPCS_SECRET_WIFI_HOTSPOT_SSID"] == "HotspotMoi"
        assert sec["SEPCS_SECRET_WIFI_HOTSPOT_PASS"] == "newpass99"
        assert sec["SEPCS_SECRET_MQTT_PASS"] == "mqtt-bi-mat"
    out = capsys.readouterr().out
    assert "newpass99" not in out, "khong in mat khau"


def test_report_export_has_no_passwords(fake_project, tmp_path):
    state = W.collect(hotspot=HS_OK, hub={"running": True, "esp32_lan_ip": "192.168.137.62", "esp8266_ip": "",
                                          "espFresh": True, "cameraFresh": True, "emqx": True})
    files = W.export_report(state, W.find_issues(state), tmp_path / "out")
    assert {f.name for f in files} == {"wifi_config_report.md", "wifi_config_report.json", "wifi_profiles_public.csv"}
    blob = "".join(f.read_text(encoding="utf-8-sig") for f in files)
    for secret in ("matkhau1", "12345678", "hs-pass-10", "mqtt-bi-mat"):
        assert secret not in blob
    assert "ShirokoKien" in blob and "192.168.137.62" in blob
    assert (tmp_path / "out" / "wifi_profiles_public.csv").read_bytes().startswith(b"\xef\xbb\xbf")


def test_hotspot_reader_handles_non_windows_and_bad_output(monkeypatch):
    monkeypatch.setattr(W.sys, "platform", "linux")
    assert W.read_windows_hotspot() == {"available": False}
    monkeypatch.setattr(W.sys, "platform", "win32")

    class R:
        stdout = 'noise\n{"available":true,"ssid":"S","password":"p","band":"TwoPointFourGigahertz"}'
    monkeypatch.setattr(W.subprocess, "run", lambda *a, **k: R())
    assert W.read_windows_hotspot()["ssid"] == "S"
    monkeypatch.setattr(W.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    assert W.read_windows_hotspot() == {"available": False}


def test_read_hub_running_and_stopped():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"espFresh": True, "cameraFresh": False, "emqxConnected": True,
                               "edgeHandshake": {"espLanIp": "192.168.137.62"},
                               "esp8266Master": {"masterIp": "192.168.137.70"}}).encode()
            self.send_response(200); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    hub = W.read_hub(f"http://127.0.0.1:{srv.server_port}/api/hub/health")
    srv.server_close()
    assert hub == {"running": True, "esp32_lan_ip": "192.168.137.62", "esp8266_ip": "192.168.137.70",
                   "espFresh": True, "cameraFresh": False, "emqx": True}
    assert W.read_hub("http://127.0.0.1:9/khong-co") == {"running": False}


def test_more_issue_kinds_and_report_branches(fake_project):
    tmp, boards = fake_project
    boards["ESP32"]["bin"].unlink()
    (tmp / "cam.json").write_text(json.dumps({"ip_presets": {"Hotspot": "192.168.1.5"}}), encoding="utf-8")
    W.write_secrets(boards["ESP32"]["sketch"] / "Secrets.h", {"SEPCS_SECRET_WIFI_HOTSPOT_PASS": "khac"})
    W.write_secrets(boards["ESP8266"]["sketch"] / "Secrets.h", {"SEPCS_SECRET_WIFI_HOTSPOT_PASS": "khac"})
    state = W.collect(hotspot=dict(HS_OK, band="FiveGigahertz"), hub=HUB_OFF)
    text = "\n".join(W.find_issues(state))
    assert "mật khẩu ≠ firmware" in text
    assert "FiveGigahertz" in text
    assert "ESP32: chưa có bản dựng" in text
    assert "192.168.1.5" in text
    md = W.render_report(dict(state, hotspot={"available": False}), [])
    assert "Không đọc được" in md and "Hub không chạy" in md and "Không có." in md
    for b in boards.values():
        W.write_secrets(b["sketch"] / "Secrets.h", {"SEPCS_SECRET_WIFI_HOTSPOT_SSID": ""})
    assert "Ô hotspot (4) đang trống" in "\n".join(W.find_issues(W.collect(hotspot={"available": False}, hub=HUB_OFF)))


def test_cli_commands(fake_project, monkeypatch, capsys):
    tmp, boards = fake_project
    monkeypatch.setattr(W, "read_windows_hotspot", lambda: dict(HS_OK))
    monkeypatch.setattr(W, "read_hub", lambda *a, **k: dict(HUB_OFF))
    assert W.main(["apply"]) == 2                       # chua init
    assert W.main(["init"]) == 0
    assert W.main(["init"]) == 0                        # da co -> giu nguyen
    assert W.main(["init", "--force"]) == 0
    assert W.main(["apply"]) == 0
    assert W.main(["check"]) == 0
    assert W.main(["report"]) == 0
    assert W.main(["report", "--out", str(tmp / "rep")]) == 0
    assert (tmp / "rep" / "wifi_config_report.md").is_file()
    monkeypatch.setattr(W, "read_windows_hotspot", lambda: {"available": False})
    assert W.main(["apply", "--from-hotspot"]) == 2
    W.write_secrets(boards["ESP8266"]["sketch"] / "Secrets.h", {"SEPCS_SECRET_WIFI_SSID": "lech"})
    assert W.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "hs-pass-10" not in out and "matkhau1" not in out


def _fake_compiler(calls, ok=True):
    def comp(name):
        calls.append(name)
        return {"ok": ok, "msg": "Sketch uses 1 bytes" if ok else "error: x"}
    return comp


def test_sync_hotspot_unchanged_does_nothing(fake_project):
    calls, logs = [], []
    r = W.sync_hotspot(hotspot=dict(HS_OK), compiler=_fake_compiler(calls), log=logs.append)
    assert r["status"] == "unchanged" and calls == []
    assert "khớp firmware" in logs[-1]


def test_sync_hotspot_changed_updates_both_and_compiles(fake_project):
    tmp, boards = fake_project
    calls, logs = [], []
    r = W.sync_hotspot(hotspot=dict(HS_OK, ssid="HotspotMoi", password="pw-moi-123"),
                       compiler=_fake_compiler(calls), log=logs.append)
    assert r["status"] == "updated_built"
    assert sorted(calls) == ["ESP32", "ESP8266"]
    for b in boards.values():
        sec = W.read_secrets(b["sketch"] / "Secrets.h")
        assert (sec["SEPCS_SECRET_WIFI_HOTSPOT_SSID"], sec["SEPCS_SECRET_WIFI_HOTSPOT_PASS"]) == ("HotspotMoi", "pw-moi-123")
        assert sec["SEPCS_SECRET_WIFI_SSID"] == "Nha"
    src = json.loads((tmp / "firmware" / "wifi_profiles.local.json").read_text(encoding="utf-8"))
    assert src["profiles"][4]["ssid"] == "HotspotMoi"
    text = "\n".join(logs)
    assert "'ShirokoKien' -> 'HotspotMoi'" in text and "đổi cả mật khẩu" in text and "flash_boards.ps1" in text
    assert "pw-moi-123" not in text


def test_sync_hotspot_other_paths(fake_project):
    tmp, boards = fake_project
    logs = []
    assert W.sync_hotspot(hotspot={"available": False}, log=logs.append)["status"] == "no_hotspot"
    r = W.sync_hotspot(hotspot=dict(HS_OK, ssid="X"), compile_fw=False, log=logs.append)
    assert r["status"] == "needs_compile"
    for b in boards.values():
        os.utime(b["bin"], (1, 1))   # Secrets.h vua sua -> ban dung that su cu hon
    calls = []
    r = W.sync_hotspot(hotspot=dict(HS_OK, ssid="X"), compiler=_fake_compiler(calls, ok=False), log=logs.append)
    assert r["status"] == "compile_failed" and "LỖI" in logs[-1]
    # da khop nhung ban dung cu (lan truoc bien dich do dang) -> van bien dich lai
    os.utime(boards["ESP32"]["bin"], (1, 1))
    os.utime(boards["ESP8266"]["bin"], (time.time() + 60, time.time() + 60))
    calls = []
    r = W.sync_hotspot(hotspot=dict(HS_OK, ssid="X"), compiler=_fake_compiler(calls), log=logs.append)
    assert r["status"] == "built" and calls == ["ESP32"]


def test_compile_board_runner_paths(fake_project, monkeypatch):
    class R:
        def __init__(self, code, out):
            self.returncode, self.stdout, self.stderr = code, out, ""
    seen = {}

    def ok_runner(cmd, **kw):
        seen["cmd"] = cmd
        return R(0, "x\nSketch uses 1171319 bytes (89%)\n")
    r = W.compile_board("ESP32", cli="arduino-cli", runner=ok_runner)
    assert r == {"ok": True, "msg": "Sketch uses 1171319 bytes (89%)"}
    assert "esp32:esp32:esp32" in seen["cmd"] and seen["cmd"][-1].endswith("esp_slave")
    assert W.compile_board("ESP8266", cli="c", runner=lambda c, **k: R(1, "a\nfoo.ino:3: error: oops\n"))["msg"] == "foo.ino:3: error: oops"
    assert W.compile_board("ESP8266", cli="c", runner=lambda c, **k: R(2, ""))["msg"] == "mã lỗi 2"
    assert "lỗi chạy" in W.compile_board("ESP32", cli="c", runner=lambda c, **k: (_ for _ in ()).throw(OSError("x")))["msg"]
    monkeypatch.setattr(W, "find_arduino_cli", lambda: None)
    assert W.compile_board("ESP32")["ok"] is False
    monkeypatch.setenv("LOCALAPPDATA", str(fake_project[0]))
    cli = fake_project[0] / "Programs" / "Arduino IDE" / "resources" / "app" / "lib" / "backend" / "resources" / "arduino-cli.exe"
    cli.parent.mkdir(parents=True); cli.write_bytes(b"")
    monkeypatch.undo()
    monkeypatch.setenv("LOCALAPPDATA", str(fake_project[0]))
    assert W.find_arduino_cli() == str(cli)


def test_cli_sync_hotspot(fake_project, monkeypatch):
    monkeypatch.setattr(W, "read_windows_hotspot", lambda: dict(HS_OK, ssid="Y"))
    monkeypatch.setattr(W, "compile_board", lambda name: {"ok": False, "msg": "x"})
    monkeypatch.setattr(W, "sync_hotspot", lambda compile_fw=True: {"status": "compile_failed"})
    assert W.main(["sync-hotspot"]) == 1
    monkeypatch.setattr(W, "sync_hotspot", lambda compile_fw=True: {"status": "needs_compile"})
    assert W.main(["sync-hotspot", "--no-compile"]) == 0


def test_validate_profiles_rules():
    ok = [{"slot": 0, "label": "nha", "ssid": "Nha", "password": "12345678"},
          {"slot": 2, "label": "T3", "ssid": "UET", "password": ""}]
    assert W.validate_profiles(ok) == []
    errs = "\n".join(W.validate_profiles([
        {"slot": 0, "label": "a", "ssid": "", "password": ""}]))
    assert "ít nhất 1 mạng" in errs
    errs = "\n".join(W.validate_profiles([
        {"slot": 0, "label": "a", "ssid": "X" * 33, "password": "123"},
        {"slot": 1, "label": "b", "ssid": "", "password": "abcdefgh"},
        {"slot": 2, "label": "c", "ssid": "ok\n", "password": ""}]))
    assert "quá 32 byte" in errs and "8–63" in errs and "chưa có tên mạng" in errs and "xuống dòng" in errs


def test_form_load_save_roundtrip(fake_project, monkeypatch, capsys):
    tmp, boards = fake_project
    profs = W.load_profiles()                     # chua co file nguon -> lay tu Secrets.h
    assert [p["ssid"] for p in profs][4] == "ShirokoKien"
    profs[1]["ssid"], profs[1]["password"] = "MangMoi", "matkhau99"
    res = W.save_profiles(profs)
    assert res["ok"] and "SEPCS_SECRET_WIFI_ALT_SSID" in res["changed"]["ESP32"]
    assert W.load_profiles()[1]["ssid"] == "MangMoi"      # doc lai tu file nguon
    for b in boards.values():
        sec = W.read_secrets(b["sketch"] / "Secrets.h")
        assert sec["SEPCS_SECRET_WIFI_ALT_PASS"] == "matkhau99" and sec["SEPCS_SECRET_MQTT_PASS"] == "mqtt-bi-mat"
    assert W.save_profiles(profs)["changed"] == {"ESP32": [], "ESP8266": []}   # luu lai khong doi
    bad = W.save_profiles([{"slot": 0, "ssid": "Nha", "password": "123"}])
    assert not bad["ok"] and bad["changed"] == {}
    # mat khau hotspot lay tu Windows (khong di qua form)
    profs[4]["password"], profs[4]["password_from_windows"] = "", True
    res = W.save_profiles(profs, hotspot=dict(HS_OK, password="pw-tu-windows"))
    assert res["ok"]
    assert W.read_secrets(boards["ESP8266"]["sketch"] / "Secrets.h")["SEPCS_SECRET_WIFI_HOTSPOT_PASS"] == "pw-tu-windows"
    assert not W.save_profiles(profs, hotspot={"available": False})["ok"]
    assert "pw-tu-windows" not in json.dumps(res)
    # file nguon hong -> quay ve Secrets.h
    (tmp / "firmware" / "wifi_profiles.local.json").write_text("{hong", encoding="utf-8")
    assert len(W.load_profiles()) == 5


def test_form_cli_commands(fake_project, monkeypatch, capsys):
    import io
    assert W.main(["form-load"]) == 0
    loaded = json.loads(capsys.readouterr().out)["profiles"]
    assert len(loaded) == 5
    monkeypatch.setattr(W.sys, "stdin", io.StringIO(json.dumps({"profiles": loaded})))
    assert W.main(["form-save"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and "hs-pass-10" not in json.dumps(out)
    monkeypatch.setattr(W.sys, "stdin", io.StringIO(json.dumps({"profiles": [{"slot": 0, "ssid": "", "password": ""}]})))
    assert W.main(["form-save"]) == 1
    capsys.readouterr()
    monkeypatch.setattr(W, "read_windows_hotspot", lambda: dict(HS_OK))
    assert W.main(["hotspot-info"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["ssid"] == "ShirokoKien" and "password" not in info
    monkeypatch.setattr(W, "read_windows_hotspot", lambda: {"available": False})
    assert W.main(["hotspot-info"]) == 1
