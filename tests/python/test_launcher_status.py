"""Trang thai thanh phan tren Launcher: DANG CHAY / DANG KET NOI / KHOI TAO / MAT KET NOI / DA TAT."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "launcher"))
import sepcs_launcher as L  # noqa: E402


class ComponentStateTest(unittest.TestCase):
    def test_off_when_never_started(self):
        self.assertEqual(L.component_state(False, False, False, False, None), L.STATE_OFF)

    def test_init_while_process_starting(self):
        self.assertEqual(L.component_state(True, False, False, False, 3.0), L.STATE_INIT)
        self.assertEqual(L.component_state(True, False, False, False, None), L.STATE_INIT)

    def test_lost_when_startup_too_long(self):
        self.assertEqual(L.component_state(True, False, False, False, L.STARTUP_GRACE_S + 1), L.STATE_LOST)

    def test_connecting_when_healthy_without_link(self):
        self.assertEqual(L.component_state(True, True, False, False, None, 5.0), L.STATE_CONNECTING)
        self.assertEqual(L.component_state(True, True, False, True, None, 5.0), L.STATE_CONNECTING)

    def test_lost_when_link_drops_too_long_after_running(self):
        self.assertEqual(L.component_state(True, True, False, True, None, L.LINK_GRACE_S + 1), L.STATE_LOST)

    def test_running(self):
        self.assertEqual(L.component_state(True, True, True, False, None), L.STATE_RUNNING)

    def test_lost_after_running(self):
        self.assertEqual(L.component_state(True, False, False, True, 1.0), L.STATE_LOST)
        self.assertEqual(L.component_state(False, False, False, True, None), L.STATE_LOST)

    def test_every_state_has_colors(self):
        for st in (L.STATE_RUNNING, L.STATE_CONNECTING, L.STATE_INIT, L.STATE_LOST, L.STATE_OFF):
            self.assertIn(st, L.STATE_COLORS)


class OverallStateTest(unittest.TestCase):
    R, C, I, X, O = L.STATE_RUNNING, L.STATE_CONNECTING, L.STATE_INIT, L.STATE_LOST, L.STATE_OFF

    def test_priority(self):
        self.assertEqual(L.overall_state([self.R] * 4, flashing=True)[0], "ĐANG NẠP ESP32...")
        self.assertEqual(L.overall_state([self.R] * 4, starting=True)[0], "ĐANG KHỞI ĐỘNG...")
        self.assertEqual(L.overall_state([self.R] * 4), ("HỆ THỐNG OK", self.R))
        self.assertEqual(L.overall_state([self.R, self.X, self.R, self.R])[1], self.X)
        self.assertEqual(L.overall_state([self.O] * 4), ("ĐÃ TẮT", self.O))
        self.assertEqual(L.overall_state([self.R, self.I, self.C, self.R])[1], self.C)
        self.assertEqual(L.overall_state([self.R, self.O, self.R, self.R]), ("CHẠY 1 PHẦN", self.C))


if __name__ == "__main__":
    unittest.main()
