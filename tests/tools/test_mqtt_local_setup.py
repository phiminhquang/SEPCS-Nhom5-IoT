"""scripts/mqtt_local_setup.py + launcher broker helpers (22/12/2026)."""
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "launcher"))
import mqtt_local_setup as M  # noqa: E402
import sepcs_launcher as L  # noqa: E402


class EnvUpdateTest(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())

    def test_backup_cloud_values_once(self):
        f = self.dir / ".env"
        f.write_text("A=1\nMQTT_HOST=cloud.example.com\nMQTT_PASS=old\n", encoding="utf-8")
        self.assertTrue(M.update_env(f, {"MQTT_HOST": "127.0.0.1", "MQTT_PASS": "new", "MQTT_TLS": "false"}))
        text = f.read_text(encoding="utf-8")
        self.assertIn("# CLOUD_BACKUP MQTT_HOST=cloud.example.com", text)
        self.assertIn("MQTT_HOST=127.0.0.1", text)
        self.assertIn("MQTT_TLS=false", text)
        self.assertIn("A=1", text)
        # lan 2: khong doi, khong sao luu chong
        self.assertFalse(M.update_env(f, {"MQTT_HOST": "127.0.0.1", "MQTT_PASS": "new", "MQTT_TLS": "false"}))
        self.assertEqual(f.read_text(encoding="utf-8").count("CLOUD_BACKUP MQTT_HOST"), 1)
        self.assertEqual(M.read_env(f)["MQTT_PASS"], "new")

    def test_secret_define(self):
        f = self.dir / "Secrets.h"
        f.write_text('#pragma once\n#define SEPCS_SECRET_MQTT_PASS "old"\n', encoding="utf-8")
        self.assertTrue(M.update_secret_define(f, "SEPCS_SECRET_MQTT_PASS", 'a"b'))
        self.assertIn('#define SEPCS_SECRET_MQTT_PASS "a\\"b"', f.read_text(encoding="utf-8"))
        self.assertFalse(M.update_secret_define(f, "SEPCS_SECRET_MQTT_PASS", 'a"b'))
        g = self.dir / "S2.h"
        g.write_text("#pragma once\n", encoding="utf-8")
        self.assertTrue(M.update_secret_define(g, "SEPCS_SECRET_MQTT_PASS", "x"))
        self.assertIn('#define SEPCS_SECRET_MQTT_PASS "x"', g.read_text(encoding="utf-8"))

    def test_gen_password_strength(self):
        pw = M.gen_password()
        self.assertEqual(len(pw), 24)
        self.assertTrue(any(c.isupper() for c in pw) and any(c.islower() for c in pw) and any(c.isdigit() for c in pw))

    def test_write_passwd_missing_tool(self):
        ok, msg = M.write_passwd("x", mosquitto_dir=self.dir, dest=self.dir / "passwd")
        self.assertFalse(ok)
        self.assertIn("Khong thay", msg)

    def test_apply_and_status_without_leaking_password(self):
        hub, web, esp = self.dir / "hub.env", self.dir / "web.env", self.dir / "Secrets.h"
        hub.write_text("EMQX_HOST=cloud\nEMQX_PASS=old\n", encoding="utf-8")
        web.write_text("MQTT_HOST=cloud\n", encoding="utf-8")
        esp.write_text('#define SEPCS_SECRET_MQTT_PASS "old"\n', encoding="utf-8")
        with mock.patch.multiple(M, HUB_ENV=hub, WEB_ENV=web, ESP8266_SECRETS=esp, PASSWD_FILE=self.dir / "passwd", ROOT=self.dir), \
                mock.patch.object(M, "write_passwd", return_value=(True, "OK")):
            res = M.apply()
            pw = M.read_env(hub)["EMQX_PASS"]
            self.assertTrue(res["ok"])
            self.assertNotIn(pw, str(res))
            self.assertEqual(M.read_env(web)["MQTT_PASS"], pw)
            st = M.status()
            self.assertTrue(st["passwords_match"])
            self.assertNotIn(pw, str(st))
            # chay lai giu nguyen mat khau
            M.apply()
            self.assertEqual(M.read_env(hub)["EMQX_PASS"], pw)


class LauncherBrokerHelpersTest(unittest.TestCase):
    def test_hub_uses_local_broker(self):
        d = pathlib.Path(tempfile.mkdtemp())
        f = d / ".env.local"
        f.write_text("EMQX_HOST=127.0.0.1\n", encoding="utf-8")
        self.assertTrue(L.hub_uses_local_broker(f))
        f.write_text('EMQX_HOST="m1.emqxsl.com"\n', encoding="utf-8")
        self.assertFalse(L.hub_uses_local_broker(f))
        self.assertFalse(L.hub_uses_local_broker(d / "missing"))

    def test_tcp_port_open_closed_port(self):
        self.assertFalse(L.tcp_port_open(1, timeout=0.2))


if __name__ == "__main__":
    unittest.main()
