#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kiểm thử tự động toàn diện cho Mô-đun Nhận diện Xe Tự Do & Điều khiển Barie Tự động 2 Chiều."""

import json
import sys
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BASE_DIR.parent
sys.path.insert(0, str(BASE_DIR))
sys.path.insert(0, str(PROJECT_DIR / "cloud_hub"))

from core.barrier_detector import BarrierAutoController
from core.car_detector import EVCarDetector
from core.web_bridge import build_camera_payload, _payload_signature
from sepcs_cloud_hub import SepcsFusionHub


class _DummyMqtt:
    def __init__(self) -> None:
        self.connected = True
        self.published: List[Tuple[str, Any]] = []

    def publish(self, topic: str, payload: Any, qos: int = 0, retain: bool = False) -> bool:
        self.published.append((topic, payload))
        return True


class TestTwoWayBarrierAutoControl(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        bench_dir = BASE_DIR.parent / "output" / "benchmark_data"
        gt = json.loads((bench_dir / "ground_truth_formex.json").read_text(encoding="utf-8"))
        cls.empty_img = cv2.imread(str(bench_dir / gt["empty_frame"]))
        cls.cars_img = cv2.imread(str(bench_dir / gt["cars_frame"]))
        assert cls.empty_img is not None and cls.cars_img is not None

        cls.slots_empty = {k: [[int(p[0]), int(p[1])] for p in v] for k, v in gt["empty_slots"].items()}
        cls.slots_cars = {k: [[int(p[0]), int(p[1])] for p in v] for k, v in gt["cars_slots"].items()}
        cls.ev_pts = {k: [[int(p[0]), int(p[1])] for p in v] for k, v in gt["empty_ev_chargers"].items()}
        cls.car_detector = EVCarDetector()

        pts1 = np.array(cls.slots_cars["Slot 1"], dtype=np.int32)
        bx, by, bw, bh = cv2.boundingRect(pts1)
        cls.real_car_patch = cls.cars_img[by + 30:by + bh - 45, bx + 65:bx + bw - 65].copy()
        cls.real_car_horiz = cv2.rotate(cls.real_car_patch, cv2.ROTATE_90_CLOCKWISE)

    def _make_controller(self, p1=None, p2=None, flip_side: bool = False) -> BarrierAutoController:
        return BarrierAutoController(
            car_detector=self.car_detector,
            config={
                "enabled": True,
                "p1": p1 or [700, 100],
                "p2": p2 or [700, 300],
                "flip_side": flip_side,
                "before_depth_px": 290,
                "after_depth_px": 290,
                "under_half_width_px": 45,
                "close_delay_sec": 0.6,
                "empty_close_delay_sec": 1.0,
                "max_slots": 4,
            },
            confirm_frames=2,
        )

    def _paste_car_at(self, base_img: np.ndarray, cx: int, cy: int) -> np.ndarray:
        frame = base_img.copy()
        ch, cw = self.real_car_horiz.shape[:2]
        x1 = max(0, cx - cw // 2)
        y1 = max(0, cy - ch // 2)
        x2 = min(frame.shape[1], x1 + cw)
        y2 = min(frame.shape[0], y1 + ch)
        frame[y1:y2, x1:x2] = self.real_car_horiz[:y2 - y1, :x2 - x1]
        return frame

    def test_01_real_images_clutter_and_parked_cars_zero_false_open(self):
        """Ảnh 1080p thực tế (súng keo, bàn gỗ, cánh tay, 4 xe đã đỗ trong ô) KHÔNG kích hoạt mở Barie giả."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 10.0
        for img, sl in ((self.empty_img, self.slots_empty), (self.cars_img, self.slots_cars)):
            for _ in range(4):
                t += 0.05
                out = ctrl.update(img, sl, self.ev_pts, occupied_slots_count=0, now=t)
                self.assertEqual(out["gateCommand"], "CLOSED")
                self.assertEqual(len(out["cars"]), 0, f"Không được báo nhầm xe từ vật thể thừa/xe trong ô: {out['cars']}")

    def test_02_entry_passage_opens_holds_under_and_auto_closes_without_reopen(self):
        """Chiều VÀO (BEFORE -> UNDER -> AFTER): tự MỞ, giữ MỞ dưới cần, qua hẳn AFTER thì tự ĐÓNG không mở ngược."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 20.0

        for _ in range(3):
            t += 0.05
            f = self._paste_car_at(self.empty_img, 490, 200)
            out = ctrl.update(f, self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t)
        self.assertEqual(out["carZone"], "BEFORE_BARRIER")
        self.assertEqual(out["gateCommand"], "OPEN")
        self.assertEqual(out["statusCode"], "OPEN_ENTRY")
        self.assertEqual(out["direction"], "ENTRY")

        for x_pos in (640, 700, 760):
            t += 0.05
            f = self._paste_car_at(self.empty_img, x_pos, 200)
            out = ctrl.update(f, self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t)
            self.assertEqual(out["carZone"], "UNDER_BARRIER")
            self.assertEqual(out["gateCommand"], "OPEN")
            self.assertEqual(out["statusCode"], "HOLD_UNDER_BARRIER")

        f_after = self._paste_car_at(self.empty_img, 910, 200)
        for _ in range(4):
            t += 0.05
            out = ctrl.update(f_after, self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t)
        self.assertEqual(out["carZone"], "AFTER_BARRIER")
        self.assertTrue(out["cars"][0]["passed"], "Xe đi từ BEFORE sang AFTER phải được đánh dấu passed=True")
        self.assertEqual(out["statusCode"], "CLOSING_SOON")

        t += 0.65
        out = ctrl.update(f_after, self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t)
        self.assertEqual(out["gateCommand"], "CLOSED")
        self.assertEqual(out["statusCode"], "AUTO_CLOSED_PASSED")

    def test_03_lot_full_blocks_entry_but_still_allows_exit(self):
        """Khi bãi ĐẦY 4/4 ô: TỪ CHỐI mở xe chiều VÀO (BEFORE), nhưng VẪN TỰ ĐỘNG MỞ xe chiều RA (AFTER)."""
        ctrl_in = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 50.0
        for _ in range(3):
            t += 0.05
            f = self._paste_car_at(self.empty_img, 490, 200)
            out_in = ctrl_in.update(f, self.slots_empty, self.ev_pts, occupied_slots_count=4, now=t)
        self.assertEqual(out_in["carZone"], "BEFORE_BARRIER")
        self.assertEqual(out_in["gateCommand"], "CLOSED")
        self.assertTrue(out_in["lotFullDenied"])
        self.assertEqual(out_in["statusCode"], "LOT_FULL_DENIED")

        ctrl_out = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 80.0
        for _ in range(3):
            t += 0.05
            f = self._paste_car_at(self.empty_img, 910, 200)
            out_ex = ctrl_out.update(f, self.slots_empty, self.ev_pts, occupied_slots_count=4, now=t)
        self.assertEqual(out_ex["carZone"], "AFTER_BARRIER")
        self.assertEqual(out_ex["gateCommand"], "OPEN")
        self.assertFalse(out_ex["lotFullDenied"])
        self.assertEqual(out_ex["statusCode"], "OPEN_EXIT")
        self.assertEqual(out_ex["direction"], "EXIT")

        for x_step in (790, 700, 610):
            t += 0.05
            ctrl_out.update(self._paste_car_at(self.empty_img, x_step, 200), self.slots_empty, self.ev_pts, occupied_slots_count=4, now=t)
        f_out = self._paste_car_at(self.empty_img, 490, 200)
        t += 0.05
        out_ex = ctrl_out.update(f_out, self.slots_empty, self.ev_pts, occupied_slots_count=4, now=t)
        self.assertTrue(out_ex["cars"][0]["passed"])
        t += 0.70
        out_ex = ctrl_out.update(f_out, self.slots_empty, self.ev_pts, occupied_slots_count=4, now=t)
        self.assertEqual(out_ex["gateCommand"], "CLOSED")

    def test_03b_fault_locked_slots_count_as_full_for_entry_only(self):
        """O bi ESP32 KHOA (loi nhiet / HC-SR04 + Camera cung loi) tinh nhu o day: het o dung duoc -> chan VAO, van mo RA."""
        def run_entry(occ, locked, t0):
            ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
            t, out = t0, None
            for _ in range(3):
                t += 0.05
                f = self._paste_car_at(self.empty_img, 490, 200)
                out = ctrl.update(f, self.slots_empty, self.ev_pts,
                                  occupied_slots_count=occ, locked_slots_count=locked, now=t)
            return out

        out = run_entry(2, 2, 200.0)       # 2 co xe + 2 khoa = het o
        self.assertEqual(out["statusCode"], "LOT_FULL_DENIED")
        self.assertEqual(out["gateCommand"], "CLOSED")
        self.assertIn("KHOA", out["statusText"])

        out = run_entry(0, 4, 300.0)       # 4/4 o khoa -> chan xe vao bai
        self.assertEqual(out["statusCode"], "LOT_FULL_DENIED")
        self.assertEqual(out["gateCommand"], "CLOSED")

        out = run_entry(2, 1, 400.0)       # con 1 o dung duoc -> van mo
        self.assertEqual(out["statusCode"], "OPEN_ENTRY")
        self.assertEqual(out["gateCommand"], "OPEN")

        ctrl_out = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 500.0
        for _ in range(3):
            t += 0.05
            f = self._paste_car_at(self.empty_img, 910, 200)
            out_ex = ctrl_out.update(f, self.slots_empty, self.ev_pts,
                                     occupied_slots_count=0, locked_slots_count=4, now=t)
        self.assertEqual(out_ex["statusCode"], "OPEN_EXIT")   # 4/4 khoa van cho xe RA
        self.assertEqual(out_ex["gateCommand"], "OPEN")

    def test_04_flip_direction_and_p0_emergency_override(self):
        """Đảo chiều Trước/Sau hoạt động chuẩn & P0 PCCC luôn cưỡng bức MỞ thoát hiểm."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300], flip_side=False)
        ctrl.flip_barrier_direction()
        t = 120.0
        for _ in range(3):
            t += 0.05
            out = ctrl.update(self._paste_car_at(self.empty_img, 910, 200), self.slots_empty, self.ev_pts, occupied_slots_count=0, now=t)
        self.assertEqual(out["carZone"], "BEFORE_BARRIER")
        self.assertEqual(out["statusCode"], "OPEN_ENTRY")

        t += 0.05
        out_p0 = ctrl.update(self.empty_img, self.slots_empty, self.ev_pts, occupied_slots_count=4, pccc_alarm=True, now=t)
        self.assertEqual(out_p0["gateCommand"], "OPEN")
        self.assertEqual(out_p0["statusCode"], "EMERGENCY_OPEN")

    def test_05_web_bridge_and_cloud_hub_auto_gate_with_manual_override(self):
        """Kiểm tra đồng bộ Camera -> WebBridge -> SepcsFusionHub MQTT /control + bảo vệ lệnh điều khiển tay."""
        hub = SepcsFusionHub()
        hub.mqtt = _DummyMqtt()

        slots_dummy = {f"Slot {i}": {"occupied": False, "alignment": "NONE"} for i in range(1, 5)}
        b_open = {
            "enabled": True, "gateCommand": "OPEN", "statusCode": "OPEN_ENTRY",
            "statusText": "XE TRUOC BARIE - MO", "direction": "ENTRY", "carZone": "BEFORE_BARRIER",
            "lotFullDenied": False, "beforeCount": 1, "underCount": 0, "afterCount": 0,
        }
        p_open = build_camera_payload(slots_dummy, barrier_state=b_open)
        self.assertTrue(p_open["gateOccupied"])
        self.assertEqual(p_open["barrier"]["gateCommand"], "OPEN")

        b_closed = dict(b_open, gateCommand="CLOSED", statusCode="AUTO_CLOSED_PASSED", beforeCount=0)
        p_closed = build_camera_payload(slots_dummy, barrier_state=b_closed)
        self.assertNotEqual(_payload_signature(p_open), _payload_signature(p_closed))

        hub.ingest_camera(p_open)
        gate_msgs = [p for tpc, p in hub.mqtt.published if tpc.endswith("/control") and "gate" in p]
        self.assertEqual(len(gate_msgs), 1)
        self.assertEqual(gate_msgs[0]["gate"], "OPEN")
        self.assertEqual(gate_msgs[0]["source"], "camera-auto-barrier")

        hub.ingest_camera(p_open)
        gate_msgs = [p for tpc, p in hub.mqtt.published if tpc.endswith("/control") and "gate" in p]
        self.assertEqual(len(gate_msgs), 1)

        hub.handle_mqtt_message("sepcs/v1/lot1/control", b'{"gate":"CLOSED"}')
        hub.ingest_camera(p_open)
        gate_msgs = [p for tpc, p in hub.mqtt.published if tpc.endswith("/control") and "gate" in p]
        self.assertEqual(len(gate_msgs), 1, "Trong thời gian ưu tiên lệnh tay Web, auto-barrier không được ghi đè")

        hub.handle_mqtt_message("sepcs/v1/lot1/control", b'{"gateMode":"AUTO"}')
        hub.ingest_camera(p_open)
        gate_msgs = [p for tpc, p in hub.mqtt.published if tpc.endswith("/control") and "gate" in p]
        self.assertEqual(len(gate_msgs), 2)
        self.assertEqual(gate_msgs[-1]["gate"], "OPEN")

    def test_06_barrier_latency_budget_idle_and_active(self):
        """Ngân sách tốc độ: < 2.5ms khi cổng đứng yên (Reducto Diff Gate) & < 18ms khi có xe di chuyển."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        ctrl.update(self.empty_img, self.slots_empty, self.ev_pts, now=1.0)

        t_idle = []
        ts = 1.0
        for _ in range(30):
            ts += 0.02
            t0 = time.perf_counter()
            out = ctrl.update(self.empty_img, self.slots_empty, self.ev_pts, now=ts)
            t_idle.append((time.perf_counter() - t0) * 1000.0)
        idle_mean = float(np.mean(t_idle))

        f_car = self._paste_car_at(self.empty_img, 490, 200)
        t_act = []
        for _ in range(15):
            ts += 0.05
            t0 = time.perf_counter()
            ctrl.update(f_car, self.slots_empty, self.ev_pts, now=ts, force_full=True)
            t_act.append((time.perf_counter() - t0) * 1000.0)
        act_mean = float(np.mean(t_act))

        print(f"\n[Barrier Latency] Idle (Diff Gate): {idle_mean:.2f} ms/frame | Active Car: {act_mean:.2f} ms/frame")
        self.assertLess(idle_mean, 2.5, f"Idle barrier quá chậm: {idle_mean:.2f}ms")
        self.assertLess(act_mean, 18.0, f"Active barrier quá chậm: {act_mean:.2f}ms")

    def test_07_independent_barrier_lock_frozen_geometry(self):
        """Khóa Barie độc lập: đóng băng nguyên tọa độ khi đổi/xóa ô đỗ & chặn vẽ/đảo chiều khi đang khóa."""
        ctrl = self._make_controller(p1=[285, 247], p2=[326, 39])
        ctrl.lock_barrier(1920, 1080, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        self.assertTrue(ctrl.is_locked())

        g_locked = ctrl.get_geometry(1920, 1080, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        g_no_slots = ctrl.get_geometry(1920, 1080, slots_pts={}, ev_pts={})
        self.assertEqual(g_locked["before_poly"], g_no_slots["before_poly"])
        self.assertEqual(g_locked["under_poly"], g_no_slots["under_poly"])
        self.assertEqual(g_locked["after_poly"], g_no_slots["after_poly"])

        ctrl.set_barrier_line([100, 100], [100, 300])
        ctrl.flip_barrier_direction()
        self.assertEqual(ctrl.config["p1"], [285, 247])
        self.assertFalse(ctrl.config["flip_side"])

        ctrl.unlock_barrier()
        self.assertFalse(ctrl.is_locked())
        ctrl.flip_barrier_direction()
        self.assertTrue(ctrl.config["flip_side"])

    def test_08_kalman_1d_rejects_jitter_and_prevents_barrier_chatter(self):
        """Kalman 1D chống rung: xe rung vị trí + bị cần barie che 3 frame + xung nhảy giả 1 frame KHÔNG làm Barie đóng/mở lung."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 200.0
        for _ in range(3):
            t += 0.06
            out = ctrl.update(self._paste_car_at(self.empty_img, 490, 200), self.slots_empty, self.ev_pts, now=t)
        self.assertEqual(out["gateCommand"], "OPEN")
        self.assertTrue(out["kalmanEnabled"])

        transitions = 0
        prev_cmd = out["gateCommand"]
        noisy_seq = [
            self._paste_car_at(self.empty_img, 505, 202),
            self._paste_car_at(self.empty_img, 478, 198),
            self.empty_img,
            self.empty_img,
            self.empty_img,
            self._paste_car_at(self.empty_img, 512, 201),
            self._paste_car_at(self.empty_img, 488, 199),
        ]
        for frame in noisy_seq:
            t += 0.06
            out = ctrl.update(frame, self.slots_empty, self.ev_pts, now=t, force_full=True)
            if out["gateCommand"] != prev_cmd:
                transitions += 1
                prev_cmd = out["gateCommand"]
            self.assertEqual(out["gateCommand"], "OPEN", f"Barie bị đóng giả khi có nhiễu/che khuất: {out['statusCode']}")
        self.assertEqual(transitions, 0, "Kalman 1D phải loại bỏ 100% rung/nhảy trạng thái Barie!")

    def test_09_hand_occlusion_exit_keeps_track_id_1_and_never_reopens(self):
        """Chiều RA (SAU -> TRƯỚC): tay người che mất xe 18 frame (~1.1s) lúc đẩy qua barie -> GIỮ ĐÚNG ID #1, KHÔNG tách #2."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 300.0

        for _ in range(3):
            t += 0.06
            out = ctrl.update(self._paste_car_at(self.empty_img, 910, 200), self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t)
        self.assertEqual(out["gateCommand"], "OPEN")
        self.assertEqual(out["statusCode"], "OPEN_EXIT")
        self.assertEqual(out["cars"][0]["id"], 1)

        for _ in range(18):
            t += 0.06
            ctrl.update(self.empty_img, self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t, force_full=True)

        f_before = self._paste_car_at(self.empty_img, 490, 200)
        for _ in range(4):
            t += 0.06
            out = ctrl.update(f_before, self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t, force_full=True)
        self.assertEqual(len(out["cars"]), 1)
        self.assertEqual(out["cars"][0]["id"], 1, f"Bị tách thành ID mới khi tay che: {out['cars']}")
        self.assertTrue(out["cars"][0]["passed"], "Xe RA bị tay che sang BEFORE phải được chốt passed=True")

        for _ in range(12):
            t += 0.10
            out = ctrl.update(f_before, self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "CLOSED", "Xe đã RA xong tuyệt đối không được mở ngược lại!")

    def test_10_hand_occlusion_entry_observes_until_parked_and_never_reopens(self):
        """Chiều VÀO: tay che qua barie giữ nguyên ID #1, tự ĐÓNG & quan sát đến khi vào ô sạc (không mở ngược)."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 400.0

        for _ in range(3):
            t += 0.06
            out = ctrl.update(self._paste_car_at(self.empty_img, 490, 200), self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t)
        self.assertEqual(out["gateCommand"], "OPEN")
        self.assertEqual(out["statusCode"], "OPEN_ENTRY")
        self.assertEqual(out["cars"][0]["id"], 1)

        for _ in range(16):
            t += 0.06
            ctrl.update(self.empty_img, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)

        f_after = self._paste_car_at(self.empty_img, 910, 200)
        for _ in range(14):
            t += 0.10
            out = ctrl.update(f_after, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "CLOSED", "Xe đã VÀO sau barie phải ĐÓNG và không mở ngược!")
        self.assertEqual(out["cars"][0]["id"], 1)
        self.assertTrue(out["cars"][0]["passed"])

        for _ in range(4):
            t += 0.10
            out = ctrl.update(self.empty_img, self.slots_empty, self.ev_pts, occupied_slots_count=2, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "CLOSED")
        self.assertEqual(out["statusCode"], "IDLE_CLOSED")

        t += 6.0
        for _ in range(3):
            t += 0.06
            out = ctrl.update(f_after, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "OPEN")
        self.assertEqual(out["statusCode"], "OPEN_EXIT")

    def test_11_rejects_non_car_clutter_hands_pens_shadows(self):
        """Loại bỏ sạch đối tượng không phải xe: bút/que mảnh, bóng đổ phẳng, bàn tay màu da & vật nhỏ."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 500.0
        clutter_cases = []

        f_pen = self.empty_img.copy()
        cv2.rectangle(f_pen, (450, 185), (610, 210), (35, 35, 160), -1)
        clutter_cases.append(("pen/stick", f_pen))

        f_shadow = self.empty_img.copy()
        cv2.rectangle(f_shadow, (440, 140), (570, 250), (138, 138, 138), -1)
        clutter_cases.append(("flat_shadow", f_shadow))

        f_hand = self.empty_img.copy()
        cv2.rectangle(f_hand, (450, 0), (575, 225), (140, 175, 215), -1)
        clutter_cases.append(("skin_hand", f_hand))

        f_small = self.empty_img.copy()
        cv2.rectangle(f_small, (490, 175), (545, 225), (25, 25, 25), -1)
        clutter_cases.append(("small_debris", f_small))

        for name, frame in clutter_cases:
            ctrl.reset_tracking()
            for _ in range(4):
                t += 0.06
                out = ctrl.update(frame, self.slots_empty, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
            self.assertEqual(out["gateCommand"], "CLOSED", f"Mở Barie nhầm do vật thể thừa '{name}': {out['cars']}")
            self.assertEqual(len(out["cars"]), 0, f"Nhận diện nhầm vật thể thừa '{name}' thành xe: {out['cars']}")

    def test_12_visual_barrier_arm_closed_loop_verification(self):
        """Bám & đối chiếu thanh barie vật lý trên Camera: khớp CLOSED/OPEN, báo kẹt khi lệch, tạm dừng khi bị xe che."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 600.0

        f_closed = self.empty_img.copy()
        cv2.line(f_closed, (693, 105), (693, 295), (60, 60, 60), 4)
        cv2.line(f_closed, (700, 105), (700, 295), (245, 245, 245), 9)
        cv2.line(f_closed, (707, 105), (707, 295), (70, 70, 70), 4)

        f_open = self.empty_img.copy()
        cv2.line(f_open, (700, 105), (700, 295), (75, 75, 75), 16)

        for _ in range(3):
            t += 0.1
            out = ctrl.update(f_closed, self.slots_empty, self.ev_pts, now=t, esp_gate_state="CLOSED")
        self.assertEqual(out["armVisualState"], "CLOSED")
        self.assertTrue(out["armVerified"])
        self.assertFalse(out["armMismatch"])

        for _ in range(15):
            t += 0.15
            out = ctrl.update(f_open, self.slots_empty, self.ev_pts, now=t, esp_gate_state="OPEN")
        self.assertEqual(out["armVisualState"], "OPEN")
        self.assertTrue(out["armVerified"])
        self.assertFalse(out["armMismatch"])

        for _ in range(25):
            t += 0.15
            out = ctrl.update(f_open, self.slots_empty, self.ev_pts, now=t, esp_gate_state="CLOSED")
        self.assertEqual(out["armVisualState"], "OPEN")
        self.assertFalse(out["armVerified"])
        self.assertTrue(out["armMismatch"])
        self.assertIn("CHUA HA", out["armStatusText"])

        f_under = self._paste_car_at(f_open, 700, 200)
        for _ in range(4):
            t += 0.10
            out = ctrl.update(f_under, self.slots_empty, self.ev_pts, now=t, force_full=True, esp_gate_state="OPEN")
        self.assertEqual(out["armVisualState"], "OCCLUDED")
        self.assertFalse(out["armMismatch"])

    def test_13_reverse_draw_and_corrupted_overlap_never_stack_zones(self):
        """Vẽ vạch Barie ngược đầu (trên->dưới) giữ nguyên hướng mũi tên."""
        ctrl = self._make_controller(p1=[220, 260], p2=[280, 10], flip_side=True)
        g0 = ctrl.get_geometry(1920, 1080, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        self.assertGreater(float(g0["drive_dir"][0]), 0.5, "Ban đầu mũi tên hướng sang phải (+X)")

        ctrl.set_barrier_line([285, 5], [222, 265], force=True, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        g1 = ctrl.get_geometry(1920, 1080, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        self.assertGreater(float(g1["drive_dir"][0]), 0.5, "Vẽ ngược đầu P1/P2 không được đảo hướng mũi tên!")

        right_box = [[500, 260], [560, 10], [355, 20], [305, 260]]
        ctrl.config["custom_before_poly"] = [list(pt) for pt in right_box]
        ctrl.config["custom_after_poly"] = [list(pt) for pt in right_box]
        ctrl._geom_key = None
        ctrl._geom = None
        g2 = ctrl.get_geometry(1920, 1080, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        b_cx = float(np.mean([p[0] for p in g2["before_poly"]]))
        a_cx = float(np.mean([p[0] for p in g2["after_poly"]]))
        p_cx = 0.5 * (float(g2["p1"][0]) + float(g2["p2"][0]))
        self.assertLess(b_cx, p_cx - 15.0, "Ô TRƯỚC phải nằm hẳn bên trái vạch barie!")
        self.assertGreater(a_cx, p_cx + 15.0, "Ô SAU phải nằm hẳn bên phải vạch barie!")

    def test_14_stationary_car_after_exit_and_entry_never_reopens_after_long_wait(self):
        """Xe đi từ SAU -> TRƯỚC (hoặc TRƯỚC -> SAU) rồi đứng yên rất lâu (>120s) tuyệt đối KHÔNG được tự mở lại Barie."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 600.0
        f_after = self._paste_car_at(self.empty_img, 910, 200)
        f_before = self._paste_car_at(self.empty_img, 490, 200)

        for _ in range(3):
            t += 0.06
            out = ctrl.update(f_after, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t)
        self.assertEqual(out["gateCommand"], "OPEN")
        self.assertEqual(out["statusCode"], "OPEN_EXIT")

        for x_step in (760, 700, 630):
            t += 0.06
            ctrl.update(self._paste_car_at(self.empty_img, x_step, 200), self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t)
        for _ in range(12):
            t += 0.08
            out = ctrl.update(f_before, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "CLOSED")

        for _ in range(240):
            t += 0.50
            out = ctrl.update(f_before, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
            self.assertEqual(out["gateCommand"], "CLOSED", f"Barie tự mở lại khi xe RA đang đứng yên tại t={t:.1f}s!")

        for _ in range(8):
            t += 0.25
            out = ctrl.update(self.empty_img, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
        self.assertEqual(out["statusCode"], "IDLE_CLOSED")

        for _ in range(3):
            t += 0.06
            out = ctrl.update(f_before, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "OPEN")
        self.assertEqual(out["statusCode"], "OPEN_ENTRY")

    def test_15_both_zones_occupied_waits_for_front_car_to_leave(self):
        """Khi có xe ở CẢ 2 Ô (TRƯỚC và SAU), Barie phải giữ ĐÓNG chờ xe phía trước rời hẳn ô rồi mới mở cho xe sau."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        t = 800.0
        f_before = self._paste_car_at(self.empty_img, 490, 200)
        f_after = self._paste_car_at(self.empty_img, 910, 200)
        f_both = self._paste_car_at(f_before, 910, 200)

        for _ in range(3):
            t += 0.06
            out = ctrl.update(f_before, self.slots_empty, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "OPEN")
        for x_step in (640, 700, 760):
            t += 0.06
            ctrl.update(self._paste_car_at(self.empty_img, x_step, 200), self.slots_empty, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
        for _ in range(12):
            t += 0.08
            out = ctrl.update(f_after, self.slots_empty, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "CLOSED")

        for i in range(30):
            t += 0.50
            out = ctrl.update(f_both, self.slots_empty, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
            self.assertEqual(out["gateCommand"], "CLOSED", f"Barie không được mở khi xe trước vẫn ở ô SAU (t={t:.1f})")
            if i >= 2:
                self.assertEqual(out["statusCode"], "WAIT_FRONT_CAR_CLEAR")

        opened = False
        for _ in range(18):
            t += 0.10
            out = ctrl.update(f_before, self.slots_empty, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
            if out["gateCommand"] == "OPEN" and out["statusCode"] == "OPEN_ENTRY":
                opened = True
                break
        self.assertTrue(opened, f"Sau khi xe phía trước rời ô SAU, Barie phải tự mở cho xe chờ ở TRƯỚC! Last={out['statusCode']}")

        ctrl.reset_tracking()
        t += 5.0
        for _ in range(12):
            t += 0.10
            out = ctrl.update(f_both, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
            self.assertEqual(out["gateCommand"], "CLOSED", "IDLE có xe cả 2 ô tuyệt đối không được mở!")
        self.assertEqual(out["statusCode"], "WAIT_FRONT_CAR_CLEAR")

        opened_exit = False
        for _ in range(18):
            t += 0.10
            out = ctrl.update(f_after, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
            if out["gateCommand"] == "OPEN" and out["statusCode"] == "OPEN_EXIT":
                opened_exit = True
                break
        self.assertTrue(opened_exit, f"Sau khi xe ở TRƯỚC rời đi, Barie phải mở chiều RA cho xe ở SAU! Last={out['statusCode']}")

        for x_step in (760, 700, 640):
            t += 0.06
            ctrl.update(self._paste_car_at(self.empty_img, x_step, 200), self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
        for _ in range(12):
            t += 0.08
            out = ctrl.update(f_before, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
        self.assertEqual(out["gateCommand"], "CLOSED")
        for i in range(16):
            t += 0.50
            out = ctrl.update(f_both, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
            self.assertEqual(out["gateCommand"], "CLOSED", "Không được mở khi xe ra trước vẫn còn ở ô TRƯỚC!")
            if i >= 2:
                self.assertEqual(out["statusCode"], "WAIT_FRONT_CAR_CLEAR")
        opened_exit2 = False
        for _ in range(18):
            t += 0.10
            out = ctrl.update(f_after, self.slots_empty, self.ev_pts, occupied_slots_count=1, now=t, force_full=True)
            if out["gateCommand"] == "OPEN" and out["statusCode"] == "OPEN_EXIT":
                opened_exit2 = True
                break
        self.assertTrue(opened_exit2, f"Sau khi xe ra trước rời ô TRƯỚC, Barie phải mở cho xe sau ở SAU! Last={out['statusCode']}")

    def test_16_homography_reproject_and_resnap_on_camera_shift(self):
        """Khi camera xê dịch/xoay/zoom, chiếu Homography 16 điểm từ 4 ô mới phải đưa đúng Barie bám sát vị trí mới."""
        h_f, w_f = self.empty_img.shape[:2]
        ctrl = BarrierAutoController(config={
            "enabled": True,
            "p1": [420, 260],
            "p2": [460, 40],
            "flip_side": True,
        })
        ctrl.lock_barrier(w_f, h_f, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        self.assertIn("slot_anchor_ref", ctrl.config, "lock_barrier phải lưu slot_anchor_ref gắn vào 4 ô đỗ!")
        g0 = ctrl.get_geometry(w_f, h_f, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        self.assertIsNotNone(g0)

        M = cv2.getRotationMatrix2D((w_f * 0.5, h_f * 0.5), 4.0, 0.95).astype(np.float32)
        M[0, 2] += 35.0
        M[1, 2] += 20.0
        warped_img = cv2.warpAffine(self.empty_img, M, (w_f, h_f), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

        def _xf(pts):
            arr = np.asarray(pts, dtype=np.float32).reshape(-1, 1, 2)
            out = cv2.transform(arr, M).reshape(-1, 2)
            return [[int(round(p[0])), int(round(p[1]))] for p in out]

        shifted_slots = {k: _xf(v) for k, v in self.slots_empty.items()}
        expected_bp = _xf(g0["before_poly"])
        expected_ap = _xf(g0["after_poly"])

        res = ctrl.reproject_and_resnap_to_slots(warped_img, shifted_slots, self.ev_pts, auto_lock=True, resnap_visual=False)
        self.assertTrue(res.get("reprojected"))
        g1 = ctrl.get_geometry(w_f, h_f, slots_pts=shifted_slots, ev_pts=self.ev_pts)
        self.assertIsNotNone(g1)

        def _iou(pa, pb):
            a = np.asarray(pa, dtype=np.int32)
            b = np.asarray(pb, dtype=np.int32)
            m1 = np.zeros((h_f, w_f), dtype=np.uint8)
            m2 = np.zeros((h_f, w_f), dtype=np.uint8)
            cv2.fillPoly(m1, [a], 255)
            cv2.fillPoly(m2, [b], 255)
            inter = int(np.count_nonzero((m1 > 0) & (m2 > 0)))
            union = int(np.count_nonzero((m1 > 0) | (m2 > 0)))
            return inter / float(union) if union > 0 else 0.0

        self.assertGreaterEqual(_iou(g1["before_poly"], expected_bp), 0.94)
        self.assertGreaterEqual(_iou(g1["after_poly"], expected_ap), 0.94)

    def test_17_raised_arm_obstacle_pruning_and_arm_occlusion_bbox(self):
        """Vật cản mảnh (cần barie mở vắt ngang xe) không làm nổ khung hình thoi/lệch vùng UNDER_BARRIER,"""
        h_f, w_f = self.empty_img.shape[:2]
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        geom = ctrl.get_geometry(w_f, h_f, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        self.assertIsNotNone(geom)

        f_car = self._paste_car_at(self.empty_img, 490, 200)
        f_arm_car = f_car.copy()
        cv2.line(f_arm_car, (500, 80), (512, 315), (115, 115, 115), 24, cv2.LINE_AA)
        dets_arm, _ = ctrl._detect_free_space_cars(f_arm_car, geom, None, now=10.0, force_full=True)
        self.assertEqual(len(dets_arm), 1, f"Xe bị cần barie vắt ngang vẫn phải nhận đúng 1 xe! got={dets_arm}")
        self.assertEqual(dets_arm[0]["zone"], "BEFORE_BARRIER", f"Không được lệch sang UNDER_BARRIER! got={dets_arm[0]}")
        bp = np.asarray(dets_arm[0]["box_pts"], dtype=np.float32)
        d01 = float(np.linalg.norm(bp[1] - bp[0]))
        d12 = float(np.linalg.norm(bp[2] - bp[1]))
        self.assertLessEqual(min(d01, d12), 140.0, "Khung xe không được nổ rộng thành hình thoi!")

        f_bright_slice = f_car.copy()
        cv2.line(f_bright_slice, (495, 80), (505, 315), (190, 190, 190), 22, cv2.LINE_AA)
        dets_slice, _ = ctrl._detect_free_space_cars(f_bright_slice, geom, None, now=11.0, force_full=True)
        self.assertEqual(len(dets_slice), 1, f"Xe bị cần barie sáng cắt đôi phải được nối lại! got={dets_slice}")
        self.assertEqual(dets_slice[0]["zone"], "BEFORE_BARRIER")

        f_empty_arm = self.empty_img.copy()
        cv2.line(f_empty_arm, (500, 80), (512, 315), (115, 115, 115), 24, cv2.LINE_AA)
        dets_empty, _ = ctrl._detect_free_space_cars(f_empty_arm, geom, None, now=12.0, force_full=True)
        self.assertEqual(len(dets_empty), 0, f"Cần barie trên nền trống không được nhận nhầm thành xe! got={dets_empty}")

        ctrl._update_arm_visual_verifier(
            self.empty_img, geom, [],
            has_before=False, has_under=False, has_after=False,
            expected_gate="CLOSED", ts=100.0, dt=0.1,
        )
        ctrl._update_arm_visual_verifier(
            self.empty_img, geom, [],
            has_before=False, has_under=False, has_after=False,
            expected_gate="CLOSED", ts=101.2, dt=0.1,
        )
        dets_clean, _ = ctrl._detect_free_space_cars(f_car, geom, None, now=102.0, force_full=True)
        self.assertEqual(len(dets_clean), 1)
        arm_st, _, _, _, arm_txt = ctrl._update_arm_visual_verifier(
            f_car, geom, dets_clean,
            has_before=True, has_under=False, has_after=False,
            expected_gate="CLOSED", ts=102.0, dt=0.1,
        )
        self.assertNotEqual(arm_st, "OCCLUDED", f"Xe gọn trong ô TRƯỚC không được gây CAN: BI CHE! txt={arm_txt}")

    def test_18_reversing_into_slot1_does_not_false_open_barrier(self):
        """Xe lùi/xoay vào Ô 1 sát góc SAU (RA) giữ đóng Barie (SLOT_MANEUVER_HOLD), còn xe ra cổng thật vẫn mở ngay."""
        ctrl = self._make_controller(p1=[700, 100], p2=[700, 300])
        h_f, w_f = self.empty_img.shape[:2]
        geom = ctrl.get_geometry(w_f, h_f, slots_pts=self.slots_empty, ev_pts=self.ev_pts)
        self.assertIsNotNone(geom)

        ap = np.asarray(geom["after_poly"], dtype=np.int32)
        ax_min, ax_max = int(ap[:, 0].min()), int(ap[:, 0].max())
        ay_min, ay_max = int(ap[:, 1].min()), int(ap[:, 1].max())
        # Đặt Ô 1 sát dưới mép SAU (RA) ~22px giống thực tế sa bàn
        slot1_adj = [
            [ax_min + 20, ay_max + 22],
            [ax_min + 20, ay_max + 310],
            [ax_max + 60, ay_max + 310],
            [ax_max + 60, ay_max + 22],
        ]
        slots_adj = dict(self.slots_empty)
        slots_adj["Slot 1"] = slot1_adj

        def _paste_rot_car(base_img: np.ndarray, cx: int, cy: int, angle_deg: float, length: int = 245, width: int = 112) -> np.ndarray:
            out = base_img.copy()
            diag = int(np.ceil(np.hypot(length, width))) + 16
            pad = np.zeros((diag, diag, 3), dtype=np.uint8)
            msk = np.zeros((diag, diag), dtype=np.uint8)
            c = diag // 2
            x1, y1, x2, y2 = c - length // 2, c - width // 2, c + length // 2, c + width // 2
            cv2.rectangle(pad, (x1, y1), (x2, y2), (175, 130, 55), -1)
            cv2.rectangle(pad, (x1 + 35, y1 + 12), (x1 + 80, y2 - 12), (35, 35, 40), -1)
            cv2.rectangle(pad, (x2 - 85, y1 + 12), (x2 - 45, y2 - 12), (35, 35, 40), -1)
            cv2.rectangle(pad, (x1 + 85, y1 + 14), (x2 - 90, y2 - 14), (195, 155, 75), -1)
            cv2.rectangle(msk, (x1, y1), (x2, y2), 255, -1)
            M = cv2.getRotationMatrix2D((diag / 2.0, diag / 2.0), angle_deg, 1.0)
            rot_c = cv2.warpAffine(pad, M, (diag, diag))
            rot_m = cv2.warpAffine(msk, M, (diag, diag), flags=cv2.INTER_NEAREST)
            x0, y0 = int(round(cx - diag / 2.0)), int(round(cy - diag / 2.0))
            sx1, sy1, dx1, dy1 = max(0, -x0), max(0, -y0), max(0, x0), max(0, y0)
            rw, rh = min(diag - sx1, out.shape[1] - dx1), min(diag - sy1, out.shape[0] - dy1)
            if rw > 0 and rh > 0:
                sel = rot_m[sy1:sy1 + rh, sx1:sx1 + rw] > 127
                out[dy1:dy1 + rh, dx1:dx1 + rw][sel] = rot_c[sy1:sy1 + rh, sx1:sx1 + rw][sel]
            return out

        t = 120.0
        for _ in range(5):
            t += 0.1
            ctrl.update(self.empty_img, slots_adj, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)

        # 1) Xe đánh lái chéo ở góc dưới-phải SAU (RA) để lùi vào Ô 1
        f_angle = _paste_rot_car(self.empty_img, ax_max + 15, ay_max - 65, 30.0)
        raw_dets_a, _ = ctrl._detect_free_space_cars(f_angle, geom, None, now=t + 0.05, force_full=True)
        self.assertTrue(
            any(d.get("zone") == "AFTER_BARRIER" for d in raw_dets_a),
            f"Bài test phải đặt xe đủ sâu vào góc SAU (RA) để kích hoạt bộ lọc! raw={raw_dets_a}",
        )
        for _ in range(6):
            t += 0.1
            out_a = ctrl.update(f_angle, slots_adj, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
        self.assertEqual(out_a["gateCommand"], "CLOSED", f"Xe đánh lái lùi Ô 1 không được mở Barie! got={out_a}")
        self.assertEqual(out_a["statusCode"], "SLOT_MANEUVER_HOLD")
        self.assertEqual(out_a["afterCount"], 0)

        # 2) Xe đã lùi nửa thân vào Ô 1, mũi còn chạm mép dưới SAU (RA)
        f_back = _paste_rot_car(self.empty_img, ax_min + (ax_max - ax_min) // 2 + 40, ay_max + 25, 82.0)
        for _ in range(6):
            t += 0.1
            out_b = ctrl.update(f_back, slots_adj, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
        self.assertEqual(out_b["gateCommand"], "CLOSED", f"Xe đang lùi vào Ô 1 không được mở Barie! got={out_b}")
        self.assertEqual(out_b["statusCode"], "SLOT_MANEUVER_HOLD")

        # 3) Xe tiến gọn vào tâm SAU (RA) để đi ra cổng -> mở Barie bình thường
        f_exit = _paste_rot_car(self.empty_img, (ax_min + ax_max) // 2, (ay_min + ay_max) // 2, 0.0)
        for _ in range(6):
            t += 0.1
            out_e = ctrl.update(f_exit, slots_adj, self.ev_pts, occupied_slots_count=0, now=t, force_full=True)
        self.assertEqual(out_e["gateCommand"], "OPEN", f"Xe ra cổng thật trong SAU (RA) phải mở Barie! got={out_e}")
        self.assertEqual(out_e["statusCode"], "OPEN_EXIT")
        self.assertEqual(out_e["afterCount"], 1)

if __name__ == "__main__":
    unittest.main(verbosity=2)
