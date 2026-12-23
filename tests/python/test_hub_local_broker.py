"""Hub ket noi broker Mosquitto noi bo (TCP 1883, khong TLS) - 22/12/2026."""
import pathlib
import socket
import sys
import threading
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "cloud_hub"))
import sepcs_cloud_hub as H  # noqa: E402


class MqttUseTlsTest(unittest.TestCase):
    def test_flag_wins(self):
        self.assertFalse(H.mqtt_use_tls(8883, "0"))
        self.assertFalse(H.mqtt_use_tls(8883, "false"))
        self.assertTrue(H.mqtt_use_tls(1883, "1"))

    def test_port_default(self):
        self.assertFalse(H.mqtt_use_tls(1883, ""))
        self.assertTrue(H.mqtt_use_tls(8883, ""))


class PlainConnectTest(unittest.TestCase):
    def test_connect_without_tls_gets_connack(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        got = {}

        def broker():
            c, _ = srv.accept()
            got["first"] = c.recv(1)  # 0x10 = CONNECT (khong phai TLS ClientHello 0x16)
            c.recv(4096)
            c.sendall(b"\x20\x02\x00\x00")  # CONNACK rc=0
            c.recv(16)
            c.close()

        t = threading.Thread(target=broker, daemon=True)
        t.start()
        cli = H.TlsMqttClient(host="127.0.0.1", port=port, username="u", password="p",
                              client_id="test", use_tls=False)
        try:
            self.assertTrue(cli._connect_once())
        finally:
            try:
                cli._sock.close()
            except Exception:
                pass
            srv.close()
        t.join(2)
        self.assertEqual(got.get("first"), b"\x10")


if __name__ == "__main__":
    unittest.main()
