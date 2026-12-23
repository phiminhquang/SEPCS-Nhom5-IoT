"""Launcher tu dong bo hotspot Windows -> firmware khi khoi dong (chay nen, log [WIFI])."""
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "launcher"))
import sepcs_launcher as L  # noqa: E402


class _FakeProc:
    def __init__(self, lines):
        import io
        self.stdout = io.StringIO("".join(line + "\n" for line in lines))

    def wait(self, timeout=None):
        return 0


class _SyncThread:
    """Chay ngay trong test thay vi tao luong that."""
    def __init__(self, target=None, daemon=None):
        self._t = target

    def start(self):
        self._t()


class LauncherWifiSyncTest(unittest.TestCase):
    def _manager(self):
        m = L.SepcsProcessManager.__new__(L.SepcsProcessManager)
        m.python_exe = "python.exe"
        m.logs = []
        m.log = m.logs.append
        return m

    def test_runs_tool_in_background_and_logs_wifi_lines(self):
        m = self._manager()
        lines = ["[WIFI] Hotspot 'ShirokoKien' khớp firmware, bản dựng đã mới - không cần làm gì."]
        with mock.patch.object(L.sys, "platform", "win32"), \
             mock.patch.object(L.subprocess, "Popen", return_value=_FakeProc(lines)) as popen, \
             mock.patch.object(L.threading, "Thread", _SyncThread):
            m.sync_wifi_hotspot_async()
        cmd = popen.call_args[0][0]
        self.assertEqual(cmd[0], "python.exe")
        self.assertTrue(cmd[-2].endswith("wifi_config_tool.py"))
        self.assertEqual(cmd[-1], "sync-hotspot")
        self.assertEqual(m.logs, lines)
        self.assertFalse(m._wifi_sync_running)

    def test_error_is_logged_and_flag_reset(self):
        m = self._manager()
        with mock.patch.object(L.sys, "platform", "win32"), \
             mock.patch.object(L.subprocess, "Popen", side_effect=OSError("khong co python")), \
             mock.patch.object(L.threading, "Thread", _SyncThread):
            m.sync_wifi_hotspot_async()
        self.assertIn("[WIFI] Không chạy được đồng bộ hotspot", m.logs[0])
        self.assertFalse(m._wifi_sync_running)

    def test_skips_when_already_running_or_not_windows(self):
        m = self._manager()
        m._wifi_sync_running = True
        with mock.patch.object(L.sys, "platform", "win32"), mock.patch.object(L.subprocess, "Popen") as popen:
            m.sync_wifi_hotspot_async()
        popen.assert_not_called()
        m._wifi_sync_running = False
        with mock.patch.object(L.sys, "platform", "linux"), mock.patch.object(L.subprocess, "Popen") as popen:
            m.sync_wifi_hotspot_async()
        popen.assert_not_called()



class LauncherWifiFormHelpersTest(unittest.TestCase):
    def _fake_run(self, code, stdout):
        class R:
            returncode, stdout_ = code, stdout
        r = R(); r.stdout = stdout
        return r

    def test_form_helpers_parse_tool_output(self):
        profs = [{"slot": i, "ssid": f"S{i}", "password": ""} for i in range(5)]
        with mock.patch.object(L.subprocess, "run", return_value=self._fake_run(0, "noise\n" + L.json.dumps({"profiles": profs}))) as run:
            self.assertEqual(L.wifi_form_load("py"), profs)
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[-1], "form-load")
        self.assertTrue(cmd[-2].endswith("wifi_config_tool.py"))
        with mock.patch.object(L.subprocess, "run", return_value=self._fake_run(0, "{}")):
            self.assertEqual(len(L.wifi_form_load("py")), 5)                     # loi -> 5 o trong
        with mock.patch.object(L.subprocess, "run", return_value=self._fake_run(0, '{"ok": true, "errors": [], "changed": {}}')) as run:
            self.assertTrue(L.wifi_form_save("py", profs)["ok"])
        self.assertIn('"S1"', run.call_args.kwargs["input"])
        with mock.patch.object(L.subprocess, "run", return_value=self._fake_run(1, "Traceback")):
            self.assertFalse(L.wifi_form_save("py", profs)["ok"])
        with mock.patch.object(L.subprocess, "run", return_value=self._fake_run(0, '{"available": true, "ssid": "H"}')):
            self.assertEqual(L.wifi_hotspot_info("py")["ssid"], "H")
        with mock.patch.object(L.subprocess, "run", return_value=self._fake_run(1, "")):
            self.assertEqual(L.wifi_hotspot_info("py"), {"available": False})
        with mock.patch.object(L.subprocess, "run", return_value=self._fake_run(1, "✗ Ô 1 lệch\n✗ bản dựng cũ\n")):
            self.assertEqual(L.wifi_check("py"), (False, ["✗ Ô 1 lệch", "✗ bản dựng cũ"]))
        with mock.patch.object(L.subprocess, "run", side_effect=OSError("x")):
            self.assertIn("Không chạy được", L.wifi_form_save("py", profs)["errors"][0])
        self.assertEqual(L._last_json("{hong"), {})


if __name__ == "__main__":
    unittest.main()


class BoardWifiLabelTest(unittest.TestCase):
    """Nhan Wi-Fi tren Control Center phai theo mang THUC TE, khong lay o 0 (mang nha)."""
    CFG = {"WIFI_SSID": "Mang Nha", "WIFI_HOTSPOT_SSID": "ShirokoKien"}

    def test_esp_ip_hotspot_subnet(self):
        self.assertEqual(L.board_wifi_label(self.CFG, None, "192.168.137.174"), "Wi-Fi hotspot 'ShirokoKien'")

    def test_esp_ip_other_lan(self):
        self.assertEqual(L.board_wifi_label(self.CFG, None, "10.11.71.114"), "Wi-Fi LAN 10.11.71.x")

    def test_hotspot_on_matches_firmware(self):
        hs = {"state": "On", "ssid": "ShirokoKien"}
        self.assertEqual(L.board_wifi_label(self.CFG, hs), "Wi-Fi hotspot 'ShirokoKien' (ưu tiên)")

    def test_hotspot_on_mismatch(self):
        hs = {"state": "On", "ssid": "Khac"}
        self.assertIn("cần đồng bộ", L.board_wifi_label(self.CFG, hs))

    def test_no_hotspot_never_shows_slot0(self):
        txt = L.board_wifi_label(self.CFG, {"state": "Off", "ssid": "ShirokoKien"})
        self.assertNotIn("Mang Nha", txt)
        self.assertIn("mạnh nhất", txt)
