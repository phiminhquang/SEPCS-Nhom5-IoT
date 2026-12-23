#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HỆ THỐNG KIỂM THỬ TỰ ĐỘNG TOÀN DIỆN (AUTOMATED REGRESSION TEST SUITE)"""

import os
import sys
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
import json
import time
import unittest
import numpy as np
import cv2

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
from core.car_detector import EVCarDetector
from core.cable_detector import EVCableDetector
from core.state_stabilizer import SlotStateStabilizer
from core.ai_detector import (
    auto_detect_parking_slots,
    auto_detect_ev_chargers,
    evaluate_slot_enclosure,
    get_default_ev_chargers_1080p,
    order_quad_corners,
)

class TestParkingDetectionSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = EVCarDetector()
        cfg_path = os.path.join(BASE_DIR, "config", "slots_config.json")
        with open(cfg_path, "r", encoding="utf-8") as f:
            cls.cfg = json.load(f)
        cls.slots_dict = {k: v["points"] for k, v in cls.cfg.items()}

        cls.base_frame = np.full((1080, 1920, 3), 220, dtype=np.uint8)
        for name, pts in cls.slots_dict.items():
            cv2.polylines(cls.base_frame, [np.array(pts, dtype=np.int32)], True, (80, 80, 80), 3)

    def _create_car_frame(self, slot_name, overhang_px, width=50, length=150, angle_deg=0.0, offset_x=0):
        frame = self.base_frame.copy()
        pts = np.array(self.slots_dict[slot_name], dtype=np.float32)
        mid_top = (pts[0] + pts[3]) / 2.0
        mid_bot = (pts[1] + pts[2]) / 2.0
        v = mid_bot - mid_top
        v_norm = v / (np.linalg.norm(v) + 1e-6)
        n_perp = np.array([-v_norm[1], v_norm[0]])
        slot_ang = np.degrees(np.arctan2(v[1], v[0]))

        top_pt = mid_top - overhang_px * v_norm + offset_x * n_perp
        center_pt = top_pt + (length / 2.0) * v_norm

        car_ang = slot_ang + angle_deg
        rect = ((float(center_pt[0]), float(center_pt[1])), (float(width), float(length)), float(car_ang - 90.0))
        box = cv2.boxPoints(rect).astype(np.int32)
        cv2.fillPoly(frame, [box], (45, 45, 45))
        return frame

    def test_01_all_slots_landmark_position_must_be_aligned(self):
        """Kiểm tra: Tại mốc chuẩn thực tế (thò đầu 10.0% ~ 22px), cả 4 ô LUÔN LÀ [DO DUNG VI TRI]"""
        for s in ["Slot 1", "Slot 2", "Slot 3", "Slot 4"]:
            frame = self._create_car_frame(s, overhang_px=22.0)
            res = self.detector.detect_slots_occupancy(frame, self.slots_dict)
            s_res = res[s]
            self.assertTrue(s_res["occupied"], f"{s} phải có xe")
            self.assertEqual(s_res["alignment"], "ALIGNED",
                             f"{s} tại mốc chuẩn 22px (trong giới hạn 10% L) PHẢI LÀ ALIGNED (Xanh), nhưng nhận được: {s_res['alignment']}")

    def test_02_all_slots_excessive_overhang_must_be_misaligned(self):
        """Kiểm tra: Khi xe thò ra quá giới hạn (> 11.5% ~ 38px), cả 4 ô PHẢI BÁO ĐỎ [DO LECH VACH!]"""
        for s in ["Slot 1", "Slot 2", "Slot 3", "Slot 4"]:
            frame = self._create_car_frame(s, overhang_px=35.0)
            res = self.detector.detect_slots_occupancy(frame, self.slots_dict)
            s_res = res[s]
            self.assertTrue(s_res["occupied"], f"{s} phải có xe")
            self.assertEqual(s_res["alignment"], "MISALIGNED",
                             f"{s} khi thò 35px (vượt quá giới hạn 10% L) PHẢI LÀ MISALIGNED (Đỏ), nhưng nhận được: {s_res['alignment']}")

    def test_03_lateral_lane_offset_violation(self):
        """Kiểm tra: Xe đỗ lệch sang mép sườn quá mức đè vạch phải báo ĐỎ [DO LECH VACH!]"""
        pts = np.array(self.slots_dict["Slot 2"], dtype=np.float32)
        slot_w = float(0.5 * (np.linalg.norm(pts[3] - pts[0]) + np.linalg.norm(pts[2] - pts[1])))
        frame = self._create_car_frame("Slot 2", overhang_px=15.0, offset_x=slot_w * 0.44)
        res = self.detector.detect_slots_occupancy(frame, self.slots_dict)
        self.assertEqual(res["Slot 2"]["alignment"], "MISALIGNED", "Xe đỗ lấn sườn đè vạch phải báo ĐỎ")

    def test_04_slanted_parking_severe_angle(self):
        """Kiểm tra: Xe đỗ chéo góc không thẳng hàng phải cảnh báo TILTED (Vàng) hoặc MISALIGNED (Đỏ)"""
        frame = self._create_car_frame("Slot 2", overhang_px=10.0, angle_deg=35.0)
        res = self.detector.detect_slots_occupancy(frame, self.slots_dict)
        self.assertIn(res["Slot 2"]["alignment"], ["TILTED", "MISALIGNED"],
                      "Xe đỗ chéo góc 35° phải báo cảnh báo (TILTED hoặc MISALIGNED)")

    def test_05_empty_slots_immunity_against_ink_and_shadows(self):
        """Kiểm tra: Các ô trống vẽ chữ P bằng mực xanh và bóng bàn tuyệt đối không bị báo có xe giả"""
        frame = self.base_frame.copy()
        for name, pts in self.slots_dict.items():
            cx = int(np.mean([p[0] for p in pts]))
            cy = int(np.mean([p[1] for p in pts]))
            cv2.putText(frame, "P", (cx - 15, cy + 20), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (180, 50, 20), 4)

        res = self.detector.detect_slots_occupancy(frame, self.slots_dict)
        for s in ["Slot 1", "Slot 2", "Slot 3", "Slot 4"]:
            self.assertFalse(res[s]["occupied"], f"{s} có chữ P mực xanh không được báo có xe")

    def test_06_ai_classifier_onnx_model_inference(self):
        """Kiểm tra mô hình suy luận AI ONNX trên GPU/CPU"""
        car_patch = np.full((64, 64, 3), 40, dtype=np.uint8)
        cv2.rectangle(car_patch, (15, 10), (50, 55), (80, 80, 80), -1)
        has_car, conf = self.detector.predict_slot_patch(car_patch)
        self.assertTrue(has_car, "Mô hình AI phải nhận diện được xe")
        self.assertGreater(conf, 0.70, "Độ tin cậy AI phải > 70%")

        empty_patch = np.full((64, 64, 3), 230, dtype=np.uint8)
        has_car_empty, _ = self.detector.predict_slot_patch(empty_patch)
        self.assertFalse(has_car_empty, "Mô hình AI phải nhận diện được ô trống")

    def test_07_ev_chargers_detection_and_geometry(self):
        """Kiểm tra: Nhận diện 2 trụ sạc EV nét liền màu xanh dương và đảm bảo tọa độ hình học 4 đỉnh hợp lệ"""
        test_frame = self.base_frame.copy()

        box1 = np.array([[675, 900], [884, 900], [884, 964], [675, 964]], dtype=np.int32)
        cv2.polylines(test_frame, [box1], True, (220, 100, 20), 4)
        cv2.putText(test_frame, "EV", (740, 948), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (220, 100, 20), 3)

        box2 = np.array([[1414, 850], [1605, 850], [1605, 925], [1414, 925]], dtype=np.int32)
        cv2.polylines(test_frame, [box2], True, (220, 100, 20), 4)
        cv2.putText(test_frame, "EV", (1475, 900), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (220, 100, 20), 3)

        chargers = auto_detect_ev_chargers(test_frame, self.slots_dict)
        self.assertIn("Trụ sạc EV 1", chargers, "Phải nhận diện được Trụ sạc EV 1")
        self.assertIn("Trụ sạc EV 2", chargers, "Phải nhận diện được Trụ sạc EV 2")

        for name in ["Trụ sạc EV 1", "Trụ sạc EV 2"]:
            pts = chargers[name]
            self.assertEqual(len(pts), 4, f"{name} phải có đúng 4 đỉnh tứ giác")
            poly = np.array(pts, dtype=np.int32)
            area = cv2.contourArea(poly)
            self.assertGreater(area, 1000.0, f"{name} diện tích phải đủ lớn (> 1000px²)")
            min_y = min(p[1] for p in pts)
            self.assertGreater(min_y, 700, f"{name} phải nằm ở phía dưới các ô đỗ xe (y > 700px)")

    def test_08_scrambled_vertex_order_immunity(self):
        """Kiểm tra: Miễn nhiễm 100% khi tọa độ 4 đỉnh ô đỗ bị xoay/đảo thứ tự [BL, BR, TR, TL]"""
        scrambled = {}
        for idx, (k, pts) in enumerate(self.slots_dict.items()):
            scrambled[k] = pts[1:] + pts[:1] if idx < 2 else list(pts)

        for s in ["Slot 1", "Slot 2", "Slot 3", "Slot 4"]:
            frame = self._create_car_frame(s, overhang_px=15.0)
            res = self.detector.detect_slots_occupancy(frame, scrambled)
            self.assertTrue(res[s]["occupied"], f"{s} phải có xe dù thứ tự đỉnh bị xoay")
            self.assertEqual(res[s]["alignment"], "ALIGNED", f"{s} phải là ALIGNED dù thứ tự đỉnh bị xoay")

    def test_09_brown_and_light_pink_silver_cars_on_yellow_paper(self):
        """Kiểm tra: Nhận diện chính xác xe màu nâu/cam (Slot 1) và xe màu hồng/bạc sáng (Slot 2) trên nền giấy vàng"""
        yellow_frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(yellow_frame, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)

        test_cases = [
            ("Slot 1", (35, 92, 165)),
            ("Slot 2", (170, 150, 185)),
        ]
        for slot_name, car_bgr in test_cases:
            frame = yellow_frame.copy()
            pts = np.array(order_quad_corners(self.slots_dict[slot_name]), dtype=np.float32)
            mid_top = (pts[0] + pts[3]) / 2.0
            mid_bot = (pts[1] + pts[2]) / 2.0
            v = mid_bot - mid_top
            v_norm = v / (np.linalg.norm(v) + 1e-6)
            slot_ang = np.degrees(np.arctan2(v[1], v[0]))
            center_pt = mid_top + 0.48 * np.linalg.norm(v) * v_norm
            rect = ((float(center_pt[0]), float(center_pt[1])), (80.0, 170.0), float(slot_ang - 90.0))
            box = cv2.boxPoints(rect).astype(np.int32)
            cv2.fillPoly(frame, [box], car_bgr)

            res = self.detector.detect_slots_occupancy(frame, self.slots_dict)[slot_name]
            self.assertTrue(res["occupied"], f"{slot_name} (xe màu {car_bgr}) phải được nhận diện có xe")
            self.assertEqual(res["alignment"], "ALIGNED", f"{slot_name} đỗ thẳng giữa ô phải là ALIGNED")

    def test_10_ev_chargers_no_45deg_diamond_bug(self):
        """Kiểm tra: Trụ sạc EV nghiêng nhẹ gần 0° không bao giờ bị biến dạng thành hình thoi 45°"""
        frame = self.base_frame.copy()
        for center, ang in [((790, 900), -0.6), ((1530, 860), 0.8)]:
            rect = (center, (195.0, 58.0), ang)
            box = cv2.boxPoints(rect).astype(np.int32)
            cv2.polylines(frame, [box], True, (220, 110, 20), 6)
            cv2.putText(frame, "EV", (center[0] - 32, center[1] + 14), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (220, 110, 20), 3)

        chargers = auto_detect_ev_chargers(frame, self.slots_dict)
        for name in ["Trụ sạc EV 1", "Trụ sạc EV 2"]:
            self.assertIn(name, chargers)
            pts = np.array(chargers[name], dtype=np.float32)
            top_vec = pts[3] - pts[0]
            left_vec = pts[1] - pts[0]
            w = float(np.linalg.norm(top_vec))
            h = float(np.linalg.norm(left_vec))
            tilt_deg = abs(float(np.degrees(np.arctan2(top_vec[1], top_vec[0]))))
            self.assertGreater(w / (h + 1e-5), 2.2, f"{name} phải là hình chữ nhật ngang, không phải hình vuông/thoi")
            self.assertLess(tilt_deg, 15.0, f"{name} bị xoay lệch {tilt_deg:.1f}° (nghi vấn lỗi hình thoi 45°)")

    def test_11_real_snapshots_shadow_and_ev_regression(self):
        """Kiểm tra trên ảnh thực tế hiện trường (kể cả bóng đổ đèn mạnh): 4 ô trống chuẩn & 2 trụ EV không hình thoi"""
        snap_dir = os.path.join(BASE_DIR, "snapshots")
        for fname in ["live_raw_now.jpg", "camera_current_fresh_now.jpg"]:
            fpath = os.path.join(snap_dir, fname)
            if not os.path.exists(fpath):
                continue
            img = cv2.imread(fpath)
            slots = auto_detect_parking_slots(img)
            self.assertEqual(len(slots), 4, f"{fname} phải định vị đủ 4 ô đỗ")
            res = self.detector.detect_slots_occupancy(img, slots)
            for s_name, s_res in res.items():
                self.assertFalse(s_res["occupied"], f"{fname} - {s_name} đang trống nhưng bị báo có xe giả!")

            chargers = auto_detect_ev_chargers(img, slots)
            for ev_name in ["Trụ sạc EV 1", "Trụ sạc EV 2"]:
                self.assertIn(ev_name, chargers)
                pts = np.array(chargers[ev_name], dtype=np.float32)
                w = float(np.linalg.norm(pts[3] - pts[0]))
                h = float(np.linalg.norm(pts[1] - pts[0]))
                self.assertGreater(w / (h + 1e-5), 2.0, f"{fname} - {ev_name} không phải hình chữ nhật ngang!")

    def test_12_realtime_performance_budget(self):
        """Kiểm tra hiệu suất: Giám sát 4 xe 1080p < 45ms/frame và phát hiện EV < 15ms"""
        frame = self.base_frame.copy()
        for pts in self.slots_dict.values():
            p = np.array(pts, dtype=np.int32)
            cx, cy = int(np.mean(p[:, 0])), int(np.mean(p[:, 1]))
            cv2.rectangle(frame, (cx - 40, cy - 85), (cx + 40, cy + 75), (45, 45, 45), -1)

        self.detector.detect_slots_occupancy(frame, self.slots_dict)
        t0 = time.perf_counter()
        for _ in range(10):
            self.detector.detect_slots_occupancy(frame, self.slots_dict)
        avg_ms = (time.perf_counter() - t0) * 1000.0 / 10.0
        self.assertLess(avg_ms, 45.0, f"Tốc độ nhận diện 4 xe quá chậm: {avg_ms:.1f}ms/frame (mục tiêu < 45ms)")

        t0 = time.perf_counter()
        for _ in range(10):
            auto_detect_ev_chargers(frame, self.slots_dict)
        ev_ms = (time.perf_counter() - t0) * 1000.0 / 10.0
        self.assertLess(ev_ms, 15.0, f"Tốc độ nhận diện trụ EV quá chậm: {ev_ms:.1f}ms (mục tiêu < 15ms)")

    def test_13_car_near_thick_marker_border_no_angle_hijack(self):
        """Kiểm tra: Xe đỗ sát vạch bút lông đen dày + dây móc khóa ở sườn KHÔNG bị dính nét viền gây báo lệch giả"""
        frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (35, 35, 35), 10)

        pts = np.array(order_quad_corners(self.slots_dict["Slot 1"]), dtype=np.float32)
        mid_top = (pts[0] + pts[3]) / 2.0
        mid_bot = (pts[1] + pts[2]) / 2.0
        v = mid_bot - mid_top
        v_norm = v / (np.linalg.norm(v) + 1e-6)
        n_perp = np.array([-v_norm[1], v_norm[0]])
        slot_ang = np.degrees(np.arctan2(v[1], v[0]))

        center_pt = mid_top + 95.0 * v_norm + 20.0 * n_perp
        rect = ((float(center_pt[0]), float(center_pt[1])), (85.0, 180.0), float(slot_ang - 90.0))
        box = cv2.boxPoints(rect).astype(np.int32)
        cv2.fillPoly(frame, [box], (45, 42, 48))
        p_wire1 = tuple(np.round(center_pt).astype(int))
        p_wire2 = tuple(np.round(center_pt + 55.0 * n_perp).astype(int))
        cv2.line(frame, p_wire1, p_wire2, (60, 55, 65), 3)

        res = self.detector.detect_slots_occupancy(frame, self.slots_dict)["Slot 1"]
        self.assertTrue(res["occupied"], "Slot 1 phải nhận diện có xe")
        self.assertLess(res["ang_dev"], 12.0, f"Góc xe không được bị kéo lệch bởi vạch viền/dây móc (ang={res['ang_dev']:.1f}°)")
        self.assertEqual(res["alignment"], "ALIGNED", f"Xe nằm hoàn toàn trong ô phải là ALIGNED, nhận được: {res['alignment']}")

    def test_14_blue_charging_cable_connected_vs_unplugged(self):
        """Kiểm tra: Nhận diện chính xác dây sạc màu xanh đã kết nối (EV 1 -> Slot 1) vs dây rơi chưa cắm & xe xanh không cắm"""
        cable_det = EVCableDetector()
        ev_cfg_path = os.path.join(BASE_DIR, "config", "ev_chargers_config.json")
        with open(ev_cfg_path, "r", encoding="utf-8") as f:
            evs_dict = {k: v["points"] for k, v in json.load(f).items()}

        frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)
        for ev_pts in evs_dict.values():
            cv2.polylines(frame, [np.array(ev_pts, dtype=np.int32)], True, (170, 155, 75), 4)

        for s_name, car_col in [("Slot 1", (165, 158, 165)), ("Slot 3", (195, 145, 40))]:
            pts = np.array(order_quad_corners(self.slots_dict[s_name]), dtype=np.float32)
            mid_top = (pts[0] + pts[3]) * 0.5
            mid_bot = (pts[1] + pts[2]) * 0.5
            v = mid_bot - mid_top
            v_norm = v / (np.linalg.norm(v) + 1e-6)
            n_perp = np.array([-v_norm[1], v_norm[0]])
            if n_perp[0] < 0:
                n_perp = -n_perp
            slot_ang = np.degrees(np.arctan2(v[1], v[0]))
            ctr = mid_top + 0.50 * np.linalg.norm(v) * v_norm
            cv2.fillPoly(frame, [cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (86.0, 180.0), float(slot_ang - 90.0))).astype(np.int32)], car_col)
            win_col = tuple(max(12, int(c * 0.30)) for c in car_col)
            fw = ctr - 30.0 * v_norm
            rw = ctr + 32.0 * v_norm
            cv2.fillPoly(frame, [cv2.boxPoints(((float(fw[0]), float(fw[1])), (62.0, 40.0), float(slot_ang - 90.0))).astype(np.int32)], win_col)
            cv2.fillPoly(frame, [cv2.boxPoints(((float(rw[0]), float(rw[1])), (58.0, 44.0), float(slot_ang - 90.0))).astype(np.int32)], win_col)
            sock_c = ctr + 22.0 * v_norm
            p_sl = tuple(np.round(sock_c - 26.0 * n_perp).astype(int))
            p_sr = tuple(np.round(sock_c + 26.0 * n_perp).astype(int))
            cv2.line(frame, p_sl, p_sr, (22, 22, 26), 12, cv2.LINE_AA)
            cv2.line(frame, p_sr, tuple(np.round(sock_c + 52.0 * n_perp + 18.0 * v_norm).astype(int)), (215, 220, 225), 4, cv2.LINE_AA)

        ev1_left = np.array(evs_dict["Trụ sạc EV 1"][0], dtype=np.int32)
        s1_pts = np.array(order_quad_corners(self.slots_dict["Slot 1"]), dtype=np.float32)
        s1_mid_top = (s1_pts[0] + s1_pts[3]) * 0.5
        s1_mid_bot = (s1_pts[1] + s1_pts[2]) * 0.5
        s1_v = s1_mid_bot - s1_mid_top
        s1_vn = s1_v / (np.linalg.norm(s1_v) + 1e-6)
        s1_np = np.array([-s1_vn[1], s1_vn[0]])
        if s1_np[0] < 0:
            s1_np = -s1_np
        s1_ctr = s1_mid_top + 0.50 * np.linalg.norm(s1_v) * s1_vn
        s1_sock_l = s1_ctr + 22.0 * s1_vn - 26.0 * s1_np
        s1_plug_tail = s1_sock_l - 46.0 * s1_np
        wire_pts = np.array([
            [ev1_left[0] - 8, ev1_left[1] + 20],
            [ev1_left[0] - 90, ev1_left[1] + 30],
            [ev1_left[0] - 140, ev1_left[1] + 220],
            [int(s1_plug_tail[0]) - 80, int(s1_plug_tail[1]) + 140],
            [int(s1_plug_tail[0]) - 15, int(s1_plug_tail[1]) + 15],
            [int(s1_plug_tail[0]), int(s1_plug_tail[1])],
        ], dtype=np.int32)
        cv2.polylines(frame, [wire_pts], False, (225, 95, 25), 7, cv2.LINE_AA)
        cv2.line(
            frame,
            (int(round(s1_plug_tail[0])), int(round(s1_plug_tail[1]))),
            (int(round(s1_sock_l[0] + 6.0 * s1_np[0])), int(round(s1_sock_l[1] + 6.0 * s1_np[1]))),
            (22, 22, 26), 11, cv2.LINE_AA
        )

        ev2_left = np.array(evs_dict["Trụ sạc EV 2"][0], dtype=np.int32)
        loose_wire = np.array([
            [ev2_left[0] - 5, ev2_left[1] + 25],
            [ev2_left[0] - 80, ev2_left[1] + 120],
            [ev2_left[0] - 20, ev2_left[1] + 200],
        ], dtype=np.int32)
        cv2.polylines(frame, [loose_wire], False, (225, 95, 25), 7, cv2.LINE_AA)

        c_res = cable_det.detect_cables(frame, self.slots_dict, evs_dict)
        self.assertTrue(c_res["slot_cables"]["Slot 1"]["connected"], "Slot 1 đã cắm dây xanh từ EV 1 phải báo ĐÃ KẾT NỐI")
        self.assertEqual(c_res["slot_cables"]["Slot 1"]["charger"], "Trụ sạc EV 1")
        self.assertFalse(c_res["slot_cables"]["Slot 3"]["connected"], "Xe màu xanh dương ở Slot 3 không cắm dây KHÔNG được báo đã kết nối")
        self.assertFalse(c_res["slot_cables"]["Slot 4"]["connected"], "Dây rơi từ EV 2 chưa cắm vào ô KHÔNG được báo đã kết nối")
        self.assertGreater(len(c_res["connected_contours"]), 0, "Phải trả về contour dây sạc đã kết nối")
        self.assertGreater(len(c_res["unplugged_contours"]), 0, "Phải phân loại dây rơi từ EV 2 là dây chưa kết nối")

        occ_res = self.detector.detect_slots_occupancy(frame, self.slots_dict, cable_mask=c_res["exclusion_mask"])
        self.assertTrue(occ_res["Slot 1"]["occupied"], "Slot 1 vẫn phải nhận diện có xe khi đang cắm dây sạc")
        self.assertEqual(occ_res["Slot 1"]["alignment"], "ALIGNED",
                         f"Xe Slot 1 đỗ đúng + cắm dây sạc KHÔNG được báo lệch vạch, nhận được: {occ_res['Slot 1']['alignment']}")

    def test_15_three_cable_states_none_in_slot_and_connected(self):
        """Kiểm tra đủ 3 trạng thái dây sạc: (1) Chưa đưa vào ô, (2) Đã đưa vào ô nhưng chưa kết nối, (3) Đã kết nối dây"""
        cable_det = EVCableDetector()
        ev_cfg_path = os.path.join(BASE_DIR, "config", "ev_chargers_config.json")
        with open(ev_cfg_path, "r", encoding="utf-8") as f:
            evs_dict = {k: v["points"] for k, v in json.load(f).items()}

        frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)
        for ev_pts in evs_dict.values():
            cv2.polylines(frame, [np.array(ev_pts, dtype=np.int32)], True, (170, 155, 75), 4)

        for s_name, car_col, lat_shift in [
            ("Slot 1", (165, 158, 165), 0.0),
            ("Slot 2", (45, 42, 48), 35.0),
            ("Slot 3", (195, 145, 40), 0.0),
        ]:
            pts = np.array(order_quad_corners(self.slots_dict[s_name]), dtype=np.float32)
            mid_top = (pts[0] + pts[3]) * 0.5
            mid_bot = (pts[1] + pts[2]) * 0.5
            v = mid_bot - mid_top
            v_norm = v / (np.linalg.norm(v) + 1e-6)
            n_perp = np.array([-v_norm[1], v_norm[0]])
            if n_perp[0] < 0:
                n_perp = -n_perp
            slot_ang = np.degrees(np.arctan2(v[1], v[0]))
            ctr = mid_top + 0.50 * np.linalg.norm(v) * v_norm + lat_shift * n_perp
            cv2.fillPoly(frame, [cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (86.0, 180.0), float(slot_ang - 90.0))).astype(np.int32)], car_col)
            win_col = tuple(max(12, int(c * 0.30)) for c in car_col)
            fw = ctr - 30.0 * v_norm
            rw = ctr + 32.0 * v_norm
            cv2.fillPoly(frame, [cv2.boxPoints(((float(fw[0]), float(fw[1])), (62.0, 40.0), float(slot_ang - 90.0))).astype(np.int32)], win_col)
            cv2.fillPoly(frame, [cv2.boxPoints(((float(rw[0]), float(rw[1])), (58.0, 44.0), float(slot_ang - 90.0))).astype(np.int32)], win_col)
            sock_c = ctr + 50.0 * v_norm
            p_sl = tuple(np.round(sock_c - 26.0 * n_perp).astype(int))
            p_sr = tuple(np.round(sock_c + 26.0 * n_perp).astype(int))
            cv2.line(frame, p_sl, p_sr, (22, 22, 26), 12, cv2.LINE_AA)
            cv2.line(frame, p_sr, tuple(np.round(sock_c + 52.0 * n_perp + 10.0 * v_norm).astype(int)), (215, 220, 225), 4, cv2.LINE_AA)

        ev1_left = np.array(evs_dict["Trụ sạc EV 1"][0], dtype=np.int32)
        s1_pts = np.array(order_quad_corners(self.slots_dict["Slot 1"]), dtype=np.float32)
        s1_mt = (s1_pts[0] + s1_pts[3]) * 0.5
        s1_mb = (s1_pts[1] + s1_pts[2]) * 0.5
        s1_v = s1_mb - s1_mt
        s1_vn = s1_v / (np.linalg.norm(s1_v) + 1e-6)
        s1_np = np.array([-s1_vn[1], s1_vn[0]])
        if s1_np[0] < 0:
            s1_np = -s1_np
        s1_ctr = s1_mt + 0.50 * np.linalg.norm(s1_v) * s1_vn
        s1_sock_l = s1_ctr + 50.0 * s1_vn - 26.0 * s1_np
        s1_plug_tail = s1_sock_l - 46.0 * s1_np
        w1 = np.array([
            [ev1_left[0] - 8, ev1_left[1] + 20],
            [ev1_left[0] - 110, ev1_left[1] + 50],
            [ev1_left[0] - 150, ev1_left[1] + 210],
            [int(s1_plug_tail[0]) - 80, int(s1_plug_tail[1]) + 130],
            [int(s1_plug_tail[0]), int(s1_plug_tail[1])],
        ], dtype=np.int32)
        cv2.polylines(frame, [w1], False, (225, 95, 25), 7, cv2.LINE_AA)
        cv2.line(
            frame,
            (int(round(s1_plug_tail[0])), int(round(s1_plug_tail[1]))),
            (int(round(s1_sock_l[0] + 6.0 * s1_np[0])), int(round(s1_sock_l[1] + 6.0 * s1_np[1]))),
            (22, 22, 26), 11, cv2.LINE_AA
        )

        ev1_right = np.array(evs_dict["Trụ sạc EV 1"][3], dtype=np.int32)
        s2_pts = np.array(order_quad_corners(self.slots_dict["Slot 2"]), dtype=np.float32)
        s2_bl = s2_pts[1]
        w2 = np.array([
            [ev1_right[0] + 6, ev1_right[1] + 20],
            [ev1_right[0] + 85, ev1_right[1] + 55],
            [int(s2_bl[0]) + 42, int(s2_bl[1]) + 28],
            [int(s2_bl[0]) + 32, int(s2_bl[1]) - 52],
        ], dtype=np.int32)
        cv2.polylines(frame, [w2], False, (225, 95, 25), 7, cv2.LINE_AA)

        ev2_left = np.array(evs_dict["Trụ sạc EV 2"][0], dtype=np.int32)
        w3 = np.array([
            [ev2_left[0] - 6, ev2_left[1] + 25],
            [ev2_left[0] - 75, ev2_left[1] + 130],
            [ev2_left[0] - 10, ev2_left[1] + 210],
        ], dtype=np.int32)
        cv2.polylines(frame, [w3], False, (225, 95, 25), 7, cv2.LINE_AA)

        c_res = cable_det.detect_cables(frame, self.slots_dict, evs_dict)
        occ_res = self.detector.detect_slots_occupancy(frame, self.slots_dict, cable_mask=c_res["exclusion_mask"])
        c_res = cable_det.verify_car_connections(c_res, occ_res, frame=frame)

        self.assertEqual(c_res["slot_cables"]["Slot 1"]["state"], "CONNECTED", "Slot 1 phải là CONNECTED (Đã kết nối dây)")
        self.assertEqual(c_res["slot_cables"]["Slot 2"]["state"], "IN_SLOT_UNPLUGGED", "Slot 2 dây đã vào ô nhưng chưa chạm xe phải là IN_SLOT_UNPLUGGED")
        self.assertEqual(c_res["slot_cables"]["Slot 3"]["state"], "NONE", "Slot 3 chưa đưa dây vào ô phải là NONE")
        self.assertEqual(c_res["slot_cables"]["Slot 4"]["state"], "NONE", "Slot 4 chưa đưa dây vào ô phải là NONE")
        self.assertGreater(len(c_res["connected_polylines"]), 0, "Phải có đường tâm đơn cho dây CONNECTED")
        self.assertGreater(len(c_res["in_slot_unplugged_polylines"]), 0, "Phải có đường tâm đơn cho dây IN_SLOT_UNPLUGGED")
        self.assertGreater(len(c_res["outside_unplugged_polylines"]), 0, "Phải có đường tâm đơn cho dây OUTSIDE (chưa đưa vào ô)")

    def test_16_wire_touching_car_without_plugging_stays_unplugged(self):
        """Kiểm tra: Dù dây sạc + giắc đen CHẠM VÀO SƯỜN XE nhưng chưa cắm vào ổ cắm thì KHÔNG được tính là CONNECTED"""
        cable_det = EVCableDetector()
        ev_cfg_path = os.path.join(BASE_DIR, "config", "ev_chargers_config.json")
        with open(ev_cfg_path, "r", encoding="utf-8") as f:
            evs_dict = {k: v["points"] for k, v in json.load(f).items()}

        frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)
        for ev_pts in evs_dict.values():
            cv2.polylines(frame, [np.array(ev_pts, dtype=np.int32)], True, (170, 155, 75), 4)

        pts = np.array(order_quad_corners(self.slots_dict["Slot 1"]), dtype=np.float32)
        mt = (pts[0] + pts[3]) * 0.5
        mb = (pts[1] + pts[2]) * 0.5
        v = mb - mt
        vn = v / (np.linalg.norm(v) + 1e-6)
        np_dir = np.array([-vn[1], vn[0]])
        if np_dir[0] < 0:
            np_dir = -np_dir
        slot_ang = np.degrees(np.arctan2(v[1], v[0]))
        ctr = mt + 0.50 * np.linalg.norm(v) * vn
        cv2.fillPoly(frame, [cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (80.0, 175.0), float(slot_ang - 90.0))).astype(np.int32)], (168, 162, 168))
        sock_c = ctr + 32.0 * vn
        cv2.line(frame, tuple(np.round(sock_c - 22.0 * np_dir).astype(int)),
                 tuple(np.round(sock_c + 22.0 * np_dir).astype(int)), (25, 25, 28), 11, cv2.LINE_AA)

        ev1_left = np.array(evs_dict["Trụ sạc EV 1"][0], dtype=np.int32)
        touch_front_side = ctr - 52.0 * vn - 42.0 * np_dir
        plug_tail = touch_front_side - 38.0 * np_dir + 18.0 * vn
        w1 = np.array([
            [ev1_left[0] - 8, ev1_left[1] + 20],
            [ev1_left[0] - 110, ev1_left[1] + 50],
            [ev1_left[0] - 140, ev1_left[1] + 200],
            [int(plug_tail[0]) - 40, int(plug_tail[1]) + 100],
            [int(plug_tail[0]), int(plug_tail[1])],
        ], dtype=np.int32)
        cv2.polylines(frame, [w1], False, (225, 95, 25), 7, cv2.LINE_AA)
        cv2.line(frame, (int(plug_tail[0]), int(plug_tail[1])),
                 (int(touch_front_side[0]), int(touch_front_side[1])), (25, 25, 28), 9, cv2.LINE_AA)

        c_res = cable_det.detect_cables(frame, self.slots_dict, evs_dict)
        occ_res = self.detector.detect_slots_occupancy(frame, self.slots_dict, cable_mask=c_res["exclusion_mask"])
        c_res = cable_det.verify_car_connections(c_res, occ_res, frame=frame)
        self.assertEqual(
            c_res["slot_cables"]["Slot 1"]["state"], "IN_SLOT_UNPLUGGED",
            f"Dây chạm sườn xe nhưng chưa cắm vào ổ cắm KHÔNG được tính CONNECTED! ai_p={c_res['slot_cables']['Slot 1']['ai_prob']:.3f}"
        )

    def test_17_wire_passing_through_other_slot_ignored_only_plug_head_counts(self):
        """Kiểm tra: Dây xanh vắt ngang qua Slot 1 nhưng ĐẦU GIẮC ĐEN nằm trong Slot 2 -> BỎ QUA Slot 1, chỉ nhận diện tại Slot 2"""
        cable_det = EVCableDetector()
        ev_cfg_path = os.path.join(BASE_DIR, "config", "ev_chargers_config.json")
        with open(ev_cfg_path, "r", encoding="utf-8") as f:
            evs_dict = {k: v["points"] for k, v in json.load(f).items()}

        frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)
        for ev_pts in evs_dict.values():
            cv2.polylines(frame, [np.array(ev_pts, dtype=np.int32)], True, (170, 155, 75), 4)

        car_centers = {}
        car_axes = {}
        for s_name, car_col in [("Slot 1", (65, 95, 145)), ("Slot 2", (165, 158, 165))]:
            pts = np.array(order_quad_corners(self.slots_dict[s_name]), dtype=np.float32)
            mt = (pts[0] + pts[3]) * 0.5
            mb = (pts[1] + pts[2]) * 0.5
            v = mb - mt
            vn = v / (np.linalg.norm(v) + 1e-6)
            np_dir = np.array([-vn[1], vn[0]])
            if np_dir[0] < 0:
                np_dir = -np_dir
            slot_ang = np.degrees(np.arctan2(v[1], v[0]))
            ctr = mt + 0.50 * np.linalg.norm(v) * vn
            car_centers[s_name] = ctr
            car_axes[s_name] = (vn, np_dir)
            cv2.fillPoly(frame, [cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (86.0, 180.0), float(slot_ang - 90.0))).astype(np.int32)], car_col)
            win_col = tuple(max(12, int(c * 0.30)) for c in car_col)
            cv2.fillPoly(frame, [cv2.boxPoints(((float((ctr - 30.0 * vn)[0]), float((ctr - 30.0 * vn)[1])), (62.0, 40.0), float(slot_ang - 90.0))).astype(np.int32)], win_col)
            cv2.fillPoly(frame, [cv2.boxPoints(((float((ctr + 32.0 * vn)[0]), float((ctr + 32.0 * vn)[1])), (58.0, 44.0), float(slot_ang - 90.0))).astype(np.int32)], win_col)
            sock_c = ctr + 50.0 * vn
            p_sl = tuple(np.round(sock_c - 26.0 * np_dir).astype(int))
            p_sr = tuple(np.round(sock_c + 26.0 * np_dir).astype(int))
            cv2.line(frame, p_sl, p_sr, (22, 22, 26), 12, cv2.LINE_AA)
            cv2.line(frame, p_sr, tuple(np.round(sock_c + 52.0 * np_dir + 10.0 * vn).astype(int)), (215, 220, 225), 4, cv2.LINE_AA)

        ev1_left = np.array(evs_dict["Trụ sạc EV 1"][0], dtype=np.int32)
        s1_pts = np.array(order_quad_corners(self.slots_dict["Slot 1"]), dtype=np.float32)
        s1_pass_pt = s1_pts[1] * 0.35 + s1_pts[2] * 0.65 - np.array([0.0, 35.0])
        s2_vn, s2_np = car_axes["Slot 2"]
        s2_sock_l = car_centers["Slot 2"] + 50.0 * s2_vn - 26.0 * s2_np
        s2_plug_tail = s2_sock_l - 46.0 * s2_np

        wire_cross = np.array([
            [ev1_left[0] - 6, ev1_left[1] + 16],
            [ev1_left[0] - 90, ev1_left[1] + 40],
            [int(s1_pass_pt[0]) - 60, int(s1_pass_pt[1]) + 15],
            [int(s1_pass_pt[0]), int(s1_pass_pt[1])],
            [int(s2_plug_tail[0]) - 45, int(s2_plug_tail[1]) + 65],
            [int(s2_plug_tail[0]), int(s2_plug_tail[1])],
        ], dtype=np.int32)
        cv2.polylines(frame, [wire_cross], False, (225, 95, 25), 7, cv2.LINE_AA)
        cv2.line(
            frame,
            (int(round(s2_plug_tail[0])), int(round(s2_plug_tail[1]))),
            (int(round(s2_sock_l[0] + 6.0 * s2_np[0])), int(round(s2_sock_l[1] + 6.0 * s2_np[1]))),
            (22, 22, 26), 11, cv2.LINE_AA
        )

        c_res = cable_det.detect_cables(frame, self.slots_dict, evs_dict)
        occ_res = self.detector.detect_slots_occupancy(frame, self.slots_dict, cable_mask=c_res["exclusion_mask"])
        c_res = cable_det.verify_car_connections(c_res, occ_res, frame=frame)

        self.assertEqual(
            c_res["slot_cables"]["Slot 1"]["state"], "NONE",
            f"Dây xanh chỉ vướng/vắt ngang qua Slot 1 (đầu giắc đen ở Slot 2) PHẢI BỎ QUA Slot 1 -> NONE! Nhận được: {c_res['slot_cables']['Slot 1']['state']}"
        )
        self.assertEqual(
            c_res["slot_cables"]["Slot 2"]["state"], "CONNECTED",
            f"Đầu giắc đen cắm khít trong Slot 2 phải báo CONNECTED! Nhận được: {c_res['slot_cables']['Slot 2']}"
        )
        self.assertIsNotNone(c_res["slot_cables"]["Slot 2"].get("plug_bbox"), "Phải định vị được khung đầu giắc đen tại Slot 2")
        self.assertGreater(len(c_res.get("plug_markers", [])), 0, "Phải xuất danh sách marker đầu giắc đen cho OSD")
        self.assertEqual(occ_res["Slot 1"]["alignment"], "ALIGNED", "Xe Slot 1 bị dây vắt qua vẫn không bị báo lệch giả nhờ exclusion_mask")
        ports_by_slot = {pm["slot"]: pm for pm in c_res.get("port_markers", [])}
        self.assertIn("Slot 2", ports_by_slot, "Phải nhận diện được CỔNG SẠC màu đen trên nóc xe Slot 2")
        self.assertEqual(ports_by_slot["Slot 2"]["state"], "CONNECTED", "Cổng sạc Slot 2 đang cắm súng sạc phải báo CONNECTED")
        if "Slot 1" in ports_by_slot:
            self.assertEqual(ports_by_slot["Slot 1"]["state"], "READY", "Cổng sạc Slot 1 chưa cắm súng sạc phải báo READY")

    def test_18_ev_charger_immune_to_letter_E_touching_border(self):
        """Kiểm tra: Trụ sạc EV 1 không bao giờ bị co cạnh trái bám nhầm vào chữ 'E' khi chữ E chạm sát viền"""
        syn = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        ev1_gt = np.array([[750, 740], [744, 800], [944, 816], [950, 756]], dtype=np.int32)
        cv2.polylines(syn, [ev1_gt], True, (185, 178, 55), 7, cv2.LINE_AA)
        cv2.line(syn, (805, 744), (805, 805), (125, 42, 18), 8, cv2.LINE_AA)
        cv2.line(syn, (805, 754), (835, 756), (125, 42, 18), 7, cv2.LINE_AA)
        cv2.line(syn, (805, 775), (830, 777), (125, 42, 18), 7, cv2.LINE_AA)
        cv2.line(syn, (805, 796), (835, 798), (125, 42, 18), 7, cv2.LINE_AA)
        cv2.line(syn, (852, 755), (866, 802), (125, 42, 18), 7, cv2.LINE_AA)
        cv2.line(syn, (882, 757), (866, 802), (125, 42, 18), 7, cv2.LINE_AA)

        evs = auto_detect_ev_chargers(syn, None)
        self.assertIn("Trụ sạc EV 1", evs)
        det = np.array(order_quad_corners(evs["Trụ sạc EV 1"]), dtype=np.float32)
        gt = np.array(order_quad_corners(ev1_gt), dtype=np.float32)
        max_err = float(np.max(np.linalg.norm(det - gt, axis=1)))
        self.assertLess(max_err, 6.0, f"Trụ sạc EV 1 bị hút lệch vào chữ E! sai số tối đa={max_err:.2f}px, det={evs['Trụ sạc EV 1']}")

    def test_19_state_stabilizer_blocks_flicker_and_alternating_jitter(self):
        """Kiểm tra bộ lọc chống nhảy trạng thái: miễn nhiễm nhiễu 1-2 frame và dao động xen kẽ A-B-A-B."""
        stab = SlotStateStabilizer()
        t = 10.0

        def _mk(occ, align="ALIGNED", cable="NONE", ang=5.0, dist=15.0, prob=0.0):
            return {
                "Slot 1": {
                    "occupied": occ,
                    "alignment": align if occ else "NONE",
                    "confidence": 0.95,
                    "ang_dev": ang,
                    "min_boundary_dist": dist,
                    "cable_state": cable,
                    "cable_connected": (cable == "CONNECTED" and occ),
                    "cable_charger": "Trụ sạc EV 1" if cable == "CONNECTED" else None,
                    "cable_confidence": 0.9 if cable == "CONNECTED" else 0.0,
                    "cable_ai_prob": prob,
                    "cable_in_slot": cable != "NONE",
                    "cable_touches_car": cable == "CONNECTED",
                }
            }

        out = stab.update(_mk(True, "ALIGNED", "NONE"), now=t)
        self.assertTrue(out["Slot 1"]["occupied"])
        self.assertEqual(out["Slot 1"]["alignment"], "ALIGNED")

        for _ in range(2):
            t += 0.10
            out = stab.update(_mk(False, "NONE", "NONE"), now=t)
            self.assertTrue(out["Slot 1"]["occupied"], "Nhiễu 1-2 frame mất xe không được làm nhảy trạng thái occupied")

        for i in range(10):
            t += 0.10
            if i % 2 == 0:
                out = stab.update(_mk(True, "MISALIGNED", "NONE", ang=10.0, dist=-2.0), now=t)
            else:
                out = stab.update(_mk(True, "ALIGNED", "NONE", ang=6.0, dist=12.0), now=t)
            self.assertEqual(out["Slot 1"]["alignment"], "ALIGNED", "Dao động xen kẽ A-B-A-B không được làm nhấp nháy alignment")

        for _ in range(5):
            t += 0.12
            out = stab.update(_mk(True, "MISALIGNED", "NONE", ang=52.0, dist=-8.0), now=t)
        self.assertEqual(out["Slot 1"]["alignment"], "MISALIGNED", "Xe lệch thật sự liên tục phải chuyển sang MISALIGNED")

    def test_20_state_stabilizer_hysteresis_alignment_and_cable(self):
        """Kiểm tra Hysteresis: dao động sát ngưỡng góc 20° và ngưỡng AI cắm sạc 0.62 không làm nhảy trạng thái"""
        stab = SlotStateStabilizer()
        t = 100.0

        def _mk(align, ang, cable, prob, touches=True):
            return {
                "Slot 2": {
                    "occupied": True,
                    "alignment": align,
                    "confidence": 0.96,
                    "ang_dev": ang,
                    "min_boundary_dist": 14.0,
                    "cable_state": cable,
                    "cable_connected": (cable == "CONNECTED"),
                    "cable_charger": "Trụ sạc EV 1" if cable == "CONNECTED" else None,
                    "cable_confidence": 0.92 if cable == "CONNECTED" else 0.0,
                    "cable_ai_prob": prob,
                    "cable_in_slot": cable != "NONE",
                    "cable_touches_car": touches,
                }
            }

        out = stab.update(_mk("ALIGNED", 18.0, "CONNECTED", 0.78), now=t)
        self.assertEqual(out["Slot 2"]["alignment"], "ALIGNED")
        self.assertEqual(out["Slot 2"]["cable_state"], "CONNECTED")

        for i in range(12):
            t += 0.10
            ang = 20.8 if (i % 2 == 0) else 19.5
            raw_align = "TILTED" if ang >= 20.0 else "ALIGNED"
            prob = 0.56 if (i % 2 == 0) else 0.63
            raw_cable = "CONNECTED" if prob >= 0.62 else "IN_SLOT_UNPLUGGED"
            out = stab.update(_mk(raw_align, ang, raw_cable, prob, touches=True), now=t)
            self.assertEqual(out["Slot 2"]["alignment"], "ALIGNED", "Dao động sát ngưỡng 20° phải được Hysteresis giữ yên ALIGNED")
            self.assertEqual(out["Slot 2"]["cable_state"], "CONNECTED", "Dao động ai_prob quanh 0.62 phải được Hysteresis giữ yên CONNECTED")
            self.assertEqual(out["Slot 2"]["cable_charger"], "Trụ sạc EV 1", "Metadata trụ sạc không được mất khi đang giữ CONNECTED")

        for _ in range(6):
            t += 0.12
            out = stab.update(_mk("ALIGNED", 10.0, "IN_SLOT_UNPLUGGED", 0.10, touches=False), now=t)
        self.assertEqual(out["Slot 2"]["cable_state"], "IN_SLOT_UNPLUGGED", "Khi rút sạc thật phải chuyển sang IN_SLOT_UNPLUGGED")

    def test_21_state_stabilizer_motion_freeze_and_settling_cooldown(self):
        """Kiểm tra đóng băng khi có chuyển động (tay lướt qua/xe đang chạy) + thời gian chờ ổn định sau khi dừng"""
        stab = SlotStateStabilizer()
        t = 200.0
        base_ok = {
            "Slot 1": {
                "occupied": True, "alignment": "ALIGNED", "confidence": 0.95,
                "ang_dev": 5.0, "min_boundary_dist": 12.0,
                "cable_state": "CONNECTED", "cable_connected": True,
                "cable_charger": "Trụ sạc EV 1", "cable_confidence": 0.90,
                "cable_ai_prob": 0.85, "cable_in_slot": True, "cable_touches_car": True,
            }
        }
        glitch_empty = {
            "Slot 1": {
                "occupied": False, "alignment": "NONE", "confidence": 0.90,
                "cable_state": "NONE", "cable_connected": False,
                "cable_charger": None, "cable_confidence": 0.0,
                "cable_ai_prob": 0.0, "cable_in_slot": False, "cable_touches_car": False,
            }
        }

        out = stab.update(base_ok, motion_ratios={"Slot 1": 0.0}, now=t)
        self.assertTrue(out["Slot 1"]["occupied"])
        self.assertEqual(out["Slot 1"]["cable_state"], "CONNECTED")

        for _ in range(5):
            t += 0.10
            out = stab.update(glitch_empty, motion_ratios={"Slot 1": 0.12}, now=t)
            self.assertTrue(out["Slot 1"]["occupied"])
            self.assertEqual(out["Slot 1"]["cable_state"], "CONNECTED")

        for _ in range(3):
            t += 0.10
            out = stab.update(glitch_empty, motion_ratios={"Slot 1": 0.01}, now=t)
            self.assertTrue(out["Slot 1"]["occupied"])
            self.assertEqual(out["Slot 1"]["cable_state"], "CONNECTED")

        for _ in range(6):
            t += 0.12
            out = stab.update(glitch_empty, motion_ratios={"Slot 1": 0.005}, now=t)
        self.assertFalse(out["Slot 1"]["occupied"], "Sau khi đứng yên và trống liên tục phải chuyển về occupied=False")
        self.assertEqual(out["Slot 1"]["cable_state"], "NONE")

    def test_22_state_stabilizer_osd_sync_and_marker_grace(self):
        """Kiểm tra đồng bộ OSD dây/súng/cổng sạc theo trạng thái đã chốt và giữ tạm marker trong grace period"""
        stab = SlotStateStabilizer()
        t = 300.0
        committed_conn = {
            "Slot 1": {
                "occupied": True, "alignment": "ALIGNED",
                "cable_state": "CONNECTED", "cable_connected": True,
                "cable_charger": "Trụ sạc EV 1",
            }
        }
        dummy_line = [np.array([[100, 100], [200, 200]], dtype=np.int32)]

        raw_cable_flicker = {
            "slot_cables": {"Slot 1": {"state": "IN_SLOT_UNPLUGGED", "plug_point": (200, 200)}},
            "plug_markers": [{"state": "IN_SLOT_UNPLUGGED", "slot": "Slot 1", "charger": "Trụ sạc EV 1", "plug_point": (200, 200), "plug_bbox": (190, 190, 210, 210)}],
            "port_markers": [{"slot": "Slot 1", "state": "READY", "port_point": (202, 198), "port_bbox": (192, 188, 212, 208)}],
            "_components_meta": [{"target_slot": "Slot 1", "polylines": dummy_line, "slot_entries": [{"slot_name": "Slot 1"}]}],
        }
        osd = stab.stabilize_cable_osd(raw_cable_flicker, committed_conn, now=t)
        self.assertEqual(osd["plug_markers"][0]["state"], "CONNECTED", "OSD súng sạc phải đồng bộ theo committed CONNECTED")
        self.assertEqual(osd["port_markers"][0]["state"], "CONNECTED", "OSD cổng sạc phải đồng bộ theo committed CONNECTED")
        self.assertEqual(len(osd["connected"]), 1, "Màu dây sạc phải nằm trong nhóm connected theo trạng thái đã chốt")
        self.assertEqual(len(osd["in_slot_unplugged"]), 0)

        raw_cable_drop = {
            "slot_cables": {}, "plug_markers": [], "port_markers": [], "_components_meta": []
        }
        osd2 = stab.stabilize_cable_osd(raw_cable_drop, committed_conn, now=t + 0.15)
        self.assertEqual(len(osd2["plug_markers"]), 1, "Trong grace period 0.35s phải giữ marker súng sạc chống chớp tắt")
        self.assertEqual(len(osd2["port_markers"]), 1, "Trong grace period 0.35s phải giữ marker cổng sạc chống chớp tắt")

        osd3 = stab.stabilize_cable_osd(raw_cable_drop, committed_conn, now=t + 0.50)
        self.assertEqual(len(osd3["plug_markers"]), 0)
        self.assertEqual(len(osd3["port_markers"]), 0)

    def test_23_slot_full_enclosure_validator_and_tight_border_snap(self):
        """Kiểm tra: (1) Loại bỏ triệt để khung co thụt/không bao trọn ô, (2) 4 ô trên ảnh thực tế bám khít 100% tim vạch"""
        syn = np.full((600, 600), 215, dtype=np.uint8)
        true_quad = np.array([[150, 120], [130, 400], [430, 400], [410, 120]], dtype=np.int32)
        cv2.polylines(syn, [true_quad], True, 55, 6, cv2.LINE_AA)
        bg = cv2.GaussianBlur(syn.astype(np.float32), (31, 31), 0)
        ink = np.clip(bg - syn.astype(np.float32), 0.0, 255.0)

        ok_true, _, m_true = evaluate_slot_enclosure(true_quad.astype(np.float32).tolist(), ink, (0, 0))
        self.assertTrue(ok_true, f"Khung trùng khít vạch đen phải hợp lệ: {m_true}")
        self.assertEqual(m_true["unenclosed_edges"], [])

        shrunk_quad = np.array([[150, 120], [130, 400], [421, 400], [401, 120]], dtype=np.float32)
        ok_shrunk, _, m_shrunk = evaluate_slot_enclosure(shrunk_quad.tolist(), ink, (0, 0))
        self.assertFalse(ok_shrunk, f"Khung có cạnh phải thụt vào trong 9px PHẢI bị loại bỏ! metrics={m_shrunk}")
        self.assertGreater(len(m_shrunk["unenclosed_edges"]), 0)

        corner_cut_quad = np.array([[150, 120], [130, 400], [418, 396], [410, 120]], dtype=np.float32)
        ok_corner, _, m_corner = evaluate_slot_enclosure(corner_cut_quad.tolist(), ink, (0, 0))
        self.assertFalse(ok_corner, f"Khung hở góc dưới phải vào nền trắng PHẢI bị loại bỏ! metrics={m_corner}")

        snap_dir = os.path.join(BASE_DIR, "snapshots")
        for fname in ["camera_current_live.jpg", "camera_live_right_now.jpg"]:
            fpath = os.path.join(snap_dir, fname)
            if not os.path.exists(fpath):
                continue
            img = cv2.imread(fpath)
            self.assertIsNotNone(img)
            det = auto_detect_parking_slots(img, allow_fallback=False)
            self.assertEqual(len(det), 4, f"{fname} phải nhận diện trọn vẹn 4 ô hợp lệ")
            g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
            ink_real = np.clip(cv2.GaussianBlur(g, (31, 31), 0) - g, 0.0, 255.0)
            for s_name, pts in det.items():
                ok_s, _, ms = evaluate_slot_enclosure(pts, ink_real, (0, 0))
                self.assertTrue(ok_s, f"{fname} {s_name} không đạt kiểm định bao trọn ô: {ms}")
                self.assertGreaterEqual(ms["min_cov"], 0.85, f"{fname} {s_name} bám vạch chưa đủ khít: {ms}")

    def test_24_port_and_gun_only_active_when_car_aligned(self):
        """Kiểm tra: Bài toán nhận diện CỔNG SẠC và SÚNG SẠC chỉ thực thi khi xe đã đỗ đúng ô (ALIGNED)"""
        cable_det = EVCableDetector()
        ev_cfg_path = os.path.join(BASE_DIR, "config", "ev_chargers_config.json")
        with open(ev_cfg_path, "r", encoding="utf-8") as f:
            evs_dict = {k: v["points"] for k, v in json.load(f).items()}

        frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)
        for ev_pts in evs_dict.values():
            cv2.polylines(frame, [np.array(ev_pts, dtype=np.int32)], True, (170, 155, 75), 4)

        ev1_left = np.array(evs_dict["Trụ sạc EV 1"][0], dtype=np.int32)
        for s_name, overhang, col in [("Slot 1", 10.0, (165, 158, 165)), ("Slot 2", 42.0, (165, 158, 165))]:
            pts = np.array(order_quad_corners(self.slots_dict[s_name]), dtype=np.float32)
            mt, mb = (pts[0] + pts[3]) * 0.5, (pts[1] + pts[2]) * 0.5
            v = mb - mt
            vn = v / (np.linalg.norm(v) + 1e-6)
            np_dir = np.array([-vn[1], vn[0]])
            if np_dir[0] < 0:
                np_dir = -np_dir
            slot_ang = np.degrees(np.arctan2(v[1], v[0]))
            top_pt = mt - overhang * vn
            ctr = top_pt + 90.0 * vn
            cv2.fillPoly(frame, [cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (86.0, 180.0), float(slot_ang - 90.0))).astype(np.int32)], col)
            sock_c = ctr + 50.0 * vn
            p_sl = sock_c - 26.0 * np_dir
            p_sr = sock_c + 26.0 * np_dir
            cv2.line(frame, tuple(np.round(p_sl).astype(int)), tuple(np.round(p_sr).astype(int)), (22, 22, 26), 12, cv2.LINE_AA)
            plug_tail = p_sl - 44.0 * np_dir
            w_pts = np.array([
                [ev1_left[0] - 6, ev1_left[1] + 20],
                [int(plug_tail[0]) - 25, int(plug_tail[1]) + 80],
                [int(plug_tail[0]), int(plug_tail[1])],
            ], dtype=np.int32)
            cv2.polylines(frame, [w_pts], False, (225, 95, 25), 7, cv2.LINE_AA)
            cv2.line(frame, tuple(np.round(plug_tail).astype(int)), tuple(np.round(p_sl + 6.0 * np_dir).astype(int)), (22, 22, 26), 11, cv2.LINE_AA)

        c_raw = cable_det.detect_cables(frame, self.slots_dict, evs_dict)
        occ_res = self.detector.detect_slots_occupancy(frame, self.slots_dict, cable_mask=c_raw["exclusion_mask"])
        self.assertEqual(occ_res["Slot 1"]["alignment"], "ALIGNED")
        self.assertEqual(occ_res["Slot 2"]["alignment"], "MISALIGNED")

        c_verified = cable_det.verify_car_connections(c_raw, occ_res, frame=frame)
        port_slots = {pm["slot"] for pm in c_verified["port_markers"]}
        plug_slots = {mk["slot"] for mk in c_verified["plug_markers"] if mk.get("slot") is not None}
        self.assertIn("Slot 1", port_slots, "Slot 1 đỗ đúng phải được nhận diện CỔNG SẠC")
        self.assertNotIn("Slot 2", port_slots, "Slot 2 đỗ lệch KHÔNG được nhận diện CỔNG SẠC")
        self.assertNotIn("Slot 2", plug_slots, "Slot 2 đỗ lệch KHÔNG được nhận diện SÚNG SẠC")
        self.assertEqual(c_verified["slot_cables"]["Slot 2"]["state"], "NONE")

        c_raw2 = cable_det.detect_cables(frame, self.slots_dict, evs_dict)
        occ_none_aligned = {k: dict(v) for k, v in occ_res.items()}
        occ_none_aligned["Slot 1"]["alignment"] = "MISALIGNED"
        c_empty = cable_det.verify_car_connections(c_raw2, occ_none_aligned, frame=frame)
        self.assertEqual(len(c_empty["port_markers"]), 0, "Không có xe đỗ đúng -> KHÔNG được xuất port_markers")
        self.assertEqual(len(c_empty["plug_markers"]), 0, "Không có xe đỗ đúng -> KHÔNG được xuất plug_markers")
        for s_name in self.slots_dict:
            self.assertEqual(c_empty["slot_cables"][s_name]["state"], "NONE")

        stab = SlotStateStabilizer()
        t = 500.0
        aligned_raw = {
            "Slot 1": {
                "occupied": True, "alignment": "ALIGNED", "confidence": 0.96,
                "ang_dev": 4.0, "min_boundary_dist": 12.0,
                "cable_state": "CONNECTED", "cable_connected": True,
                "cable_charger": "Trụ sạc EV 1", "cable_confidence": 0.92,
                "cable_ai_prob": 0.88, "cable_in_slot": True, "cable_touches_car": True,
            }
        }
        out_ok = stab.update(aligned_raw, now=t)
        self.assertEqual(out_ok["Slot 1"]["cable_state"], "CONNECTED")
        osd_ok = stab.stabilize_cable_osd(c_verified, out_ok, now=t)
        self.assertGreater(len(osd_ok["port_markers"]), 0)

        mis_raw = {
            "Slot 1": {
                "occupied": True, "alignment": "MISALIGNED", "confidence": 0.96,
                "ang_dev": 50.0, "min_boundary_dist": -10.0,
                "cable_state": "NONE", "cable_connected": False,
                "cable_charger": None, "cable_confidence": 0.0,
                "cable_ai_prob": 0.0, "cable_in_slot": False, "cable_touches_car": False,
            }
        }
        for _ in range(6):
            t += 0.12
            out_mis = stab.update(mis_raw, now=t)
        self.assertEqual(out_mis["Slot 1"]["alignment"], "MISALIGNED")
        self.assertEqual(out_mis["Slot 1"]["cable_state"], "NONE")
        osd_mis = stab.stabilize_cable_osd(c_verified, out_mis, now=t)
        self.assertEqual(len(osd_mis["port_markers"]), 0, "Khi không còn xe đỗ đúng phải xóa sạch OSD cổng sạc")
        self.assertEqual(len(osd_mis["plug_markers"]), 0, "Khi không còn xe đỗ đúng phải xóa sạch OSD súng sạc")

    def test_25_port_rear_both_directions_pin_disappear_fixed_wire_and_5A(self):
        """Kiểm tra đủ 5 quy tắc thực tế: (1+2B) Cổng sạc phía hậu cả tiến/lùi + dây nhiều màu."""
        cable_det = EVCableDetector()
        ev_cfg_path = os.path.join(BASE_DIR, "config", "ev_chargers_config.json")
        with open(ev_cfg_path, "r", encoding="utf-8") as f:
            evs_dict = {k: v["points"] for k, v in json.load(f).items()}

        frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)
        for ev_pts in evs_dict.values():
            cv2.polylines(frame, [np.array(ev_pts, dtype=np.int32)], True, (170, 155, 75), 4)

        port_gt_y = {}
        for s_name, rear_sign, wire_bgr in [
            ("Slot 1", +1.0, (40, 45, 215)),
            ("Slot 2", -1.0, (35, 205, 235)),
        ]:
            pts = np.array(order_quad_corners(self.slots_dict[s_name]), dtype=np.float32)
            mt, mb = (pts[0] + pts[3]) * 0.5, (pts[1] + pts[2]) * 0.5
            v = mb - mt
            vn = v / (np.linalg.norm(v) + 1e-6)
            np_dir = np.array([-vn[1], vn[0]])
            if np_dir[0] < 0:
                np_dir = -np_dir
            slot_ang = np.degrees(np.arctan2(v[1], v[0]))
            ctr = mt + 0.50 * np.linalg.norm(v) * vn
            cv2.fillPoly(frame, [cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (86.0, 180.0), float(slot_ang - 90.0))).astype(np.int32)], (175, 175, 178))
            sock_c = ctr + (48.0 * rear_sign) * vn
            port_gt_y[s_name] = float(sock_c[1])
            p_sl = sock_c - 26.0 * np_dir
            p_sr = sock_c + 26.0 * np_dir
            cv2.line(frame, tuple(np.round(p_sl).astype(int)), tuple(np.round(p_sr).astype(int)), (18, 18, 22), 12, cv2.LINE_AA)
            cv2.line(frame, tuple(np.round(p_sr).astype(int)), tuple(np.round(p_sr + 22.0 * np_dir + 14.0 * vn).astype(int)), wire_bgr, 5, cv2.LINE_AA)

        ev1_l = np.array(evs_dict["Trụ sạc EV 1"][0], dtype=np.int32)
        out_wire = np.array([[ev1_l[0] - 8, ev1_l[1] + 20], [ev1_l[0] - 90, ev1_l[1] + 130], [ev1_l[0] - 40, ev1_l[1] + 200]], dtype=np.int32)
        cv2.polylines(frame, [out_wire], False, (225, 95, 25), 7, cv2.LINE_AA)
        cv2.line(frame, (ev1_l[0] - 40, ev1_l[1] + 200), (ev1_l[0] - 10, ev1_l[1] + 205), (20, 20, 24), 10, cv2.LINE_AA)

        c_raw = cable_det.detect_cables(frame, self.slots_dict, evs_dict)
        occ_res = self.detector.detect_slots_occupancy(frame, self.slots_dict, cable_mask=c_raw["exclusion_mask"])
        c_ver = cable_det.verify_car_connections(c_raw, occ_res, frame=frame)
        ports_by_slot = {pm["slot"]: pm for pm in c_ver["port_markers"]}
        self.assertIn("Slot 1", ports_by_slot, "Slot 1 đỗ tiến phải nhận diện được CỔNG SẠC phía hậu dưới")
        self.assertIn("Slot 2", ports_by_slot, "Slot 2 đỗ lùi phải nhận diện được CỔNG SẠC phía hậu trên")
        self.assertLess(abs(ports_by_slot["Slot 1"]["port_point"][1] - port_gt_y["Slot 1"]), 28.0)
        self.assertLess(abs(ports_by_slot["Slot 2"]["port_point"][1] - port_gt_y["Slot 2"]), 28.0)
        self.assertEqual(len(c_ver["plug_markers"]), 0, "Quy tắc 5A: Súng sạc nằm NGOÀI Ô không được hiển thị marker [SUNG SAC]")

        frame_pin = frame.copy()
        pts1 = np.array(order_quad_corners(self.slots_dict["Slot 1"]), dtype=np.float32)
        mt1, mb1 = (pts1[0] + pts1[3]) * 0.5, (pts1[1] + pts1[2]) * 0.5
        vn1 = (mb1 - mt1) / (np.linalg.norm(mb1 - mt1) + 1e-6)
        np1 = np.array([-vn1[1], vn1[0]])
        if np1[0] < 0:
            np1 = -np1
        ctr1 = mt1 + 0.50 * np.linalg.norm(mb1 - mt1) * vn1
        sock1_l = ctr1 + 48.0 * vn1 - 26.0 * np1
        gun_nose = sock1_l - 18.0 * np1
        gun_tail = gun_nose - 36.0 * np1
        w_pin = np.array([[ev1_l[0] - 8, ev1_l[1] + 20], [int(gun_tail[0]) - 35, int(gun_tail[1]) + 80], [int(gun_tail[0]), int(gun_tail[1])]], dtype=np.int32)
        cv2.polylines(frame_pin, [w_pin], False, (225, 95, 25), 7, cv2.LINE_AA)
        cv2.line(frame_pin, tuple(np.round(gun_tail).astype(int)), tuple(np.round(gun_nose).astype(int)), (20, 20, 24), 10, cv2.LINE_AA)
        cv2.line(frame_pin, tuple(np.round(gun_nose).astype(int)), tuple(np.round(sock1_l - 2.0 * np1).astype(int)), (185, 190, 195), 2, cv2.LINE_AA)

        c_pin = cable_det.detect_cables(frame_pin, self.slots_dict, evs_dict)
        occ_pin = self.detector.detect_slots_occupancy(frame_pin, self.slots_dict, cable_mask=c_pin["exclusion_mask"])
        c_pin = cable_det.verify_car_connections(c_pin, occ_pin, frame=frame_pin)
        self.assertEqual(
            c_pin["slot_cables"]["Slot 1"]["state"], "IN_SLOT_UNPLUGGED",
            f"Khi còn khe hở lộ đầu kim kim loại giữa súng và cổng sạc PHẢI giữ IN_SLOT_UNPLUGGED! got={c_pin['slot_cables']['Slot 1']}"
        )
        self.assertTrue(c_pin["slot_cables"]["Slot 1"].get("pin_visible", False), "Phải phát hiện pin_visible=True khi còn lộ đầu kim")

        stab = SlotStateStabilizer()
        t = 600.0

        def _mk_s(c_state, pt, pin_vis=False):
            return {
                "Slot 1": {
                    "occupied": True, "alignment": "ALIGNED", "confidence": 0.96,
                    "ang_dev": 3.0, "min_boundary_dist": 14.0,
                    "cable_state": c_state, "cable_connected": (c_state == "CONNECTED"),
                    "cable_charger": "Trụ sạc EV 1", "cable_confidence": 0.92,
                    "cable_ai_prob": 0.88 if c_state == "CONNECTED" else 0.30,
                    "cable_in_slot": True, "cable_touches_car": True,
                    "cable_plug_point": pt,
                    "cable_pin_visible": pin_vis,
                    "cable_pin_disappeared": not pin_vis,
                }
            }

        out = stab.update(_mk_s("IN_SLOT_UNPLUGGED", [600, 600], pin_vis=True), now=t)
        self.assertEqual(out["Slot 1"]["cable_state"], "IN_SLOT_UNPLUGGED")

        for i in range(6):
            t += 0.10
            out = stab.update(_mk_s("CONNECTED", [600 + (i + 1) * 15, 600], pin_vis=False), now=t)
            self.assertEqual(out["Slot 1"]["cable_state"], "IN_SLOT_UNPLUGGED", "Dây chưa cố định (đang di chuyển) không được chốt CONNECTED")

        for i in range(6):
            t += 0.12
            out = stab.update(_mk_s("CONNECTED", [690 + (i % 2), 600], pin_vis=False), now=t)
        self.assertEqual(out["Slot 1"]["cable_state"], "CONNECTED", "Khi đầu kim biến mất và dây đã cố định PHẢI chốt CONNECTED")

    def test_26_slot4_front_parallax_does_not_trap_misaligned(self):
        """Kiểm tra: Xe đỗ gọn trong Slot 4 KHÔNG bao giờ bị kẹt MISALIGNED"""
        frame_ok = self._create_car_frame("Slot 4", overhang_px=15.0)
        res_ok = self.detector.detect_slots_occupancy(frame_ok, self.slots_dict)["Slot 4"]
        self.assertEqual(res_ok["alignment"], "ALIGNED")
        self.assertIn("min_tol_margin", res_ok)
        self.assertGreater(res_ok["min_tol_margin"], 5.0, f"Xe trong dung sai phải có min_tol_margin dương rõ rệt: {res_ok}")

        stab = SlotStateStabilizer()
        t = 700.0
        mis_frame = {
            "Slot 4": {
                "occupied": True, "alignment": "MISALIGNED", "confidence": 0.98,
                "ang_dev": 6.0, "min_boundary_dist": -42.0, "min_tol_margin": -5.0,
                "cable_state": "NONE", "cable_connected": False,
            }
        }
        out = stab.update(mis_frame, now=t)
        self.assertEqual(out["Slot 4"]["alignment"], "MISALIGNED")

        aligned_parallax_frame = {
            "Slot 4": {
                "occupied": True, "alignment": "ALIGNED", "confidence": 0.99,
                "ang_dev": 3.2, "min_boundary_dist": -7.0, "min_tol_margin": 33.0,
                "cable_state": "NONE", "cable_connected": False,
            }
        }
        for _ in range(7):
            t += 0.12
            out = stab.update(aligned_parallax_frame, now=t)
        self.assertEqual(
            out["Slot 4"]["alignment"], "ALIGNED",
            f"Xe nằm hoàn toàn trong Slot 4 (min_tol_margin=+33px) phải thoát khỏi MISALIGNED về ALIGNED! got={out['Slot 4']['alignment']}"
        )

    def test_27_port_at_tail_bumper_never_confused_with_windshield_or_rear_window(self):
        """Kiểm tra: Cổng sạc gắn sát đuôi xe (cản sau) TUYỆT ĐỐI không bị nhầm sang kính lái trước."""
        from core.cable_detector import _detect_car_charging_port
        frame = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)

        for slot_name, tail_sign in [("Slot 4", +1.0), ("Slot 3", -1.0)]:
            pts = np.array(order_quad_corners(self.slots_dict[slot_name]), dtype=np.float32)
            mt, mb = (pts[0] + pts[3]) * 0.5, (pts[1] + pts[2]) * 0.5
            v = mb - mt
            vn = v / (np.linalg.norm(v) + 1e-6)
            np_dir = np.array([-vn[1], vn[0]])
            if np_dir[0] < 0:
                np_dir = -np_dir
            slot_ang = np.degrees(np.arctan2(v[1], v[0]))
            ctr = mt + 0.50 * np.linalg.norm(v) * vn

            car_box = cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (88.0, 180.0), float(slot_ang - 90.0))).astype(np.int32)
            cv2.fillPoly(frame, [car_box], (178, 178, 182))
            hood_c = ctr - (72.0 * tail_sign) * vn
            cv2.fillPoly(frame, [cv2.boxPoints(((float(hood_c[0]), float(hood_c[1])), (72.0, 30.0), float(slot_ang - 90.0))).astype(np.int32)], (125, 100, 40))
            bumper_shadow = ctr + (84.0 * tail_sign) * vn
            cv2.fillPoly(frame, [cv2.boxPoints(((float(bumper_shadow[0]), float(bumper_shadow[1])), (68.0, 14.0), float(slot_ang - 90.0))).astype(np.int32)], (35, 35, 38))
            fw_c = ctr - (38.0 * tail_sign) * vn
            rw_c = ctr + (14.0 * tail_sign) * vn
            cv2.fillPoly(frame, [cv2.boxPoints(((float(fw_c[0]), float(fw_c[1])), (64.0, 34.0), float(slot_ang - 90.0))).astype(np.int32)], (30, 30, 34))
            cv2.fillPoly(frame, [cv2.boxPoints(((float(rw_c[0]), float(rw_c[1])), (56.0, 34.0), float(slot_ang - 90.0))).astype(np.int32)], (24, 24, 28))
            port_gt = ctr + (48.0 * tail_sign) * vn
            cv2.line(
                frame,
                tuple(np.round(port_gt - 24.0 * np_dir).astype(int)),
                tuple(np.round(port_gt + 24.0 * np_dir).astype(int)),
                (22, 22, 26), 10, cv2.LINE_AA
            )

            port = _detect_car_charging_port(frame, car_box.reshape(-1, 1, 2), 640, 360)
            self.assertIsNotNone(port, f"{slot_name} phải tìm được cổng sạc sát đuôi xe")
            err = float(np.hypot(port["port_point"][0] - port_gt[0], port["port_point"][1] - port_gt[1]))
            self.assertLess(err, 22.0, f"{slot_name} nhận diện nhầm vị trí cổng sạc (err={err:.1f}px, got={port['port_point']}, gt={port_gt.tolist()}, band={port['band']})")
            expected_band = "TAIL_BOTTOM" if tail_sign > 0 else "TAIL_TOP"
            self.assertEqual(port["band"], expected_band, f"{slot_name} phải chọn đúng phía đuôi {expected_band}, nhận được {port['band']}")

    def test_28_stationary_port_anchor_and_gun_detected_when_wire_crosses_car(self):
        """Kiểm tra: (1) Khi dây xanh vắt ngang che khuất cổng sạc đuôi xe, [CONG SAC] vẫn neo chặt ở đuôi xe,"""
        cable_det = EVCableDetector()
        ev_cfg_path = os.path.join(BASE_DIR, "config", "ev_chargers_config.json")
        with open(ev_cfg_path, "r", encoding="utf-8") as f:
            evs_dict = {k: v["points"] for k, v in json.load(f).items()}

        def _build_base_slot4(tail_sign: float = +1.0):
            frm = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
            for pts in self.slots_dict.values():
                cv2.polylines(frm, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)
            for ev_pts in evs_dict.values():
                cv2.polylines(frm, [np.array(ev_pts, dtype=np.int32)], True, (170, 155, 75), 4)
            pts = np.array(order_quad_corners(self.slots_dict["Slot 4"]), dtype=np.float32)
            mt, mb = (pts[0] + pts[3]) * 0.5, (pts[1] + pts[2]) * 0.5
            v = mb - mt
            vn = v / (np.linalg.norm(v) + 1e-6)
            np_dir = np.array([-vn[1], vn[0]])
            if np_dir[0] < 0:
                np_dir = -np_dir
            slot_ang = np.degrees(np.arctan2(v[1], v[0]))
            ctr = mt + 0.50 * np.linalg.norm(v) * vn
            car_box = cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (96.0, 188.0), float(slot_ang - 90.0))).astype(np.int32)
            cv2.fillPoly(frm, [car_box], (152, 150, 154))
            led_box = cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (80.0, 160.0), float(slot_ang - 90.0))).astype(np.int32)
            cv2.fillPoly(frm, [led_box], (182, 164, 134))
            fw_c = ctr - (38.0 * tail_sign) * vn
            rw_c = ctr + (14.0 * tail_sign) * vn
            cv2.fillPoly(frm, [cv2.boxPoints(((float(fw_c[0]), float(fw_c[1])), (64.0, 32.0), float(slot_ang - 90.0))).astype(np.int32)], (28, 28, 32))
            cv2.fillPoly(frm, [cv2.boxPoints(((float(rw_c[0]), float(rw_c[1])), (54.0, 30.0), float(slot_ang - 90.0))).astype(np.int32)], (26, 26, 30))
            port_gt = ctr + (48.0 * tail_sign) * vn
            cv2.line(
                frm,
                tuple(np.round(port_gt - 24.0 * np_dir).astype(int)),
                tuple(np.round(port_gt + 24.0 * np_dir).astype(int)),
                (20, 20, 24), 10, cv2.LINE_AA
            )
            return frm, ctr, vn, np_dir, port_gt

        frame_clean, ctr, vn, np_dir, port_gt = _build_base_slot4(tail_sign=+1.0)
        c1 = cable_det.detect_cables(frame_clean, self.slots_dict, evs_dict)
        o1 = self.detector.detect_slots_occupancy(frame_clean, self.slots_dict, cable_mask=c1["exclusion_mask"])
        self.assertEqual(o1["Slot 4"]["alignment"], "ALIGNED")
        v1 = cable_det.verify_car_connections(c1, o1, frame=frame_clean)
        p1 = next((pm for pm in v1["port_markers"] if pm["slot"] == "Slot 4"), None)
        self.assertIsNotNone(p1, "Phải nhận diện được cổng sạc khi chưa có dây")
        self.assertLess(float(np.hypot(p1["port_point"][0] - port_gt[0], p1["port_point"][1] - port_gt[1])), 24.0)

        frame_cross = frame_clean.copy()
        ev2_pts = np.array(evs_dict["Trụ sạc EV 2"], dtype=np.float32)
        ev2_top = np.mean(ev2_pts[:2], axis=0)
        cv2.line(
            frame_cross,
            tuple(np.round(port_gt - 24.0 * np_dir).astype(int)),
            tuple(np.round(port_gt + 24.0 * np_dir).astype(int)),
            (150, 148, 146), 12, cv2.LINE_AA
        )
        ev2_start = ev2_pts[3]
        wire_tip_left = ctr - 66.0 * np_dir - 18.0 * vn
        gun_tip_left = wire_tip_left - 22.0 * np_dir + 34.0 * vn
        gun_mid_gt = 0.5 * (wire_tip_left + gun_tip_left)
        w_curve = np.array([
            [int(ev2_start[0]), int(ev2_start[1]) - 4],
            [int(port_gt[0]) + 46, int(port_gt[1])],
            [int(ctr[0]) + 62, int(ctr[1]) - 30],
            [int(ctr[0]) + 15, int(ctr[1]) - 115],
            [int(ctr[0]) - 62, int(ctr[1]) - 95],
            [int(wire_tip_left[0]), int(wire_tip_left[1])],
        ], dtype=np.int32)
        cv2.polylines(frame_cross, [w_curve], False, (225, 72, 12), 7, cv2.LINE_AA)
        cv2.line(
            frame_cross,
            tuple(np.round(wire_tip_left).astype(int)),
            tuple(np.round(gun_tip_left).astype(int)),
            (24, 24, 26), 11, cv2.LINE_AA
        )
        cv2.line(
            frame_cross,
            tuple(np.round(gun_tip_left).astype(int)),
            tuple(np.round(gun_tip_left - 8.0 * np_dir + 12.0 * vn).astype(int)),
            (175, 180, 185), 3, cv2.LINE_AA
        )

        c2 = cable_det.detect_cables(frame_cross, self.slots_dict, evs_dict)
        o2 = self.detector.detect_slots_occupancy(frame_cross, self.slots_dict, cable_mask=c2["exclusion_mask"])
        self.assertEqual(o2["Slot 4"]["alignment"], "ALIGNED", "Dây sạc vắt qua thân xe không được làm xe báo lệch vạch")
        v2 = cable_det.verify_car_connections(c2, o2, frame=frame_cross)

        p2 = next((pm for pm in v2["port_markers"] if pm["slot"] == "Slot 4"), None)
        self.assertIsNotNone(p2, "Khi dây sạc che khuất đuôi xe vẫn phải giữ [CONG SAC] đã neo")
        err_port = float(np.hypot(p2["port_point"][0] - port_gt[0], p2["port_point"][1] - port_gt[1]))
        self.assertLess(err_port, 24.0, f"Cổng sạc bị nhảy sai khi bị dây che khuất! got={p2['port_point']} gt={port_gt.tolist()}")

        sc4 = v2["slot_cables"]["Slot 4"]
        self.assertEqual(sc4["state"], "IN_SLOT_UNPLUGGED", f"Súng sạc treo rời trong ô phải báo IN_SLOT_UNPLUGGED! got={sc4}")
        self.assertFalse(sc4["connected"])
        mk4 = next((m for m in v2["plug_markers"] if m.get("slot") == "Slot 4"), None)
        self.assertIsNotNone(mk4, "Phải xuất marker [SUNG SAC] cho đầu súng sạc đen trong Slot 4")
        self.assertTrue(mk4.get("has_black_gun", False), "Phải nhận diện được vỏ nhựa đen của súng sạc")
        err_gun = float(np.hypot(mk4["plug_point"][0] - gun_mid_gt[0], mk4["plug_point"][1] - gun_mid_gt[1]))
        self.assertLess(err_gun, 38.0, f"Tọa độ súng sạc lệch khỏi đầu súng đen thật! got={mk4['plug_point']} gt={gun_mid_gt.tolist()}")

        empty_occ = {k: {"occupied": False, "alignment": "NONE", "contour": None} for k in self.slots_dict}
        cable_det.verify_car_connections(c1, empty_occ, frame=frame_clean)
        frame_rev, _, _, _, port_gt_top = _build_base_slot4(tail_sign=-1.0)
        c3 = cable_det.detect_cables(frame_rev, self.slots_dict, evs_dict)
        o3 = self.detector.detect_slots_occupancy(frame_rev, self.slots_dict, cable_mask=c3["exclusion_mask"])
        v3 = cable_det.verify_car_connections(c3, o3, frame=frame_rev)
        p3 = next((pm for pm in v3["port_markers"] if pm["slot"] == "Slot 4"), None)
        self.assertIsNotNone(p3)
        self.assertLess(
            float(np.hypot(p3["port_point"][0] - port_gt_top[0], p3["port_point"][1] - port_gt_top[1])),
            24.0,
            f"Sau khi xe rời đi và xe mới đỗ lùi vào phải reset neo và nhận diện đúng đuôi trên! got={p3['port_point']} gt={port_gt_top.tolist()}"
        )

    def test_29_car_hood_blue_glare_never_creates_ghost_gun_marker(self):
        """Kiểm tra: Phản chiếu xanh ở mũi xe/tai xe TUYỆT ĐỐI không tạo khung vàng [SUNG SAC] giả,"""
        cable_det = EVCableDetector()
        ev_cfg_path = os.path.join(BASE_DIR, "config", "ev_chargers_config.json")
        with open(ev_cfg_path, "r", encoding="utf-8") as f:
            evs_dict = {k: v["points"] for k, v in json.load(f).items()}

        frm = np.full((1080, 1920, 3), (148, 202, 214), dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frm, [np.array(pts, dtype=np.int32)], True, (75, 75, 75), 3)
        for ev_pts in evs_dict.values():
            cv2.polylines(frm, [np.array(ev_pts, dtype=np.int32)], True, (170, 155, 75), 4)

        pts = np.array(order_quad_corners(self.slots_dict["Slot 4"]), dtype=np.float32)
        mt, mb = (pts[0] + pts[3]) * 0.5, (pts[1] + pts[2]) * 0.5
        v = mb - mt
        vn = v / (np.linalg.norm(v) + 1e-6)
        np_dir = np.array([-vn[1], vn[0]])
        if np_dir[0] < 0:
            np_dir = -np_dir
        slot_ang = np.degrees(np.arctan2(v[1], v[0]))
        top_pt = mt - 12.0 * vn
        ctr = top_pt + 92.0 * vn
        car_box = cv2.boxPoints(((float(ctr[0]), float(ctr[1])), (94.0, 184.0), float(slot_ang - 90.0))).astype(np.int32)
        cv2.fillPoly(frm, [car_box], (152, 150, 154))
        port_gt = ctr + 48.0 * vn
        cv2.line(frm, tuple(np.round(port_gt - 24.0 * np_dir).astype(int)), tuple(np.round(port_gt + 24.0 * np_dir).astype(int)), (20, 20, 24), 10, cv2.LINE_AA)
        glare_pts = np.array([
            [int((top_pt - 26.0 * np_dir - 2.0 * vn)[0]), int((top_pt - 26.0 * np_dir - 2.0 * vn)[1])],
            [int((top_pt + 16.0 * np_dir - 2.0 * vn)[0]), int((top_pt + 16.0 * np_dir - 2.0 * vn)[1])],
            [int((top_pt - 34.0 * np_dir + 58.0 * vn)[0]), int((top_pt - 34.0 * np_dir + 58.0 * vn)[1])],
        ], dtype=np.int32)
        cv2.polylines(frm, [glare_pts], False, (220, 82, 18), 8, cv2.LINE_AA)

        c0 = cable_det.detect_cables(frm, self.slots_dict, evs_dict)
        o0 = self.detector.detect_slots_occupancy(frm, self.slots_dict, cable_mask=c0["exclusion_mask"])
        o0_al = {k: (dict(val, occupied=True, alignment="ALIGNED") if k == "Slot 4" else val) for k, val in o0.items()}
        v0 = cable_det.verify_car_connections(c0, o0_al, frame=frm)
        self.assertEqual(v0["slot_cables"]["Slot 4"]["state"], "NONE", f"Phản chiếu mũi xe không được báo có dây! got={v0['slot_cables']['Slot 4']}")
        self.assertEqual(len(v0["plug_markers"]), 0, f"Không được vẽ khung vàng [SUNG SAC] giả lên mũi xe! got={v0['plug_markers']}")

        frm_wire = frm.copy()
        ev2_tl = np.array(evs_dict["Trụ sạc EV 2"], dtype=np.float32)[0]
        gun_base = mb - 62.0 * np_dir - 35.0 * vn
        gun_tip = gun_base - 24.0 * vn
        w_real = np.array([
            [int(ev2_tl[0]) + 45, int(ev2_tl[1]) - 4],
            [int(gun_base[0]) + 10, int(gun_base[1]) + 45],
            [int(gun_base[0]), int(gun_base[1])],
        ], dtype=np.int32)
        cv2.polylines(frm_wire, [w_real], False, (225, 78, 16), 7, cv2.LINE_AA)
        cv2.line(frm_wire, tuple(np.round(gun_base).astype(int)), tuple(np.round(gun_tip).astype(int)), (22, 22, 24), 10, cv2.LINE_AA)

        c1 = cable_det.detect_cables(frm_wire, self.slots_dict, evs_dict)
        o1 = self.detector.detect_slots_occupancy(frm_wire, self.slots_dict, cable_mask=c1["exclusion_mask"])
        o1_al = {k: (dict(val, occupied=True, alignment="ALIGNED") if k == "Slot 4" else val) for k, val in o1.items()}
        v1 = cable_det.verify_car_connections(c1, o1_al, frame=frm_wire)
        s4_mks = [m for m in v1["plug_markers"] if m.get("slot") == "Slot 4"]
        self.assertEqual(len(s4_mks), 1, f"Slot 4 chỉ được có ĐÚNG 1 marker súng sạc! got={s4_mks}")
        err_real = float(np.hypot(s4_mks[0]["plug_point"][0] - gun_tip[0], s4_mks[0]["plug_point"][1] - gun_tip[1]))
        self.assertLess(err_real, 45.0, f"Marker phải bám vào đúng đầu súng sạc thật dưới-trái! got={s4_mks[0]['plug_point']} gt={gun_tip.tolist()}")

    def test_30_post_connect_stationary_hold_and_short_direct_ev_wire(self):
        """Kiểm tra chống chập chờn trước và sau khi đã cắm."""
        stab = SlotStateStabilizer()
        t = 800.0

        def _mk_frame(c_state, pt, pin_vis=False, prob=0.85, touches=True, in_slot=True, m_ratio=0.01):
            return (
                {
                    "Slot 4": {
                        "occupied": True, "alignment": "ALIGNED", "confidence": 0.98,
                        "ang_dev": 6.0, "min_boundary_dist": 10.0, "min_tol_margin": 22.0,
                        "cable_state": c_state, "cable_connected": (c_state == "CONNECTED"),
                        "cable_charger": "Trụ sạc EV 2" if c_state == "CONNECTED" else None,
                        "cable_confidence": 0.91 if c_state == "CONNECTED" else 0.0,
                        "cable_ai_prob": prob,
                        "cable_in_slot": in_slot,
                        "cable_touches_car": touches,
                        "cable_plug_point": pt,
                        "cable_pin_visible": pin_vis,
                        "cable_pin_disappeared": not pin_vis,
                    }
                },
                {"Slot 4": m_ratio},
            )

        r0, m0 = _mk_frame("IN_SLOT_UNPLUGGED", [1660, 860], pin_vis=True, prob=0.10, touches=False)
        out = stab.update(r0, motion_ratios=m0, now=t)
        self.assertEqual(out["Slot 4"]["cable_state"], "IN_SLOT_UNPLUGGED")

        jitter_pts = [[1674, 855], [1682, 853], [1675, 858], [1680, 854], [1673, 856], [1678, 855], [1674, 855]]
        for pt in jitter_pts:
            t += 0.12
            rf, mf = _mk_frame("CONNECTED", pt, pin_vis=False, prob=0.85, touches=True)
            out = stab.update(rf, motion_ratios=mf, now=t)
        self.assertEqual(out["Slot 4"]["cable_state"], "CONNECTED", "Rung nhỏ ±9px khi dây đã cắm cố định vẫn phải chốt mượt CONNECTED")

        for i in range(15):
            t += 0.12
            pt_j = [1674 + (i % 3) * 4, 855 - (i % 2) * 5]
            rf, mf = _mk_frame("IN_SLOT_UNPLUGGED", pt_j, pin_vis=True, prob=0.01, touches=True, in_slot=True, m_ratio=0.01)
            out = stab.update(rf, motion_ratios=mf, now=t)
            self.assertEqual(
                out["Slot 4"]["cable_state"], "CONNECTED",
                f"Frame {i}: Dây đã cắm và đứng yên tại chỗ không được chập chờn rớt khỏi CONNECTED!"
            )
            self.assertEqual(out["Slot 4"]["cable_charger"], "Trụ sạc EV 2")

        for _ in range(7):
            t += 0.12
            rf, mf = _mk_frame("IN_SLOT_UNPLUGGED", [1580, 910], pin_vis=True, prob=0.05, touches=False, in_slot=True, m_ratio=0.01)
            out = stab.update(rf, motion_ratios=mf, now=t)
        self.assertEqual(out["Slot 4"]["cable_state"], "IN_SLOT_UNPLUGGED", "Khi thực sự rút súng sạc ra xa khỏi xe phải thoát khỏi CONNECTED")

    def test_31_green_formex_ev_pillars_immune_to_hcsr04_blue_pcb(self):
        """Kiểm tra: Sa bàn Formex mới bắt chuẩn đúng 2 trụ EV"""
        frame = np.full((1080, 1920, 3), (202, 204, 205), dtype=np.uint8)
        slots = {
            "Slot 1": [[380, 330], [305, 610], [565, 620], [615, 335]],
            "Slot 2": [[680, 335], [645, 625], [945, 635], [955, 345]],
            "Slot 3": [[1030, 355], [1035, 645], [1310, 655], [1295, 365]],
            "Slot 4": [[1350, 380], [1390, 665], [1640, 675], [1585, 395]],
        }
        for (hx, hy) in [(660, 740), (1410, 745)]:
            cv2.rectangle(frame, (hx, hy), (hx + 230, hy + 58), (115, 72, 24), -1)
            cv2.rectangle(frame, (hx, hy), (hx + 230, hy + 58), (155, 105, 45), 4)

        ev1_gt = np.array([[345, 740], [320, 915], [625, 955], [650, 770]], dtype=np.int32)
        ev2_gt = np.array([[1365, 810], [1380, 990], [1655, 970], [1635, 800]], dtype=np.int32)
        for poly in (ev1_gt, ev2_gt):
            cv2.fillPoly(frame, [poly], (218, 222, 220))
            cv2.polylines(frame, [poly], True, (152, 195, 155), 14, cv2.LINE_AA)
            cx, cy = int(np.mean(poly[:, 0])), int(np.mean(poly[:, 1]))
            cv2.putText(frame, "EV", (cx - 58, cy + 26), cv2.FONT_HERSHEY_SIMPLEX, 2.8, (70, 72, 74), 10, cv2.LINE_AA)

        evs = auto_detect_ev_chargers(frame, slots)
        self.assertIn("Trụ sạc EV 1", evs)
        self.assertIn("Trụ sạc EV 2", evs)
        for name, gt_poly in [("Trụ sạc EV 1", ev1_gt), ("Trụ sạc EV 2", ev2_gt)]:
            det = np.array(order_quad_corners(evs[name]), dtype=np.float32)
            gt = np.array(order_quad_corners(gt_poly), dtype=np.float32)
            center_err = float(np.linalg.norm(np.mean(det, axis=0) - np.mean(gt, axis=0)))
            self.assertLess(center_err, 18.0, f"{name} bị lệch tâm {center_err:.1f}px (nghi bắt nhầm mạch HC-SR04): {evs[name]}")

    def test_32_ev_text_first_color_agnostic_red_black_yellow_borders(self):
        """Kiểm tra: Nhận diện bằng chữ 'EV' trước rồi lần ra đường bao hoạt động chuẩn với MỌI màu viền"""
        slots = {
            "Slot 1": [[380, 330], [305, 610], [565, 620], [615, 335]],
            "Slot 2": [[680, 335], [645, 625], [945, 635], [955, 345]],
            "Slot 3": [[1030, 355], [1035, 645], [1310, 655], [1295, 365]],
            "Slot 4": [[1350, 380], [1390, 665], [1640, 675], [1585, 395]],
        }
        ev1_gt = np.array([[345, 740], [320, 915], [625, 955], [650, 770]], dtype=np.int32)
        ev2_gt = np.array([[1365, 810], [1380, 990], [1655, 970], [1635, 800]], dtype=np.int32)

        for color_name, border_bgr in [("RED", (70, 75, 210)), ("BLACK", (45, 45, 45)), ("YELLOW", (65, 195, 215))]:
            frame = np.full((1080, 1920, 3), (200, 202, 204), dtype=np.uint8)
            for (hx, hy) in [(660, 740), (1410, 745)]:
                cv2.rectangle(frame, (hx, hy), (hx + 230, hy + 58), (115, 72, 24), -1)
            for poly in (ev1_gt, ev2_gt):
                cv2.fillPoly(frame, [poly], (222, 224, 226))
                cv2.polylines(frame, [poly], True, border_bgr, 14, cv2.LINE_AA)
                cx, cy = int(np.mean(poly[:, 0])), int(np.mean(poly[:, 1]))
                cv2.putText(frame, "EV", (cx - 58, cy + 26), cv2.FONT_HERSHEY_SIMPLEX, 2.8, (60, 62, 65), 10, cv2.LINE_AA)

            evs = auto_detect_ev_chargers(frame, slots)
            for name, gt_poly in [("Trụ sạc EV 1", ev1_gt), ("Trụ sạc EV 2", ev2_gt)]:
                self.assertIn(name, evs, f"[{color_name}] Thiếu {name}")
                det = np.array(order_quad_corners(evs[name]), dtype=np.float32)
                gt = np.array(order_quad_corners(gt_poly), dtype=np.float32)
                center_err = float(np.linalg.norm(np.mean(det, axis=0) - np.mean(gt, axis=0)))
                self.assertLess(center_err, 18.0, f"[{color_name}] {name} lệch tâm {center_err:.1f}px: {evs[name]}")

    def test_33_formex_outer_border_enclosure(self):
        """Kiểm tra: Trên sa bàn Formex viền nổi kép, tự động lấy ĐƯỜNG BAO NGOÀI rộng rãi (không chồng lấn, 0 báo xe giả)"""
        formex_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "formex_empty_1080p.jpg")
        if not os.path.exists(formex_path):
            self.skipTest("Không có ảnh benchmark formex_empty_1080p.jpg")
        img = cv2.imread(formex_path)
        self.assertIsNotNone(img)
        slots = auto_detect_parking_slots(img, allow_fallback=False)
        self.assertEqual(len(slots), 4, "Phải nhận diện đủ 4 ô trên sa bàn Formex")

        names = ["Slot 1", "Slot 2", "Slot 3", "Slot 4"]
        widths = []
        for n in names:
            p = np.asarray(slots[n], dtype=np.float32)
            w_avg = 0.5 * (float(np.linalg.norm(p[3] - p[0])) + float(np.linalg.norm(p[2] - p[1])))
            widths.append(w_avg)
            self.assertGreater(w_avg, 240.0, f"{n} chưa mở rộng ra đường bao ngoài (width={w_avg:.1f}px)")
        self.assertGreater(sum(widths), 1070.0, f"Tổng bề rộng 4 ô phải đạt đường bao ngoài (>1070px), got={sum(widths):.1f}px")

        for i in range(3):
            a = np.asarray(slots[names[i]], dtype=np.float32)
            b = np.asarray(slots[names[i + 1]], dtype=np.float32)
            gap = min(float(b[0][0] - a[3][0]), float(b[1][0] - a[2][0]))
            self.assertGreater(gap, 35.0, f"Khe trống {names[i]}->{names[i+1]} bị quá hẹp ({gap:.1f}px)")

        res = self.detector.detect_slots_occupancy(img, slots)
        for s_name, s_res in res.items():
            self.assertFalse(s_res["occupied"], f"Formex trống {s_name} không được báo có xe giả khi mở rộng viền ngoài!")

    @staticmethod
    def _poly_iou(p1, p2, h=1080, w=1920):
        m1 = np.zeros((h, w), dtype=np.uint8)
        m2 = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(m1, [np.asarray(p1, dtype=np.int32)], 1)
        cv2.fillPoly(m2, [np.asarray(p2, dtype=np.int32)], 1)
        inter = int(np.count_nonzero(m1 & m2))
        union = int(np.count_nonzero(m1 | m2))
        return inter / float(union) if union > 0 else 0.0

    @staticmethod
    def _rotate_scene(img, pts_dict, angle_deg, scale=0.78):
        h, w = img.shape[:2]
        M = cv2.getRotationMatrix2D((w * 0.5, h * 0.5), angle_deg, scale)
        rot = cv2.warpAffine(img, M, (w, h), borderValue=(70, 95, 130))
        out = {}
        for k, pts in pts_dict.items():
            arr = np.asarray(pts, dtype=np.float32)
            hom = np.hstack([arr, np.ones((len(arr), 1), dtype=np.float32)])
            out[k] = (hom @ M.T).tolist()
        return rot, out

    def test_34_ev_chargers_360_degree_rotation_invariance(self):
        """Kiểm tra: Nhận diện 2 trụ sạc EV bất biến MỌI GÓC XOAY (0°..330°) trên cả sa bàn Formex và giấy vẽ tay"""
        formex_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "formex_empty_1080p.jpg")
        gt_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "ground_truth_formex.json")
        if not (os.path.exists(formex_path) and os.path.exists(gt_path)):
            self.skipTest("Không có dữ liệu benchmark Formex")

        img_f = cv2.imread(formex_path)
        with open(gt_path, "r", encoding="utf-8") as f:
            gt = json.load(f)

        for ang in (0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330):
            sc = 1.0 if ang == 0 else (0.58 if ang in (60, 90, 120, 240, 270, 300) else 0.78)
            rot, gt_ev_rot = self._rotate_scene(img_f, gt["empty_ev_chargers"], ang, scale=sc)
            _, gt_sl_rot = self._rotate_scene(img_f, gt["empty_slots"], ang, scale=sc)
            evs = auto_detect_ev_chargers(rot, gt_sl_rot, allow_fallback=False)
            for name in ("Trụ sạc EV 1", "Trụ sạc EV 2"):
                self.assertIn(name, evs, f"[Formex ang={ang}°] Thiếu {name}")
                iou = self._poly_iou(evs[name], gt_ev_rot[name])
                self.assertGreaterEqual(iou, 0.78, f"[Formex ang={ang}°] {name} IoU quá thấp: {iou:.3f}")

    def test_35_ev_chargers_standalone_multi_angle_and_no_fallback_poisoning(self):
        """Kiểm tra: Nhận diện EV độc lập (không cần slots_dict) ở mọi góc xoay & allow_fallback=False không trả tọa độ giả"""
        blank = np.full((1080, 1920, 3), 220, dtype=np.uint8)
        empty_evs = auto_detect_ev_chargers(blank, self.slots_dict, allow_fallback=False)
        self.assertEqual(empty_evs, {}, "Khi không có trụ EV và allow_fallback=False phải trả về dict rỗng")

        formex_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "formex_empty_1080p.jpg")
        gt_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "ground_truth_formex.json")
        if not (os.path.exists(formex_path) and os.path.exists(gt_path)):
            self.skipTest("Không có dữ liệu benchmark Formex")

        img_f = cv2.imread(formex_path)
        with open(gt_path, "r", encoding="utf-8") as f:
            gt = json.load(f)

        for ang, sc in ((0, 1.0), (45, 0.72), (90, 0.58), (180, 0.72), (270, 0.58)):
            rot, gt_ev_rot = self._rotate_scene(img_f, gt["empty_ev_chargers"], ang, scale=sc)
            evs = auto_detect_ev_chargers(rot, None, allow_fallback=False)
            for name in ("Trụ sạc EV 1", "Trụ sạc EV 2"):
                self.assertIn(name, evs, f"[Standalone ang={ang}°] Thiếu {name}")
                iou = self._poly_iou(evs[name], gt_ev_rot[name])
                self.assertGreaterEqual(iou, 0.85, f"[Standalone ang={ang}°] {name} IoU quá thấp: {iou:.3f}")

    def test_36_ev_chargers_real_paper_shadow_and_lowlight_perspective(self):
        """Kiểm tra: Ảnh giấy vẽ tay bóng đổ thực tế (chữ E nét dày) + Formex thiếu sáng 0.55x + phối cảnh nghiêng"""
        paper_path = os.path.join(BASE_DIR, "snapshots", "camera_current_fresh_now.jpg")
        if os.path.exists(paper_path):
            img_p = cv2.imread(paper_path)
            slots_p = auto_detect_parking_slots(img_p, allow_fallback=False)
            self.assertEqual(len(slots_p), 4)
            evs_p = auto_detect_ev_chargers(img_p, slots_p, allow_fallback=False)
            self.assertIn("Trụ sạc EV 1", evs_p, "Ảnh giấy thực tế phải bắt được Trụ sạc EV 1 không cần fallback")
            self.assertIn("Trụ sạc EV 2", evs_p, "Ảnh giấy thực tế phải bắt được Trụ sạc EV 2 không cần fallback")
            ev1_cy = float(np.mean([p[1] for p in evs_p["Trụ sạc EV 1"]]))
            ev2_cy = float(np.mean([p[1] for p in evs_p["Trụ sạc EV 2"]]))
            self.assertGreater(ev1_cy, 940.0, f"EV 1 giấy vẽ tay bị lệch vị trí (cy={ev1_cy:.1f})")
            self.assertGreater(ev2_cy, 900.0, f"EV 2 giấy vẽ tay bị lệch vị trí (cy={ev2_cy:.1f})")

            for ang, sc in ((90, 0.58), (180, 0.78), (270, 0.58)):
                rot, gt_ev_rot = self._rotate_scene(img_p, evs_p, ang, scale=sc)
                _, gt_sl_rot = self._rotate_scene(img_p, slots_p, ang, scale=sc)
                evs_r = auto_detect_ev_chargers(rot, gt_sl_rot, allow_fallback=False)
                for name in ("Trụ sạc EV 1", "Trụ sạc EV 2"):
                    self.assertIn(name, evs_r, f"[Paper ang={ang}°] Thiếu {name}")
                    iou = self._poly_iou(evs_r[name], gt_ev_rot[name])
                    self.assertGreaterEqual(iou, 0.80, f"[Paper ang={ang}°] {name} IoU quá thấp: {iou:.3f}")

        formex_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "formex_empty_1080p.jpg")
        gt_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "ground_truth_formex.json")
        if os.path.exists(formex_path) and os.path.exists(gt_path):
            img_f = cv2.imread(formex_path)
            with open(gt_path, "r", encoding="utf-8") as f:
                gt = json.load(f)
            low_img = np.clip(img_f * 0.55, 0, 255).astype(np.uint8)
            evs_low = auto_detect_ev_chargers(low_img, gt["empty_slots"], allow_fallback=False)
            for name in ("Trụ sạc EV 1", "Trụ sạc EV 2"):
                self.assertIn(name, evs_low, f"[Lowlight 0.55x] Thiếu {name}")
                self.assertGreaterEqual(self._poly_iou(evs_low[name], gt["empty_ev_chargers"][name]), 0.85)

            h, w = img_f.shape[:2]
            H_p = cv2.getPerspectiveTransform(
                np.float32([[0, 0], [w, 0], [w, h], [0, h]]),
                np.float32([[120, 80], [w - 160, 30], [w - 40, h - 90], [30, h - 20]]),
            )
            img_p_warp = cv2.warpPerspective(img_f, H_p, (w, h), borderValue=(70, 95, 130))
            sl_w = {k: cv2.perspectiveTransform(np.asarray(v, np.float32).reshape(-1, 1, 2), H_p).reshape(-1, 2).tolist() for k, v in gt["empty_slots"].items()}
            ev_w = {k: cv2.perspectiveTransform(np.asarray(v, np.float32).reshape(-1, 1, 2), H_p).reshape(-1, 2).tolist() for k, v in gt["empty_ev_chargers"].items()}
            evs_persp = auto_detect_ev_chargers(img_p_warp, sl_w, allow_fallback=False)
            for name in ("Trụ sạc EV 1", "Trụ sạc EV 2"):
                self.assertIn(name, evs_persp, f"[Perspective] Thiếu {name}")
                self.assertGreaterEqual(self._poly_iou(evs_persp[name], ev_w[name]), 0.85)

    def test_37_real_formex_four_cars_bumper_port_and_plugged_gun_mating(self):
        """Kiểm tra thực tế 4 xe Formex (đặc biệt Slot 3/4 + xe cắm súng sạc vào cản sau)."""
        from core.cable_detector import _detect_car_charging_port, _inspect_metal_pin_and_mating

        cars_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "formex_4cars_1080p.jpg")
        gt_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "ground_truth_formex.json")
        if not (os.path.exists(cars_path) and os.path.exists(gt_path)):
            self.skipTest("Thiếu benchmark formex_4cars_1080p.jpg")

        frame = cv2.imread(cars_path)
        with open(gt_path, "r", encoding="utf-8") as f:
            gt = json.load(f)
        cars_slots = gt["cars_slots"]
        car_res = self.detector.detect_slots_occupancy(frame, cars_slots)

        for s_name in sorted(cars_slots.keys()):
            cr = car_res[s_name]
            self.assertTrue(cr.get("occupied", False), f"{s_name} phải có xe")
            cnt = cr.get("full_contour") if cr.get("full_contour") is not None else cr.get("contour")
            self.assertIsNotNone(cnt)
            bx, by, bw, bh = cv2.boundingRect(cnt)
            p_info = _detect_car_charging_port(frame, cnt, 640, 360, slot_pts=cars_slots[s_name])
            self.assertIsNotNone(p_info, f"{s_name} phải tìm được cổng sạc")
            rel_y = (p_info["port_point"][1] - by) / float(max(1, bh))
            self.assertEqual(p_info["band"], "TAIL_BOTTOM", f"{s_name} bị nhảy sai đầu kính lái! got={p_info}")
            self.assertGreaterEqual(rel_y, 0.76, f"{s_name} cổng sạc lệch quá cao khỏi cản sau (rel_y={rel_y:.2f})")

        cnt2 = car_res["Slot 2"].get("full_contour")
        if cnt2 is None:
            cnt2 = car_res["Slot 2"]["contour"]
        bx2, by2, bw2, bh2 = cv2.boundingRect(cnt2)
        p_clean = _detect_car_charging_port(frame, cnt2, 640, 360, slot_pts=cars_slots["Slot 2"])
        self.assertIsNotNone(p_clean)
        px_p, py_p = p_clean["port_point"]
        f_plug = frame.copy()
        plug_pt = [px_p - 68, py_p]
        plug_bbox = [plug_pt[0] - 24, plug_pt[1] - 18, plug_pt[0] + 24, plug_pt[1] + 18]
        cv2.line(f_plug, (plug_pt[0] - 18, py_p), (px_p + 12, py_p), (22, 22, 25), 16, cv2.LINE_AA)
        cv2.line(f_plug, (plug_pt[0] - 58, py_p + 45), (plug_pt[0] - 18, py_p), (215, 75, 18), 8, cv2.LINE_AA)

        p_plugged = _detect_car_charging_port(f_plug, cnt2, 640, 360, hint_plug_pt=plug_pt, slot_pts=cars_slots["Slot 2"])
        self.assertIsNotNone(p_plugged)
        self.assertEqual(p_plugged["band"], "TAIL_BOTTOM", "Khi cắm súng sạc, cổng sạc TUYỆT ĐỐI không được nhảy lên kính lái!")
        self.assertGreaterEqual((p_plugged["port_point"][1] - by2) / float(max(1, bh2)), 0.78)
        pin_chk = _inspect_metal_pin_and_mating(
            f_plug, plug_pt, plug_bbox, p_plugged, (bx2, by2, bw2, bh2), port_overlap=False
        )
        self.assertTrue(pin_chk["pin_disappeared"], f"Súng sạc cắm khít nối liền đen phải báo pin_disappeared=True! got={pin_chk}")
        self.assertTrue(pin_chk.get("inline_mated", False), f"Súng sạc cắm ngang thẳng hàng phải báo inline_mated=True! got={pin_chk}")

    def test_38_plugged_status_resets_immediately_when_car_leaves_with_live_esp_temp(self):
        """Regression test: Khi xe đã cắm sạc (PLUGGED) rồi rời ô (hoặc rút dây) trong lúc ESP32 vẫn gửi nhiệt độ phòng (>0°C),"""
        import copy
        from types import SimpleNamespace
        from app import SmartEVParkingApp, DEFAULT_SLOTS
        from core.web_bridge import build_camera_payload
        from core.esp_edge_link import extract_esp_flags_from_camera_payload

        card_refresh_cnt = {"n": 0}
        stub = SimpleNamespace(
            is_slots_locked=True,
            is_connected=False,
            var_pccc=False,
            demo_overrides=set(),
            slots=copy.deepcopy(DEFAULT_SLOTS),
            update_telemetry_cards=lambda: card_refresh_cnt.__setitem__("n", card_refresh_cnt["n"] + 1),
            _is_esp_edge_fresh=lambda: False,
            _is_ev_detection_enabled=lambda: False,
            _draw_barrier_osd=lambda *a, **k: None,
            ev_chargers={},
            barrier_controller=None,
            latest_barrier_state=None,
            detected_cables_osd={"plug_markers": [], "port_markers": [], "connected": [], "in_slot_unplugged": [], "outside_unplugged": []},
        )
        stub.slots["Slot 2"]["temp"] = 23.9

        SmartEVParkingApp._apply_occupancy_results(stub, {
            "Slot 2": {
                "occupied": True, "alignment": "ALIGNED", "confidence": 0.95,
                "cable_state": "CONNECTED", "cable_connected": True,
                "cable_charger": "Trụ sạc EV 1", "settling": False,
            }
        })
        self.assertEqual(stub.slots["Slot 2"]["status"], "PLUGGED")
        self.assertTrue(stub.slots["Slot 2"]["cable_connected"])
        self.assertEqual(stub.slots["Slot 2"]["temp"], 23.9)

        prev_calls = card_refresh_cnt["n"]
        SmartEVParkingApp._apply_occupancy_results(stub, {
            "Slot 2": {
                "occupied": False, "alignment": "NONE", "confidence": 0.0,
                "cable_state": "NONE", "cable_connected": False,
                "cable_charger": None, "settling": False,
            }
        })
        self.assertFalse(stub.slots["Slot 2"]["occupied"])
        self.assertEqual(stub.slots["Slot 2"]["status"], "STANDBY", "Xe rời ô với DS18B20 > 0°C KHÔNG được kẹt status=PLUGGED!")
        self.assertEqual(stub.slots["Slot 2"]["cable_state"], "NONE")
        self.assertFalse(stub.slots["Slot 2"]["cable_connected"])
        self.assertEqual(stub.slots["Slot 2"]["temp"], 23.9, "Không được xóa nhiệt độ DS18B20 sống của ESP32")
        self.assertGreater(card_refresh_cnt["n"], prev_calls)

        SmartEVParkingApp._apply_occupancy_results(stub, {
            "Slot 2": {
                "occupied": True, "alignment": "ALIGNED", "confidence": 0.94,
                "cable_state": "CONNECTED", "cable_connected": True,
                "cable_charger": "Trụ sạc EV 1", "settling": False,
            }
        })
        self.assertEqual(stub.slots["Slot 2"]["status"], "PLUGGED")
        SmartEVParkingApp._apply_occupancy_results(stub, {
            "Slot 2": {
                "occupied": True, "alignment": "ALIGNED", "confidence": 0.94,
                "cable_state": "IN_SLOT_UNPLUGGED", "cable_connected": False,
                "cable_charger": None, "settling": False,
            }
        })
        self.assertEqual(stub.slots["Slot 2"]["status"], "STANDBY")

        stub.slots["Slot 2"]["occupied"] = False
        stub.slots["Slot 2"]["alignment"] = "NONE"
        stub.slots["Slot 2"]["cable_state"] = "NONE"
        stub.slots["Slot 2"]["cable_connected"] = False
        stub.slots["Slot 2"]["status"] = "PLUGGED"
        canvas = np.zeros((1080, 1920, 3), dtype=np.uint8)
        out_osd = SmartEVParkingApp.apply_osd(stub, canvas.copy())
        center_bgr = out_osd[695, 985]
        self.assertLess(int(center_bgr[1]), 10, f"Ô trống bị vẽ nhầm nền xanh DA CAM DAY! BGR={center_bgr}")

        stale_slots = {
            "Slot 2": {"occupied": False, "alignment": "NONE", "cable_state": "CONNECTED", "cable_connected": True, "cable_charger": "EV1"}
        }
        payload = build_camera_payload(stale_slots, is_locked=True)
        a02 = payload["details"][1]
        self.assertFalse(a02["occupied"])
        self.assertEqual(a02["cableState"], "NONE")
        ctrl, _ = extract_esp_flags_from_camera_payload(payload)
        self.assertEqual(ctrl["camCable"][1], 0)
        self.assertEqual(ctrl["camCableCode"][1], 0)

    def test_39_single_car_straddling_two_slots_deduplicated_and_encroached(self):
        """Khử trùng lặp 1 xe vắt ngang 2 ô: chỉ tính 1 xe (MISALIGNED) và đánh dấu ô kế bên bị lấn ô (encroached_by)."""
        import copy
        from types import SimpleNamespace
        from app import SmartEVParkingApp, DEFAULT_SLOTS
        from core.roi_pipeline_optimizer import ROILatencyPipeline
        from core.state_stabilizer import SlotStateStabilizer
        from core.web_bridge import build_camera_payload
        from core.esp_edge_link import extract_esp_flags_from_camera_payload

        # 1. Tạo ảnh 1 xe vàng đậm đỗ ngang vắt qua biên Slot 1 & Slot 2 (lệch nhẹ về Slot 2)
        scene = self.base_frame.copy()
        c1 = np.mean(self.slots_dict["Slot 1"], axis=0)
        c2 = np.mean(self.slots_dict["Slot 2"], axis=0)
        mid = 0.5 * (c1 + c2)
        car_cx, car_cy = int(mid[0] + 18), int(mid[1] - 10)
        rect = ((float(car_cx), float(car_cy)), (240.0, 96.0), 12.0)
        box = np.int32(cv2.boxPoints(rect))
        cv2.fillPoly(scene, [box], (35, 130, 210))
        cv2.polylines(scene, [box], True, (18, 55, 95), 3, cv2.LINE_AA)
        win_box = np.int32(cv2.boxPoints(((float(car_cx), float(car_cy)), (110.0, 74.0), 12.0)))
        cv2.fillPoly(scene, [win_box], (30, 34, 40))

        self.detector._last_straddle_owners.clear()
        pipe = ROILatencyPipeline(self.detector, None)
        stab = SlotStateStabilizer.create_low_latency()
        committed, _, _, _ = pipe.process_frame(scene, self.slots_dict, {}, stab, now=1.0)
        committed2, _, _, _ = pipe.process_frame(scene, self.slots_dict, {}, stab, now=1.1)

        occ_slots = [s for s, v in sorted(committed2.items()) if v.get("occupied", False)]
        enc_slots = {s: v.get("encroached_by") for s, v in sorted(committed2.items()) if v.get("encroached_by")}
        self.assertEqual(len(occ_slots), 1, f"1 xe vắt ngang 2 ô chỉ được đếm 1 xe! got occ={occ_slots}")
        owner = occ_slots[0]
        self.assertEqual(committed2[owner]["alignment"], "MISALIGNED")
        other = "Slot 1" if owner == "Slot 2" else "Slot 2"
        self.assertFalse(committed2[other]["occupied"])
        self.assertEqual(enc_slots.get(other), owner, f"Ô bị lấn phải ghi encroached_by={owner}, got={enc_slots}")

        # 2. Kiểm tra WebBridge + ESP32 chỉ nhận đúng 1/4 xe
        payload = build_camera_payload(committed2, is_locked=True)
        ctrl, _ = extract_esp_flags_from_camera_payload(payload)
        self.assertEqual(sum(ctrl["camOccupied"]), 1)

        # 3. Kiểm tra OSD vẽ màu cam cho ô bị lấn (không phải màu đỏ hay xanh)
        stub = SimpleNamespace(
            is_slots_locked=True, is_connected=False, var_pccc=False, demo_overrides=set(),
            slots=copy.deepcopy(DEFAULT_SLOTS), update_telemetry_cards=lambda: None,
            _is_esp_edge_fresh=lambda: False, _is_ev_detection_enabled=lambda: False,
            _draw_barrier_osd=lambda *a, **k: None, ev_chargers={}, barrier_controller=None,
            latest_barrier_state=None,
            detected_cables_osd={"plug_markers": [], "port_markers": [], "connected": [], "in_slot_unplugged": [], "outside_unplugged": []},
        )
        SmartEVParkingApp._apply_occupancy_results(stub, committed2)
        self.assertEqual(stub.slots[other].get("encroached_by"), owner)
        out_osd = SmartEVParkingApp.apply_osd(stub, np.zeros((1080, 1920, 3), dtype=np.uint8))
        oc = np.mean(stub.slots[other]["points"], axis=0).astype(int)
        bgr = out_osd[oc[1], oc[0]]
        self.assertGreater(int(bgr[2]), int(bgr[1]), f"Ô bị lấn phải có lớp phủ màu cam (R>G), got BGR={bgr}")
        self.assertGreater(int(bgr[1]), int(bgr[0]), f"Ô bị lấn phải có lớp phủ màu cam (G>B), got BGR={bgr}")

        # 4. Đảm bảo 4 xe thật đỗ đủ 4 ô KHÔNG bị gộp nhầm
        cars_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "formex_4cars_1080p.jpg")
        gt_path = os.path.join(os.path.dirname(BASE_DIR), "output", "benchmark_data", "ground_truth_formex.json")
        if os.path.exists(cars_path) and os.path.exists(gt_path):
            with open(gt_path, "r", encoding="utf-8") as f:
                gt = json.load(f)
            r4 = self.detector.detect_slots_occupancy(cv2.imread(cars_path), gt["cars_slots"])
            self.assertEqual(sum(1 for v in r4.values() if v.get("occupied")), 4)
            self.assertEqual(sum(1 for v in r4.values() if v.get("encroached_by")), 0)

    def test_40_connected_port_and_plug_merged_into_single_rectangle_box(self):
        """OSD chi ve tu bo Port/EVGun: chua cam -> khung tim (Port) + vang (EVGun); da cam -> 1 khung xanh la bao ca hai.
        Lop phu cua bo do day cu KHONG duoc ve (truoc day 2 lop thay nhau hien -> nhap nhay). Cong tac an EVGun hoat dong."""
        import copy
        import threading
        from types import SimpleNamespace
        from app import SmartEVParkingApp, DEFAULT_SLOTS

        old_markers = {
            "connected": [], "in_slot_unplugged": [], "outside_unplugged": [],
            "port_markers": [{"slot": "Slot 2", "port_point": [990, 760], "port_bbox": [950, 742, 1030, 778], "state": "CONNECTED"}],
            "plug_markers": [{"slot": "Slot 2", "plug_point": [915, 760], "plug_bbox": [890, 744, 940, 776], "state": "CONNECTED", "charger": "Trụ sạc EV 1"}],
            "plug_labels": [],
        }
        stub = SimpleNamespace(
            is_slots_locked=True, is_connected=False, var_pccc=False, demo_overrides=set(),
            slots=copy.deepcopy(DEFAULT_SLOTS), update_telemetry_cards=lambda: None,
            _is_esp_edge_fresh=lambda: False, _is_ev_detection_enabled=lambda: False,
            _draw_barrier_osd=lambda *a, **k: None, ev_chargers={}, barrier_controller=None,
            latest_barrier_state=None, _cable_osd_lock=threading.Lock(),
            detected_cables_osd=old_markers, pp_osd={},
        )
        stub.slots["Slot 2"].update(occupied=True, alignment="ALIGNED", cable_state="CONNECTED", cable_connected=True,
                                    cable_charger="Trụ sạc EV 1", status="PLUGGED")

        def colors(img):
            roi = img[720:800, 875:1050].astype(int)
            purple = np.any((abs(roi[:, :, 0] - 200) < 30) & (roi[:, :, 1] < 70) & (abs(roi[:, :, 2] - 150) < 30))
            yellow = np.any((roi[:, :, 0] < 40) & (abs(roi[:, :, 1] - 200) < 30) & (roi[:, :, 2] > 220))
            green = np.any((abs(roi[:, :, 0] - 60) < 25) & (roi[:, :, 1] > 200) & (abs(roi[:, :, 2] - 60) < 25))
            mint = np.any((roi[:, :, 1] > 200) & (roi[:, :, 2] > 120) & (roi[:, :, 0] < 60))
            return purple, yellow, green, mint

        # 1. Chi co ket qua bo cu (pp_osd rong): KHONG ve gi tu bo cu
        out = SmartEVParkingApp.apply_osd(stub, np.zeros((1080, 1920, 3), dtype=np.uint8))
        p, y, g, m = colors(out)
        self.assertFalse(m, "Khong duoc ve khung [DA CAM SAC] cua bo do day cu")

        # 2. Port/EVGun chua cam: khung tim + vang rieng
        loc = {"port_poly": np.array([[950, 742], [1030, 742], [1030, 778], [950, 778]], np.float32),
               "gun_poly": np.array([[890, 744], [940, 744], [940, 776], [890, 776]], np.float32),
               "pin_tip": (942.0, 760.0), "touching": False, "gap_px": 10.0}
        stub.pp_osd = {"Slot 2": (loc, False)}
        out = SmartEVParkingApp.apply_osd(stub, np.zeros((1080, 1920, 3), dtype=np.uint8))
        p, y, g, m = colors(out)
        self.assertTrue(p and y, "Chua cam phai ve khung tim (Port) va vang (EVGun)")
        self.assertFalse(g, "Chua cam khong duoc ve khung xanh la")

        # 3. Da cam: them khung xanh la bao ca Port lan EVGun
        stub.pp_osd = {"Slot 2": (dict(loc, touching=True, gap_px=0.0), True)}
        out = SmartEVParkingApp.apply_osd(stub, np.zeros((1080, 1920, 3), dtype=np.uint8))
        p, y, g, m = colors(out)
        self.assertTrue(g, "Da cam phai co khung xanh la")
        cols = np.where(np.any((out[700:820, :, 1] > 200) & (out[700:820, :, 0] < 90) & (out[700:820, :, 2] < 90), axis=0))[0]
        self.assertLessEqual(int(cols.min()), 893)
        self.assertGreaterEqual(int(cols.max()), 1027)

        # 4. Tat cong tac "Hien thi sung sac": khong con khung vang, van con Port
        stub.switch_show_charging_gun = SimpleNamespace(get=lambda: 0)
        stub.pp_osd = {"Slot 2": (loc, False)}
        out = SmartEVParkingApp.apply_osd(stub, np.zeros((1080, 1920, 3), dtype=np.uint8))
        p, y, g, m = colors(out)
        self.assertTrue(p, "Tat EVGun van phai ve Port")
        gun_area = out[738:776, 884:946].astype(int)   # vung khung EVGun (nhan trang thai nam ben duoi, ngoai vung nay)
        self.assertFalse(np.any((gun_area[:, :, 0] < 40) & (abs(gun_area[:, :, 1] - 200) < 30) & (gun_area[:, :, 2] > 220)),
                         "Tat EVGun khong duoc ve khung vang")

    def test_41_bright_silver_car_not_rejected_as_shadow_and_keeps_full_bev_body(self):
        """Xe màu bạc sáng (ít màu, nóc phản sáng tách đôi BEV) vẫn phải nhận diện đủ thân xe & KHÔNG bị loại nhầm thành bóng đổ."""
        frame = np.full((1080, 1920, 3), 182, dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], True, (110, 110, 110), 3)

        # Vẽ xe màu bạc sáng trong Slot 3: thân bạc trung tính (125), nóc chói sáng (225) cắt ngang giữa xe, kính trước/sau & cản sau tối (55)
        pts3 = np.array(order_quad_corners(self.slots_dict["Slot 3"]), dtype=np.float32)
        mid_top = 0.5 * (pts3[0] + pts3[3])
        mid_bot = 0.5 * (pts3[1] + pts3[2])
        v = mid_bot - mid_top
        v_norm = v / (np.linalg.norm(v) + 1e-6)
        slot_ang = float(np.degrees(np.arctan2(v[1], v[0])))
        center = 0.5 * (mid_top + mid_bot)

        def _draw_rot(offset_along, w_box, l_box, col):
            c_pt = center + offset_along * v_norm
            r = ((float(c_pt[0]), float(c_pt[1])), (float(w_box), float(l_box)), float(slot_ang - 90.0))
            cv2.fillPoly(frame, [cv2.boxPoints(r).astype(np.int32)], col)

        _draw_rot(0.0, 86, 195, (122, 122, 122))
        _draw_rot(4.0, 50, 46, (225, 225, 225))
        _draw_rot(-42.0, 64, 38, (52, 52, 52))
        _draw_rot(48.0, 60, 30, (56, 56, 56))
        _draw_rot(82.0, 68, 22, (45, 45, 45))
        cx, cy = int(center[0]), int(center[1])

        res = self.detector.detect_slots_occupancy(frame, self.slots_dict)
        r3 = res["Slot 3"]
        self.assertTrue(r3["occupied"], "Xe màu bạc sáng trên nền xám KHÔNG được bị loại nhầm thành bóng đổ!")
        self.assertEqual(r3["alignment"], "ALIGNED")
        _, _, _, bh_full = cv2.boundingRect(r3["full_contour"])
        self.assertGreaterEqual(bh_full, 170, f"full_contour không được bị cắt đôi tại nóc bạc sáng (bh={bh_full})")

        # Đồng thời kiểm tra bóng đổ phẳng
        shadow_frame = np.full((1080, 1920, 3), 182, dtype=np.uint8)
        for pts in self.slots_dict.values():
            cv2.polylines(shadow_frame, [np.array(pts, dtype=np.int32)], True, (110, 110, 110), 3)
        cv2.ellipse(shadow_frame, (cx, cy), (45, 85), 0, 0, 360, (148, 148, 148), -1)
        shadow_frame = cv2.GaussianBlur(shadow_frame, (21, 21), 0)
        res_sh = self.detector.detect_slots_occupancy(shadow_frame, self.slots_dict)
        self.assertFalse(res_sh["Slot 3"]["occupied"], "Bóng đổ phẳng trên ô trống vẫn phải trả về False")

    def test_41_minimal_osd_labels_barrier_and_zones(self):
        """Nhan toi gian (chot 21/12): barie chi 4 trang thai OPEN / HOLD / CLOSED - FULL / CLOSED - WAIT (+ ERROR khi ket)."""
        from app import barrier_osd_label
        self.assertEqual(barrier_osd_label({"statusCode": "OPEN_ENTRY", "gateCommand": "OPEN"}), "BARIE: OPEN")
        self.assertEqual(barrier_osd_label({"statusCode": "OPEN_EXIT", "gateCommand": "OPEN"}), "BARIE: OPEN")
        self.assertEqual(barrier_osd_label({"statusCode": "EMERGENCY_OPEN", "gateCommand": "OPEN"}), "BARIE: OPEN")
        for code in ("HOLD_UNDER_BARRIER", "CLOSING_SOON", "WAIT_FRONT_CAR_CLEAR", "SLOT_MANEUVER_HOLD"):
            self.assertEqual(barrier_osd_label({"statusCode": code}), "BARIE: HOLD", code)
        self.assertEqual(barrier_osd_label({"statusCode": "LOT_FULL_DENIED", "gateCommand": "CLOSED"}), "BARIE: CLOSED - FULL")
        self.assertEqual(barrier_osd_label({"statusCode": "IDLE_CLOSED"}), "BARIE: CLOSED - WAIT")
        self.assertEqual(barrier_osd_label({"statusCode": "AUTO_CLOSED_PASSED"}), "BARIE: CLOSED - WAIT")
        self.assertEqual(barrier_osd_label({"statusCode": "LA", "gateCommand": "OPEN"}), "BARIE: OPEN")
        self.assertEqual(barrier_osd_label(None), "BARIE: CLOSED - WAIT")
        self.assertEqual(barrier_osd_label({"statusCode": "OPEN_ENTRY"}, arm_mismatch=True), "BARIE: ERROR")
        src = open(os.path.join(BASE_DIR, "app.py"), encoding="utf-8").read()
        self.assertIn('_draw_zone_tag(before_p, "OUT"', src, "Vung TRUOC (ngoai bai) phai ghi OUT")
        self.assertIn('_draw_zone_tag(after_p, "IN"', src, "Vung SAU (trong bai) phai ghi IN")
        for old in ("TRUOC (VAO)", "SAU (RA)", "DA KHOA 4 O - GIAM SAT XE", "DO DUNG - CHUA CO DAY", "DAY TRONG O - CHUA KET NOI"):
            self.assertNotIn(f'"{old}"', src, f"Con nhan cu: {old}")


    def test_42_charged_and_discharged_labels_from_esp(self):
        """21/12: ESP32 "full" -> A0n CHARGED, "stop" -> A0n DISCHARGED (ly do MANUAL/UNPLUG/RELAY chi o du lieu)."""
        import copy
        import threading
        from types import SimpleNamespace
        from app import SmartEVParkingApp, DEFAULT_SLOTS, parse_esp_charge_end, parse_esp_charging

        self.assertEqual(parse_esp_charge_end({"full": True}), (True, ""))
        self.assertEqual(parse_esp_charge_end({"stop": "unplug"}), (False, "UNPLUG"))
        self.assertEqual(parse_esp_charge_end({"stopReason": "RELAY"}), (False, "RELAY"))
        self.assertEqual(parse_esp_charge_end({"full": True, "stop": "MANUAL"}), (True, ""))
        self.assertEqual(parse_esp_charge_end({"stop": "BOOM"}), (False, ""))
        self.assertEqual(parse_esp_charge_end({"full": "yes"}), (False, ""))
        self.assertEqual(parse_esp_charge_end(None), (False, ""))
        self.assertTrue(parse_esp_charging({"status": "CHARGING"}))
        self.assertTrue(parse_esp_charging({"status": "PARKED", "chargePower": 40}))
        self.assertFalse(parse_esp_charging({"status": "PARKED"}))
        self.assertFalse(parse_esp_charging({"chargePower": "x"}))
        self.assertFalse(parse_esp_charging(None))

        drawn = []
        import app as app_mod
        orig_put = app_mod.cv2.putText

        def spy(img, text, *a, **k):
            drawn.append(str(text))
            return orig_put(img, text, *a, **k)

        def render(fresh):
            stub = SimpleNamespace(
                is_slots_locked=True, is_connected=False, var_pccc=False, demo_overrides=set(),
                slots=copy.deepcopy(DEFAULT_SLOTS), update_telemetry_cards=lambda: None,
                _is_esp_edge_fresh=lambda: fresh, _is_ev_detection_enabled=lambda: False,
                _draw_barrier_osd=lambda *a, **k: None, ev_chargers={}, barrier_controller=None,
                latest_barrier_state=None, _cable_osd_lock=threading.Lock(),
                detected_cables_osd={"connected": [], "in_slot_unplugged": [], "outside_unplugged": [],
                                     "port_markers": [], "plug_markers": [], "plug_labels": []}, pp_osd={})
            stub.slots["Slot 1"].update(occupied=True, alignment="ALIGNED", status="OCCUPIED", esp_charge_full=True)
            stub.slots["Slot 2"].update(occupied=True, alignment="ALIGNED", status="OCCUPIED", esp_stop_reason="UNPLUG")
            stub.slots["Slot 3"].update(occupied=False, esp_stop_reason="MANUAL")   # Xe da roi o -> khong hien DISCHARGED
            # Dang sac THAT (ESP32 bao) -> CHARGING; relay ho trong luc cap sac (stop RELAY) -> DISCHARGED uu tien
            stub.slots["Slot 4"].update(occupied=True, alignment="ALIGNED", status="PLUGGED", esp_charging=True)
            drawn.clear()
            app_mod.cv2.putText = spy
            try:
                SmartEVParkingApp.apply_osd(stub, np.zeros((1080, 1920, 3), dtype=np.uint8))
            finally:
                app_mod.cv2.putText = orig_put
            return list(drawn)

        txt = render(True)
        self.assertIn("A01 CHARGED", txt)
        self.assertIn("A02 DISCHARGED", txt)
        self.assertIn("A03 EMPTY", txt)
        self.assertIn("A04 CHARGING", txt)
        self.assertFalse(any("UNPLUG" == t or "MANUAL" in t for t in txt), txt)
        txt = render(False)   # Mat lien ket ESP32 -> khong tin du lieu cu
        self.assertNotIn("A01 CHARGED", txt)
        self.assertNotIn("A02 DISCHARGED", txt)
        self.assertNotIn("A04 CHARGING", txt)


    def test_43_camera_discovery_scans_esp32_subnet_hint(self):
        """21/12 (Wi-Fi truong T4): may tinh 10.11.112.x, camera/ESP32 o dai 10.11.64.0/21 -> phai quet them dai cua IP goi y.
        Gia lap mang hoan toan (khong gui goi that)."""
        import socket as real_socket
        from types import SimpleNamespace
        import app as A

        class _FakeSock:
            def setsockopt(self, *a): pass
            def settimeout(self, *a): pass
            def bind(self, *a): pass
            def sendto(self, *a): pass
            def recvfrom(self, *a): raise real_socket.timeout()
            def close(self): pass

        fake_socket = SimpleNamespace(socket=lambda *a, **k: _FakeSock(), AF_INET=real_socket.AF_INET,
                                      SOCK_DGRAM=real_socket.SOCK_DGRAM, IPPROTO_UDP=real_socket.IPPROTO_UDP,
                                      SOL_SOCKET=real_socket.SOL_SOCKET, SO_REUSEADDR=real_socket.SO_REUSEADDR,
                                      SO_BROADCAST=real_socket.SO_BROADCAST, timeout=real_socket.timeout)
        probed = []
        def fake_open(ip, port, timeout_s=0.3):
            probed.append(ip)
            return ip == "10.11.71.50"
        saved = (A.socket, A._tcp_port_open, A.get_local_ipv4, A._lookup_ip_by_mac_arp)
        A.socket, A._tcp_port_open = fake_socket, fake_open
        A.get_local_ipv4 = lambda: "10.11.112.128"
        A._lookup_ip_by_mac_arp = lambda *a, **k: None
        try:
            ip0, _ = A.discover_ezviz_camera_ip(timeout=0.6, preferred_mac="")
            self.assertIsNone(ip0, "Khong co goi y thi chi quet 10.11.112.0/21")
            self.assertFalse(any(p.startswith("10.11.71.") for p in probed))
            probed.clear()
            ip1, _ = A.discover_ezviz_camera_ip(timeout=0.6, preferred_mac="", extra_ips=["10.11.71.114", "", "abc", "192.168.1.5"])
            self.assertEqual(ip1, "10.11.71.50")
            self.assertTrue(any(p.startswith("10.11.112.") for p in probed), "Van quet dai cua may tinh truoc")
        finally:
            A.socket, A._tcp_port_open, A.get_local_ipv4, A._lookup_ip_by_mac_arp = saved


    def test_44_camera_discovery_finds_camera_on_windows_hotspot(self):
        """21/12: camera vao Mobile Hotspot cua may tinh (192.168.137.x) -> quet nhanh dai /24 cua card phu truoc dai truong.
        Gia lap mang hoan toan (khong gui goi that)."""
        import socket as real_socket
        from types import SimpleNamespace
        import app as A

        class _FakeSock:
            def setsockopt(self, *a): pass
            def settimeout(self, *a): pass
            def bind(self, *a): pass
            def sendto(self, *a): pass
            def recvfrom(self, *a): raise real_socket.timeout()
            def close(self): pass

        fake_socket = SimpleNamespace(socket=lambda *a, **k: _FakeSock(), AF_INET=real_socket.AF_INET,
                                      SOCK_DGRAM=real_socket.SOCK_DGRAM, IPPROTO_UDP=real_socket.IPPROTO_UDP,
                                      SOL_SOCKET=real_socket.SOL_SOCKET, SO_REUSEADDR=real_socket.SO_REUSEADDR,
                                      SO_BROADCAST=real_socket.SO_BROADCAST, timeout=real_socket.timeout,
                                      getaddrinfo=real_socket.getaddrinfo, gethostname=real_socket.gethostname)
        probed = []
        def fake_open(ip, port, timeout_s=0.3):
            probed.append(ip)
            return ip == "192.168.137.57"
        saved = (A.socket, A._tcp_port_open, A.get_local_ipv4, A._lookup_ip_by_mac_arp, A.get_local_ipv4_list)
        A.socket, A._tcp_port_open = fake_socket, fake_open
        A.get_local_ipv4 = lambda: "10.11.112.128"
        A.get_local_ipv4_list = lambda: ["10.11.112.128", "192.168.137.1"]
        A._lookup_ip_by_mac_arp = lambda *a, **k: None
        try:
            self.assertEqual(A._side_subnets_24("10.11.112.128", ["10.11.71.114", "172.20.5.9", "x"]), ["192.168.137", "172.20.5"])
            ip, model = A.discover_ezviz_camera_ip(timeout=0.6, preferred_mac="")
            self.assertEqual(ip, "192.168.137.57")
            self.assertIn("hotspot", model)
            self.assertFalse(any(p.startswith("10.11.") for p in probed), "Thay o hotspot thi khong can quet dai truong")
            A.get_local_ipv4_list = lambda: ["10.11.112.128"]
            self.assertEqual(A._side_subnets_24("10.11.112.128"), [])
        finally:
            A.socket, A._tcp_port_open, A.get_local_ipv4, A._lookup_ip_by_mac_arp, A.get_local_ipv4_list = saved

    def test_45_three_network_profiles_no_floors(self):
        """21/12: 3 che do Hotspot / Nhà / Trường theo dai mang cuc bo, bo chon tang."""
        import app as A
        self.assertEqual(A.IP_PROFILE_NAMES, ("Hotspot", "Nhà", "Trường"))
        self.assertFalse(hasattr(A, "DEFAULT_SCHOOL_FLOORS"))
        self.assertNotIn("school_floor", A.DEFAULT_CONFIG)
        self.assertEqual(A.profile_for_ip("192.168.137.48"), "Hotspot")
        self.assertEqual(A.profile_for_ip("192.168.1.139"), "Nhà")
        self.assertEqual(A.profile_for_ip("10.11.201.120"), "Trường")
        self.assertIsNone(A.profile_for_ip("abc"))
        ips = ["192.168.1.224", "192.168.137.1"]
        self.assertEqual(A.local_ip_for_profile("Hotspot", ips), "192.168.137.1")
        self.assertEqual(A.local_ip_for_profile("Trường", ips), "")
        # giu che do da luu khi may co mang do; neu khong -> tu chon (uu tien Hotspot)
        self.assertEqual(A.auto_pick_profile("Nhà", ips), "Nhà")
        self.assertEqual(A.auto_pick_profile("Trường", ips), "Hotspot")
        self.assertEqual(A.auto_pick_profile("Trường", ["10.11.112.128"]), "Trường")
        self.assertEqual(A.auto_pick_profile("", []), "Nhà")
        # cau hinh cu (co tang, IP Nha tro vao hotspot) -> chuyen doi sach
        old = {"active_ip_profile": "Nhà", "ip_presets": {"Nhà": "192.168.137.48", "Trường": "10.11.201.120"},
               "school_floor": "Tầng 4", "school_floor_ips": {"Tầng 4": "10.11.201.120"}}
        out = A.SmartEVParkingApp._normalize_ip_profiles(old, ["192.168.137.1"])
        self.assertEqual(out["ip_presets"]["Hotspot"], "192.168.137.48")
        self.assertEqual(out["ip_presets"]["Nhà"], A.DEFAULT_IP_PRESETS["Nhà"])
        self.assertEqual(out["active_ip_profile"], "Hotspot")
        self.assertEqual(out["camera_ip"], "192.168.137.48")
        self.assertNotIn("school_floor", old)

    def test_46_scan_only_selected_profile_network(self):
        """21/12: chon Hotspot -> chi quet 192.168.137.x qua card hotspot, khong quet mang nha/truong (gia lap, khong gui goi that)."""
        import socket as real_socket
        from types import SimpleNamespace
        import app as A

        class _FakeSock:
            def setsockopt(self, *a): pass
            def settimeout(self, *a): pass
            def bind(self, *a): pass
            def sendto(self, *a): pass
            def recvfrom(self, *a): raise real_socket.timeout()
            def close(self): pass

        fake_socket = SimpleNamespace(socket=lambda *a, **k: _FakeSock(), AF_INET=real_socket.AF_INET,
                                      SOCK_DGRAM=real_socket.SOCK_DGRAM, IPPROTO_UDP=real_socket.IPPROTO_UDP,
                                      SOL_SOCKET=real_socket.SOL_SOCKET, SO_REUSEADDR=real_socket.SO_REUSEADDR,
                                      SO_BROADCAST=real_socket.SO_BROADCAST, timeout=real_socket.timeout,
                                      getaddrinfo=real_socket.getaddrinfo, gethostname=real_socket.gethostname)
        probed = []
        def fake_open(ip, port, timeout_s=0.3):
            probed.append(ip)
            return ip == "192.168.137.48"
        saved = (A.socket, A._tcp_port_open, A.get_local_ipv4, A._lookup_ip_by_mac_arp, A.get_local_ipv4_list)
        A.socket, A._tcp_port_open = fake_socket, fake_open
        A.get_local_ipv4 = lambda: "192.168.1.224"
        A.get_local_ipv4_list = lambda: ["192.168.1.224", "192.168.137.1"]
        A._lookup_ip_by_mac_arp = lambda *a, **k: "192.168.1.139"   # ARP cu thuoc mang Nha -> phai bo qua
        try:
            ip, _model = A.discover_ezviz_camera_ip(timeout=0.6, local_ip="192.168.137.1")
            self.assertEqual(ip, "192.168.137.48")
            self.assertTrue(probed and all(p.startswith("192.168.137.") for p in probed), probed[:5])
        finally:
            A.socket, A._tcp_port_open, A.get_local_ipv4, A._lookup_ip_by_mac_arp, A.get_local_ipv4_list = saved

    def test_47_esp32_ip_per_profile_with_x_pattern(self):
        """21/12: IP ESP32 luu theo tung che do; dang 192.168.137.x = chua biet -> khong gui UDP toi dia chi gia."""
        import app as A
        self.assertEqual(A.DEFAULT_ESP_LAN_IPS["Hotspot"], "192.168.137.x")
        self.assertTrue(A.esp_ip_is_pattern("192.168.137.x"))
        self.assertTrue(A.esp_ip_is_pattern(""))
        self.assertFalse(A.esp_ip_is_pattern("192.168.137.62"))
        self.assertFalse(A.esp_ip_is_pattern("10.11.71.114:18892"))
        self.assertEqual(A.esp_host_for_link("192.168.1.x"), "")
        self.assertEqual(A.esp_host_for_link(" 192.168.137.62 "), "192.168.137.62")
        # cau hinh cu chi co 1 IP ESP32 (truong) -> vao muc Truong, Hotspot/Nha giu mau .x
        out = A.SmartEVParkingApp._normalize_ip_profiles({"esp_lan_ip": "10.11.71.114", "active_ip_profile": "Hotspot"},
                                                         ["192.168.137.1"])
        self.assertEqual(out["esp_lan_ips"], {"Hotspot": "192.168.137.x", "Nhà": "192.168.1.x", "Trường": "10.11.71.114"})
        self.assertEqual(out["esp_lan_ip"], "192.168.137.x")
        # da co bang theo che do -> giu nguyen gia tri that
        out2 = A.SmartEVParkingApp._normalize_ip_profiles(
            {"esp_lan_ips": {"Hotspot": "192.168.137.62"}, "active_ip_profile": "Hotspot"}, ["192.168.137.1"])
        self.assertEqual(out2["esp_lan_ip"], "192.168.137.62")
        self.assertEqual(out2["esp_lan_ips"]["Nhà"], "192.168.1.x")

    def test_48_overlay_toggles_display_only(self):
        """22/12: cong tac CHI hien thi khung tru EV / vung barie - mac dinh tat (anh sang phong hop khong deu)."""
        import inspect
        import app as A
        self.assertEqual(A.OVERLAY_DEFAULTS, {"show_ev_charger_osd": False, "show_barrier_osd": False})
        self.assertFalse(A.overlay_visible({}, "show_ev_charger_osd"))
        self.assertFalse(A.overlay_visible(None, "show_barrier_osd"))
        self.assertTrue(A.overlay_visible({"show_barrier_osd": True}, "show_barrier_osd"))
        self.assertFalse(A.overlay_visible({"show_ev_charger_osd": 0}, "show_ev_charger_osd"))
        with self.assertRaises(KeyError):
            A.overlay_visible({}, "khong_ton_tai")
        # Chi chan phan VE: nhan dien EV / barie van dung cong tac rieng (show_ev_chargers, barrier enabled)
        draw_src = inspect.getsource(A.SmartEVParkingApp._draw_barrier_osd)
        self.assertIn('overlay_visible(self.config, "show_barrier_osd")', draw_src)
        ev_src = inspect.getsource(A.SmartEVParkingApp._is_ev_detection_enabled)
        self.assertNotIn("show_ev_charger_osd", ev_src)

    def test_49_calib_lock_stable_against_double_outline_and_occlusion(self):
        """22/12: vien o 2 net (trong/ngoai lech ~15 px) va khung thieu o khong duoc xoa tien do khoa 4 o."""
        import app as A

        def board(dx=0, dy=0):
            xs = [398, 689, 1024, 1327]
            return {f"Slot {i + 1}": [[x + dx, 288 + dy], [x + dx, 600 + dy], [x + 240 + dx, 600 + dy], [x + 240 + dx, 288 + dy]]
                    for i, x in enumerate(xs)}

        outer, inner = board(), board(13, 16)        # do thuc 22/12: (398,288) <-> (411,304)
        hist = [outer, outer, outer]
        dec, shift, tol = A.calib_frame_decision(hist, inner, 0)
        self.assertEqual(dec, "stable")                # lech cheo ~20,6 px < 10% * 240 px = 24 px
        self.assertLessEqual(shift, tol)
        self.assertGreaterEqual(tol, 24.0)
        # trung vi van theo net ngoai (da so)
        med = A.calib_median_slots(hist + [inner])
        self.assertEqual(med["Slot 1"][0], [398, 288])
        # camera bi doi that (lech 80 px): 5 khung dau chi bi bo qua, khung thu 6 moi quet lai
        moved = board(80, 0)
        decs = [A.calib_frame_decision(hist, moved, k)[0] for k in range(A.CALIB_OUTLIER_RESET_FRAMES)]
        self.assertEqual(decs[:-1], ["outlier"] * (A.CALIB_OUTLIER_RESET_FRAMES - 1))
        self.assertEqual(decs[-1], "reset")
        # lich su rong -> chap nhan
        self.assertEqual(A.calib_frame_decision([], outer)[0], "stable")
        self.assertGreaterEqual(A.CALIB_MISSING_RESET_FRAMES, 8)

    def test_50_ev_box_snaps_to_block_edges_not_wires(self):
        """22/12: khung tru EV2 lech phai ~35 px (bam bo day) -> hut canh trai/phai ve mep khoi that."""
        import cv2
        from core.ai_detector import snap_ev_quad_vertical_edges
        img = np.full((1080, 1920, 3), 200, np.uint8)
        cv2.rectangle(img, (1258, 845), (1492, 995), (235, 235, 235), -1)       # mat khoi sang
        cv2.line(img, (1257, 845), (1257, 995), (120, 120, 120), 2)              # mep trai (bong)
        cv2.line(img, (1493, 845), (1493, 995), (120, 120, 120), 2)              # mep phai
        for k in range(6):                                                       # day dien cong, dut doan ben phai
            y = 860 + 22 * k
            cv2.line(img, (1515 + (k % 2) * 8, y), (1530 - (k % 2) * 6, y + 10), (60, 60, 60), 3)
        out = snap_ev_quad_vertical_edges(img, [[1285, 844], [1286, 996], [1532, 994], [1531, 842]])
        xs_left = [out[0][0], out[1][0]]
        xs_right = [out[2][0], out[3][0]]
        for x in xs_left:
            self.assertLessEqual(abs(x - 1257), 4)
        for x in xs_right:
            self.assertLessEqual(abs(x - 1493), 4)
        # khong co bien ro -> giu nguyen
        flat = np.full((1080, 1920, 3), 200, np.uint8)
        q = [[400, 800], [400, 950], [650, 950], [650, 800]]
        self.assertEqual(snap_ev_quad_vertical_edges(flat, q), q)

    def test_51_barrier_zone_snaps_to_inner_pencil_line(self):
        """22/12: vung Truoc phai bam NET BUT CHI (mo, ben trong), khong bam mep/bong tam bang (dam, ben ngoai)."""
        import cv2
        from core.barrier_detector import refine_zone_to_pencil_lines
        img = np.full((1080, 1920, 3), 215, np.uint8)
        border = np.array([[50, 345], [98, 60], [300, 40], [262, 325]], np.int32)   # mep tam bang: dam
        pencil = np.array([[72, 332], [114, 106], [284, 65], [247, 310]], np.int32)  # net but chi: mo
        cv2.polylines(img, [border], True, (150, 150, 150), 3)
        cv2.polylines(img, [pencil], True, (198, 198, 198), 2)
        start = [[70, 332], [119, 84], [281, 74], [246, 308]]                         # vung dang khoa (thua goc trai tren)
        out = refine_zone_to_pencil_lines(img, start)
        for got, want in zip(out, pencil.tolist()):
            self.assertLessEqual(float(np.hypot(got[0] - want[0], got[1] - want[1])), 8.0, (got, want))
        self.assertIsNone(refine_zone_to_pencil_lines(img, None))

    def test_52_slots_lock_persisted_on_lock_and_unlock(self):
        """22/12: khoa 4 o (ke ca tu dong) phai ghi slots_locked xuong config de lan mo sau dung lai bo toa do tot."""
        import inspect
        from types import SimpleNamespace
        import app as A
        self.assertIn("self._persist_slots_lock(True)", inspect.getsource(A.SmartEVParkingApp.lock_slots))
        self.assertIn("self._persist_slots_lock(False)", inspect.getsource(A.SmartEVParkingApp.unlock_slots))
        self.assertIn("self._persist_slots_lock(False)", inspect.getsource(A.SmartEVParkingApp.recalibrate_slots))
        writes = []
        fake = SimpleNamespace(config={}, _write_split_configs=lambda: writes.append(dict(fake.config)))
        A.SmartEVParkingApp._persist_slots_lock(fake, True)
        self.assertEqual(writes[-1]["slots_locked"], True)
        A.SmartEVParkingApp._persist_slots_lock(fake, False)
        self.assertEqual(writes[-1]["slots_locked"], False)
        # loi ghi file khong duoc lam sap app
        bad = SimpleNamespace(config={}, _write_split_configs=lambda: (_ for _ in ()).throw(OSError("disk")))
        A.SmartEVParkingApp._persist_slots_lock(bad, True)
        self.assertTrue(bad.config["slots_locked"])

    def test_53_lighting_cascade_for_slot_detection(self):
        """22/12: anh goc khong ra du 4 o -> do lai tren anh chuan hoa anh sang (giu toa do)."""
        import cv2
        from unittest import mock
        from core import ai_detector as AD
        yy, xx = np.mgrid[0:1080, 0:1920].astype(np.float32)
        img = np.clip(150.0 * (0.45 + 0.65 * xx / 1920.0), 0, 255).astype(np.uint8)   # sang lech trai -> phai
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        out = AD.normalize_lighting_for_detection(img, "median_flat_clahe")
        self.assertEqual(out.shape, img.shape)
        self.assertEqual(out.dtype, np.uint8)
        g_in = img[:, :, 0].astype(np.float32); g_out = out[:, :, 0].astype(np.float32)
        self.assertLess(abs(g_out[540, 1800] - g_out[540, 100]), 0.25 * abs(g_in[540, 1800] - g_in[540, 100]))
        self.assertEqual(AD.normalize_lighting_for_detection(img, "bilateral_flat_clahe").shape, img.shape)
        four = {f"Slot {i}": [[0, 0], [0, 10], [10, 10], [10, 0]] for i in range(1, 5)}
        calls = []
        def fake(frame, method="fast", epochs=80):
            calls.append(frame); return four if len(calls) == 2 else {}
        with mock.patch.object(AD, "train_and_detect_1000x", side_effect=fake):
            self.assertEqual(AD.auto_detect_parking_slots(img, allow_fallback=False), four)
        self.assertEqual(len(calls), 2)                     # goc that bai -> bien the 1 thanh cong, dung lai
        with mock.patch.object(AD, "train_and_detect_1000x", return_value=four) as m:
            AD.auto_detect_parking_slots(img, allow_fallback=False)
            self.assertEqual(m.call_count, 1)               # anh tot: khong ton them thoi gian

    def test_54_rescue_fourth_slot_by_group(self):
        """22/12: o thu 4 chi vuong DUNG 1 canh net trong mo -> cuu bang bang chung ca nhom."""
        from core.ai_detector import rescue_slot_by_group
        good = [{"area": 60000.0}, {"area": 68000.0}, {"area": 61000.0}]
        m = {"area": 67400.0, "min_cov": 0.65, "avg_cov": 0.90, "unenclosed_edges": [0]}
        self.assertTrue(rescue_slot_by_group(m, good))
        self.assertFalse(rescue_slot_by_group(dict(m, unenclosed_edges=[0, 2]), good))   # 2 canh hong
        self.assertFalse(rescue_slot_by_group(dict(m, min_cov=0.40), good))
        self.assertFalse(rescue_slot_by_group(dict(m, avg_cov=0.70), good))
        self.assertFalse(rescue_slot_by_group(dict(m, area=110000.0), good))              # qua to so voi nhom
        self.assertFalse(rescue_slot_by_group(m, good[:2]))                               # chua du 3 o hop le
        self.assertFalse(rescue_slot_by_group(None, good))

    def test_55_ev_layout_prior_projects_fixed_layout(self):
        """22/12: tru EV luon cung vi tri so voi 4 o -> ket qua do lech xa bi thay bang vi tri chieu tu bo cuc da duyet."""
        from core.ai_detector import apply_ev_layout_prior, project_layout_quads
        slots = {f"Slot {i + 1}": [[400 + 300 * i, 300], [400 + 300 * i, 600], [640 + 300 * i, 600], [640 + 300 * i, 300]] for i in range(4)}
        ev = {"Trụ sạc EV 1": [[470, 860], [470, 1000], [710, 1000], [710, 860]],
              "Trụ sạc EV 2": [[1258, 842], [1258, 994], [1493, 994], [1493, 842]]}
        anchor = {"slots": slots, "ev": ev}
        moved = {k: [[x + 25, y - 10] for x, y in q] for k, q in slots.items()}           # camera xe dich 25,-10
        pred = project_layout_quads(slots, moved, ev)
        self.assertEqual(sorted(map(tuple, pred["Trụ sạc EV 1"])), sorted((x + 25, y - 10) for x, y in ev["Trụ sạc EV 1"]))
        det = {"Trụ sạc EV 1": [[x + 30, y - 6] for x, y in ev["Trụ sạc EV 1"]],            # gan du kien -> giu
               "Trụ sạc EV 2": [[x - 120, y + 40] for x, y in ev["Trụ sạc EV 2"]]}          # bat nham -> thay
        out = apply_ev_layout_prior(moved, det, anchor)
        self.assertEqual(out["Trụ sạc EV 1"], det["Trụ sạc EV 1"])
        self.assertEqual(sorted(map(tuple, out["Trụ sạc EV 2"])), sorted((x + 25, y - 10) for x, y in ev["Trụ sạc EV 2"]))
        self.assertEqual(apply_ev_layout_prior(moved, det, None), det)                    # chua co moc -> giu nguyen
        out2 = apply_ev_layout_prior(moved, {}, anchor)                                   # khong do duoc -> dung du kien
        self.assertEqual(len(out2), 2)

    def test_56_barrier_zone_prior_guard_and_corner_limit(self):
        """22/12: vung barie sau khi bam net khong duoc lech qua 12 px so voi vung chieu tu bo cuc; gioi han dich goc."""
        import cv2
        from core import barrier_detector as BD
        self.assertEqual(BD.BARRIER_PRIOR_MAX_DEV_PX, 12.0)
        self.assertAlmostEqual(BD._poly_max_dev([[0, 0], [10, 0], [10, 10], [0, 10]], [[0, 0], [10, 0], [10, 13], [0, 10]]), 3.0, places=3)
        img = np.full((1080, 1920, 3), 215, np.uint8)
        cv2.polylines(img, [np.array([[72, 332], [114, 106], [284, 65], [247, 310]], np.int32)], True, (198, 198, 198), 2)
        start = [[70, 332], [119, 84], [281, 74], [246, 308]]
        limited = BD.refine_zone_to_pencil_lines(img, start, max_corner_px=6.0)
        for a, b in zip(limited, start):
            self.assertLessEqual(float(np.hypot(a[0] - b[0], a[1] - b[1])), 6.0 + 1e-6)
        import inspect
        src = inspect.getsource(BD.BarrierAutoController.reproject_and_resnap_to_slots)
        self.assertIn("BARRIER_PRIOR_MAX_DEV_PX", src)

    def test_57_layout_anchor_roundtrip_and_apply(self):
        """22/12: luu/doc bo cuc moc; khi khoa, tru EV di qua buoc so voi moc va moc duoc cap nhat."""
        import tempfile, os
        from types import SimpleNamespace
        from unittest import mock
        import app as A
        d = tempfile.mkdtemp(); path = os.path.join(d, "layout_anchor.json")
        slots = {f"Slot {i + 1}": [[400 + 300 * i, 300], [400 + 300 * i, 600], [640 + 300 * i, 600], [640 + 300 * i, 300]] for i in range(4)}
        ev = {"Trụ sạc EV 1": [[470, 860], [470, 1000], [710, 1000], [710, 860]], "Trụ sạc EV 2": [[1258, 842], [1258, 994], [1493, 994], [1493, 842]]}
        self.assertTrue(A.save_layout_anchor(slots, ev, path))
        self.assertEqual(A.load_layout_anchor(path)["ev"], ev)
        self.assertFalse(A.save_layout_anchor({"Slot 1": slots["Slot 1"]}, ev, path))      # thieu o -> khong ghi
        self.assertIsNone(A.load_layout_anchor(os.path.join(d, "khong_co.json")))
        applied = {}
        fake = SimpleNamespace(slots={k: {"points": v} for k, v in slots.items()},
                               ev_chargers={"Trụ sạc EV 1": {"points": [[x - 150, y] for x, y in ev["Trụ sạc EV 1"]]},
                                            "Trụ sạc EV 2": {"points": ev["Trụ sạc EV 2"]}})
        fake._apply_detected_ev_chargers = lambda e, force=False: [fake.ev_chargers.__setitem__(k, {"points": v}) for k, v in e.items()]
        with mock.patch.object(A, "LAYOUT_ANCHOR_FILE", path):
            A.SmartEVParkingApp._apply_ev_layout_prior_now(fake, None)
        self.assertEqual(sorted(map(tuple, fake.ev_chargers["Trụ sạc EV 1"]["points"])), sorted(map(tuple, ev["Trụ sạc EV 1"])))
        self.assertIn("self._apply_ev_layout_prior_now(None)", __import__("inspect").getsource(A.SmartEVParkingApp.lock_slots))

    def test_58_expand_outer_border_does_not_overshoot_outer_edge(self):
        """22/12: vien o 2 net - o da nam SAN tren net ngoai thi khong no them (truoc: no them ~16 px ra net chi mo ben ngoai)."""
        import cv2
        from core.ai_detector import expand_slots_to_outer_border
        img = np.full((1080, 1920), 200, np.uint8)
        q = {}
        for i, x in enumerate([400, 700, 1030, 1340]):
            cv2.rectangle(img, (x, 300), (x + 240, 600), 110, 2)
            cv2.rectangle(img, (x + 15, 315), (x + 225, 585), 130, 2)
            q[f"Slot {i + 1}"] = [[x + 15, 315], [x + 15, 585], [x + 225, 585], [x + 225, 315]]
        q["Slot 2"] = [[700, 300], [700, 600], [940, 600], [940, 300]]
        g = img.astype(np.float32)
        gx = cv2.Sobel(img, cv2.CV_16S, 1, 0, ksize=3).astype(np.float32)
        gy = cv2.Sobel(img, cv2.CV_16S, 0, 1, ksize=3).astype(np.float32)
        ink = np.clip(cv2.GaussianBlur(g, (31, 31), 0) - g, 0, 255)
        out = expand_slots_to_outer_border(q, gx, gy, ink, energy_offset=(0, 0),
                                           right_vec=np.array([1, 0], np.float32), up_vec=np.array([0, -1], np.float32))
        for got, want in zip(sorted(map(tuple, out["Slot 2"])), sorted(map(tuple, q["Slot 2"]))):
            self.assertLessEqual(float(np.hypot(got[0] - want[0], got[1] - want[1])), 3.0)   # o 2 giu nguyen
        xs_s1 = sorted(p[0] for p in out["Slot 1"])
        self.assertLessEqual(abs(xs_s1[0] - 400), 3)                                          # o 1 no ra net ngoai
        self.assertLessEqual(abs(xs_s1[-1] - 640), 3)


    def test_59_evgun_head_must_be_within_slot_lateral_span(self):
        """22/12: xe do lech/nghieng -> khong lay dau day dupont module ben canh o lam EVGun."""
        from core.plug_port_locator import slot_lateral_range, _within_slot_lateral, GUN_SLOT_LAT_MARGIN
        slot = [[400, 300], [400, 600], [640, 600], [640, 300]]
        rng = slot_lateral_range(slot)
        self.assertAlmostEqual(GUN_SLOT_LAT_MARGIN, 0.20)
        self.assertTrue(_within_slot_lateral((520, 640), rng))        # giua o, phia duoi (huong tru sac)
        self.assertTrue(_within_slot_lateral((360, 620), rng))        # lech trai 40 px < 20% * 240
        self.assertFalse(_within_slot_lateral((300, 560), rng))       # dau day module ben trai o
        self.assertFalse(_within_slot_lateral((760, 560), rng))
        self.assertIsNone(slot_lateral_range(None))
        import inspect, core.plug_port_locator as P
        self.assertIn("_within_slot_lateral(hp, slot_lat)", inspect.getsource(P._locate_slot_core))

    def test_60_wired_gun_plugged_sideways_is_detected(self):
        """22/12: EVGun cam NGANG tu ben trai, nam sat duoi xe, co day xanh -> DA CAM; khong day / khong cham -> khong."""
        import cv2
        from core.plug_port_locator import infer_wired_gun
        def scene(gun=True, wire=True, touch=True):
            img = np.full((1080, 1920, 3), (205, 205, 205), np.uint8)
            cv2.rectangle(img, (440, 300), (570, 590), (40, 170, 210), -1)            # than xe vang
            cv2.rectangle(img, (455, 500), (555, 540), (40, 40, 40), -1)              # kinh sau den (trong loi than xe)
            gy = 575 if touch else 680
            if gun:
                cv2.rectangle(img, (400, gy - 10), (520, gy + 10), (45, 45, 45), -1)  # than sung den nam ngang
            if wire:
                cv2.line(img, (400, gy), (330, gy + 120), (200, 120, 40), 6)          # day xanh (BGR) noi dau ngoai
            return img
        car = np.array([[440, 300], [440, 590], [570, 590], [570, 300]])
        self.assertIsNotNone(infer_wired_gun(scene(), car, (505.0, 900.0)))
        self.assertIsNone(infer_wired_gun(scene(wire=False), car, (505.0, 900.0)))   # khoi den khong day -> khong
        self.assertIsNone(infer_wired_gun(scene(touch=False), car, (505.0, 900.0)))  # khong cham duoi xe -> khong
        self.assertIsNone(infer_wired_gun(scene(gun=False), car, (505.0, 900.0)))    # chi co kinh sau den -> khong

    def test_61_port_gun_only_near_own_slot(self):
        """22/12: EVGun/Port bi keo ra module gan tuong ngoai o -> bo, khong tinh la da cam."""
        from core.plug_port_locator import in_slot_zone, _restrict_to_slot_zone
        slot = [[400, 300], [400, 600], [640, 600], [640, 300]]
        self.assertTrue(in_slot_zone((520, 580), slot))
        self.assertTrue(in_slot_zone((520, 690), slot))          # duoi o 30% (phia tru sac)
        self.assertFalse(in_slot_zone((250, 560), slot))         # module ben trai o
        self.assertFalse(in_slot_zone((520, 760), slot))         # qua xa phia duoi
        far_gun = {"gun_poly": np.array([[230, 540], [270, 540], [270, 600], [230, 600]], np.float32),
                   "port_poly": np.array([[560, 570], [600, 570], [600, 590], [560, 590]], np.float32),
                   "touching": True, "gap_px": 0.0, "pin_tip": (250, 570)}
        out = _restrict_to_slot_zone(dict(far_gun), slot)
        self.assertIsNone(out["gun_poly"]); self.assertFalse(out["touching"]); self.assertIsNotNone(out["port_poly"])

    def test_62_reject_slot_set_inconsistent_with_anchor(self):
        """22/12: khi xe che vien A01, bo do lay hinh ke chi tren tam barie lam 'o 1' -> phai loai ca bo."""
        import inspect
        import app as A
        from core.ai_detector import slots_consistent_with_anchor
        gold = {"Slot 1": [[405, 304], [399, 610], [635, 604], [640, 288]], "Slot 2": [[689, 284], [689, 605], [965, 601], [960, 278]],
                "Slot 3": [[1023, 278], [1023, 603], [1285, 600], [1272, 277]], "Slot 4": [[1326, 279], [1341, 603], [1584, 600], [1565, 288]]}
        bad = dict(gold); bad["Slot 1"] = [[87, 107], [42, 373], [259, 347], [297, 54]]      # do thuc 13:59
        self.assertFalse(slots_consistent_with_anchor(bad, gold))
        moved = {k: [[x + 30, y - 12] for x, y in q] for k, q in gold.items()}            # camera xe dich nhe
        self.assertTrue(slots_consistent_with_anchor(moved, gold))
        self.assertTrue(slots_consistent_with_anchor(gold, None))                          # chua co moc -> khong chan
        self.assertIn("slots_consistent_with_anchor", inspect.getsource(A.SmartEVParkingApp._apply_auto_realigned_board))
        self.assertIn("slots_consistent_with_anchor", inspect.getsource(A.SmartEVParkingApp._process_calibration_frame))

    def test_63_alignment_uses_car_body_not_attached_gun(self):
        """22/12: EVGun / day dinh vao vien xe khong duoc lam xe bi danh gia lech."""
        import cv2
        from core.car_detector import strip_thin_attachments
        m = np.zeros((900, 900), np.uint8)
        cv2.rectangle(m, (400, 300), (530, 590), 255, -1)                 # than xe 130 x 290
        cv2.rectangle(m, (300, 560), (420, 582), 255, -1)                 # EVGun 22 px dinh ngang ben trai
        cnt = max(cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
        body = strip_thin_attachments(cnt)
        x, y, w, h = cv2.boundingRect(body)
        self.assertGreaterEqual(x, 395)                                    # da got than sung
        self.assertLessEqual(abs(w - 131), 8)
        plain = max(cv2.findContours(m[:, 390:], cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
        self.assertIs(strip_thin_attachments(plain), plain)               # khong dinh gi -> giu nguyen

    def test_64_gun_removed_counts_as_unplug_even_with_pwm(self):
        """22/12: rut sung ra khoi khung -> phai co bang chung RUT ke ca khi ESP32 dang cap PWM."""
        import inspect
        import app as A
        self.assertTrue(A.gun_absent_evidence({"touching": False, "gun_poly": None}))
        self.assertFalse(A.gun_absent_evidence({"touching": True, "gun_poly": None}))
        self.assertFalse(A.gun_absent_evidence({"touching": False, "gun_poly": [[0, 0], [1, 0], [1, 1], [0, 1]]}))
        self.assertFalse(A.gun_absent_evidence({"touching": False, "gun_poly": None, "wired_gun": True}))
        src = inspect.getsource(A.SmartEVParkingApp._locate_plug_port)
        self.assertIn("unplug_ev = gun_absent or gun_separated or run_back or (esp_pwm <= 0", src)
        # sung nam doc duoi xe: khong co khung EVGun nhung khoi den o Port dai gap doi -> KHONG duoc coi la da rut
        self.assertFalse(A.gun_absent_evidence({"touching": False, "gun_poly": None}, {"run_ratio": 1.9}))
        self.assertFalse(A.gun_absent_evidence({"touching": False, "gun_poly": None}, {"plug_inferred": True}))
        self.assertTrue(A.gun_absent_evidence({"touching": False, "gun_poly": None}, {"run_ratio": 1.05}))
        from core import plug_port_locator as P
        self.assertLessEqual(P.WIRE_BLUE_S, 72)                                         # day xanh that S 72-80
        sq = [[0, 0], [1, 0], [1, 1], [0, 1]]
        self.assertTrue(A.gun_separated_evidence({"gun_poly": sq, "port_poly": sq, "gap_raw": 40.0}, {"gun_poly": sq, "port_poly": sq}))
        self.assertFalse(A.gun_separated_evidence({"gun_poly": sq, "port_poly": sq, "gap_raw": 3.0}, {"gun_poly": sq, "port_poly": sq}))
        self.assertFalse(A.gun_separated_evidence({"gun_poly": sq, "port_poly": sq, "gap_raw": 40.0, "touching": True}, {}))
        self.assertIn("unplug_ev = gun_absent or gun_separated or run_back or (esp_pwm <= 0", inspect.getsource(A.SmartEVParkingApp._locate_plug_port))
        from core.plug_port_locator import gun_port_inline
        port = [[500, 580], [560, 580], [560, 596], [500, 596]]                       # khoi den Port ngang, day 16
        self.assertTrue(gun_port_inline([[420, 581], [500, 581], [500, 595], [420, 595]], port))   # thang hang noi dai
        self.assertFalse(gun_port_inline([[420, 600], [500, 600], [500, 614], [420, 614]], port))  # sat nhung lech xuong
        self.assertFalse(gun_port_inline([[470, 520], [484, 520], [484, 600], [470, 600]], port))  # vuong goc
        sq_port = [[500, 578], [518, 578], [518, 598], [500, 598]]                    # Port gan vuong 18x20
        self.assertTrue(gun_port_inline([[420, 581], [500, 581], [500, 595], [420, 595]], sq_port))   # sung ngang thang hang
        self.assertFalse(gun_port_inline([[420, 610], [500, 610], [500, 624], [420, 624]], sq_port))  # sung ngang nhung lech xuong
        fused = {"esp": {"slots": [{"id": "A01", "soc": 23.4}, {"id": "A02"}, {"id": "A03", "soc": 104}, {"id": "X9", "soc": 5}]}}
        self.assertEqual(A.parse_hub_soc(fused), {"Slot 1": 23, "Slot 3": 100})            # % pin hien tren camera
        self.assertEqual(A.parse_hub_soc(None), {})
        self.assertEqual(A.fetch_hub_soc("http://127.0.0.1:1/khong-co", timeout=0.2), {})
        body = np.array([[437, 306], [437, 598], [576, 598], [576, 306]])
        huge = np.array([[407, 225], [407, 606], [632, 606], [632, 225]])
        self.assertIs(A.pick_car_contour({"contour": body, "full_contour": huge}), body)   # full phinh -> dung than xe
        near = body + np.array([[-3, 0], [-3, 0], [3, 0], [3, 0]])
        self.assertIs(A.pick_car_contour({"contour": body, "full_contour": near}), near)
        from core import plug_port_locator as PP
        self.assertGreater(PP.RUN_PLUG_CAR_FRAC, PP.RUN_UNPLUG_CAR_FRAC)
        self.assertTrue(80 / 136 <= PP.RUN_UNPLUG_CAR_FRAC and 144 / 136 >= PP.RUN_PLUG_CAR_FRAC)   # do thuc 14:45
        L = PP.CarFrameLock()
        car = np.array([[437, 306], [437, 598], [576, 598], [576, 306]], np.float32)
        for k in range(3):
            L.update("Slot 1", car + k, float(k))
        self.assertTrue(L.is_locked("Slot 1"))
        hand = np.array([[300, 200], [300, 650], [700, 650], [700, 200]], np.float32)   # tay che
        out = L.update("Slot 1", hand, 4.0)
        self.assertTrue(L.occluded("Slot 1")); self.assertLess(abs(cv2.boundingRect(out.astype(np.int32))[2] - 140), 5)
        L.update("Slot 1", car, 5.0); self.assertFalse(L.occluded("Slot 1"))   # bo tay -> het che, van khung cu
        moved = car + np.array([0, 150], np.float32)                                   # xe doi cho that
        for k in range(5):
            out = L.update("Slot 1", moved, 6.0 + k)
        self.assertGreater(cv2.boundingRect(out.astype(np.int32))[1], 400)
        L.reset("Slot 1"); self.assertFalse(L.is_locked("Slot 1"))
        L3 = PP.CarFrameLock()
        for k in range(3):
            L3.update("S", car, float(k))
        big = np.array([[430, 300], [430, 604], [583, 604], [583, 300]], np.float32)   # mat na AI phinh ~10% (cung tam)
        for k in range(8):
            o3 = L3.update("S", big, 3.0 + k)
        self.assertLess(abs(cv2.boundingRect(o3.astype(np.int32))[2] - 140), 3)       # khung DA KHOA khong doi kich thuoc
        # 23/12: xe xoay tai cho 15 do >= 3s -> giu nguyen kich thuoc (L,W) nhung xoay khung theo goc xe
        ctr = car.mean(axis=0)
        rot15 = PP._rotate_shift_poly(car, ctr, ctr, 15.0)
        for k in range(5):
            o_rot = L3.update("S", rot15, 12.0 + k)
        _, l_rot, w_rot, th_rot = PP._rect_pose(o_rot)
        _, l_ori, w_ori, th_ori = PP._rect_pose(car)
        self.assertLess(abs(l_rot - l_ori), 2.0); self.assertLess(abs(w_rot - w_ori), 2.0)
        self.assertLess(abs(PP._ang_signed_diff(th_rot, (th_ori + 15.0) % 180.0)), 2.0)
        # 23/12: xe bi nhac (khung nhay loan) roi dat sang vi tri moi + co phoi canh moi >= 3s -> hieu chuan sach
        L4 = PP.CarFrameLock()
        for k in range(3):
            L4.update("S", car, float(k))
        L4.update("S", car + np.array([80, -30], np.float32), 4.0)                    # tay dang nhac xe
        new_car = np.array([[445, 270], [445, 540], [580, 540], [580, 270]], np.float32)  # dich len + ngan hon 22px
        for k in range(5):
            o4 = L4.update("S", new_car, 5.0 + k)
        _, l4, w4, _ = PP._rect_pose(o4)
        self.assertLess(abs(l4 - 270.0), 2.0); self.assertLess(abs(w4 - 135.0), 2.0)
        st = {}; car = {"Slot 1": {"occupied": True, "alignment": "ALIGNED"}}; empty = {"Slot 1": {"occupied": False}}
        A.apply_occupancy_lock(car, st, lambda s: None, 0.0); A.apply_occupancy_lock(car, st, lambda s: None, 3.5)
        self.assertTrue(A.apply_occupancy_lock(empty, st, lambda s: 5.3, 4.0)["Slot 1"]["occupied"])    # SA 5.3cm -> giu
        self.assertTrue(A.apply_occupancy_lock(empty, st, lambda s: 5.3, 60.0)["Slot 1"]["occupied"])
        self.assertFalse(A.apply_occupancy_lock(empty, st, lambda s: 40.0, 61.0)["Slot 1"]["occupied"])  # SA trong -> mo
        st = {}; A.apply_occupancy_lock(car, st, None, 0.0); A.apply_occupancy_lock(car, st, None, 3.5)
        self.assertTrue(A.apply_occupancy_lock(empty, st, lambda s: None, 4.0)["Slot 1"]["occupied"])
        self.assertFalse(A.apply_occupancy_lock(empty, st, lambda s: None, 10.5)["Slot 1"]["occupied"])  # khong SA: 6s
        st = {}; A.apply_occupancy_lock(car, st, None, 0.0)                                             # chua du 3s
        self.assertFalse(A.apply_occupancy_lock(empty, st, lambda s: 5.0, 1.0)["Slot 1"]["occupied"])
        from core import car_segmenter as CS
        slot = [[400, 300], [400, 620], [650, 620], [650, 300]]
        car_m = np.zeros((400, 320), np.float32); cv2.rectangle(car_m, (100, 40), (220, 320), 1.0, -1)   # 120x280
        gun_m = np.zeros((400, 320), np.float32); cv2.rectangle(gun_m, (20, 300), (240, 330), 1.0, -1)   # sung mong
        big_m = np.zeros((400, 320), np.float32); big_m[20:390, 20:300] = 1.0                            # ca o
        c = CS.pick_car_mask(np.array([0.1, 0.4, 0.3]), [gun_m, big_m, car_m], (370, 270), (1080, 1920), slot)
        self.assertIsNotNone(c)
        L, W = CS.shape_of(c); self.assertTrue(250 <= L <= 300 and 100 <= W <= 140)
        self.assertIsNone(CS.pick_car_mask(np.array([0.5]), [big_m], (370, 270), (1080, 1920), slot))      # o trong
        self.assertTrue(CS.plausible_car(c))
        h = []
        self.assertIsNone(A.ratio_decision(h, 1.2)); self.assertIsNone(A.ratio_decision(h, 1.2))
        self.assertTrue(A.ratio_decision(h, 1.2))
        for _ in range(3): A.ratio_decision(h, 0.9)
        self.assertIsNone(A.ratio_decision(h, 0.9))               # giua 2 nguong -> giu
        self.assertIsNone(A.ratio_decision(h, None))              # mat Port -> giu
        for _ in range(3): A.ratio_decision(h, 0.7)
        self.assertFalse(A.ratio_decision(h, 0.7))
        body = np.array([[400, 300], [400, 600], [520, 600], [520, 300]], np.float32)
        on = {"gun_poly": np.array([[430, 400], [430, 480], [480, 480], [480, 400]], np.float32), "touching": True}
        self.assertIsNone(PP._drop_gun_on_body(on, body)["gun_poly"])
        off = {"gun_poly": np.array([[330, 590], [330, 615], [430, 615], [430, 590]], np.float32), "touching": True}
        self.assertIsNotNone(PP._drop_gun_on_body(off, body)["gun_poly"])
        body2 = np.array([[400, 300], [400, 600], [520, 600], [520, 300]], np.float32)
        run = {"pc": np.array([460, 590], np.float32), "pa": np.array([-1, 0], np.float32), "s_lo": -60.0, "s_hi": 110.0, "w": 10.0, "out_sign": 1.0}
        img = np.full((800, 800, 3), 150, np.uint8)
        cv2.rectangle(img, (352, 585), (510, 595), (30, 30, 30), -1)                               # khoi den: 48px ngoai xe
        o = PP.split_run_by_body({"port_run": run, "port_poly": np.zeros((4, 2), np.float32), "car_w": 120.0}, body2, img)
        self.assertIsNotNone(o["gun_poly"]); self.assertLess(abs(o["pin_tip"][0] - 400), 6)     # dau kim = mep khung xe
        self.assertGreaterEqual(float(np.asarray(o["port_poly"])[:, 0].min()), 396)              # Port chi TRONG xe
        run2 = dict(run, s_lo=-50.0, s_hi=50.0)                                                    # khoi den gon trong xe
        img2 = np.full((800, 800, 3), 150, np.uint8); cv2.rectangle(img2, (410, 585), (510, 595), (30, 30, 30), -1)
        self.assertIsNone(PP.split_run_by_body({"port_run": run2, "port_poly": np.zeros((4, 2), np.float32), "car_w": 120.0}, body2, img2).get("gun_poly"))
        img4 = np.full((800, 800, 3), 150, np.uint8); cv2.rectangle(img4, (410, 585), (575, 595), (30, 30, 30), -1)
        run4 = dict(run, s_lo=-115.0, s_hi=50.0)                                                   # den tho ra BEN PHAI xe
        self.assertIsNone(PP.split_run_by_body({"port_run": run4, "port_poly": np.zeros((4, 2), np.float32), "car_w": 120.0}, body2, img4).get("gun_poly"))
        run3 = {"pc": np.array([460, 625], np.float32), "pa": np.array([-1, 0], np.float32), "s_lo": -70.0, "s_hi": 110.0, "w": 60.0, "out_sign": 1.0}
        img3 = np.full((800, 800, 3), 150, np.uint8)
        cv2.rectangle(img3, (420, 585), (515, 598), (30, 30, 30), -1)                              # Port: duoi xe (trong)
        cv2.rectangle(img3, (360, 602), (515, 628), (30, 30, 30), -1)                              # sung nam NGANG duoi mep xe
        o3 = PP.split_run_by_body({"port_run": run3, "port_poly": np.zeros((4, 2), np.float32), "car_w": 120.0}, body2, img3)
        self.assertTrue(o3.get("gun_from_run"))
        self.assertLessEqual(float(np.asarray(o3["gun_poly"])[:, 0].max()), 404)                  # EVGun = phan VUOT ngoai canh xe
        self.assertGreaterEqual(float(np.asarray(o3["port_poly"])[:, 0].min()), 396)              # Port = trong be ngang xe
        q = np.array([[0, 0], [10, 0], [10, 5], [0, 5]], np.float32)
        self.assertTrue(np.allclose(PP.smooth_display_poly(q, q + 1), q))                          # rung nho -> giu
        self.assertTrue(np.allclose(PP.smooth_display_poly(q, q + 50), q + 50))                    # di chuyen that -> theo
        h2 = []
        for _ in range(3): A.ratio_decision(h2, 1.2, outside=True)
        self.assertTrue(A.ratio_decision(h2, 1.2, outside=True))
        for _ in range(3): A.ratio_decision(h2, 1.2, outside=False)        # khong con khoi den ngoai xe -> rut
        self.assertFalse(A.ratio_decision(h2, 1.2, outside=False))
        class _Seg:
            ok = True
            def __init__(self): self.v = {}
            def get_with_t(self, s): return self.v.get(s)
        sg, vt = _Seg(), {}
        occ = {"Slot 4": {"occupied": True}}
        for k in range(3):
            sg.v["Slot 4"] = (None, float(k)); r = A.apply_ai_car_veto(occ, sg, vt)
        self.assertFalse(r["Slot 4"]["occupied"])                                  # 3 lan AI khong thay xe -> trong
        sg.v["Slot 4"] = (np.zeros((4, 2)), 9.0); self.assertTrue(A.apply_ai_car_veto(occ, sg, vt)["Slot 4"]["occupied"])
        self.assertIn("Slot 4", vt["_cand"])                                       # o bi ep trong van duoc AI xet lai
        self.assertEqual(A.OCCLUSION_HOLD_SEC, 10.0)
        class _C:
            _last_pub = ({"Slot 1": {"occupied": True}}, {}, None, 0.0)
            def __init__(self): self.sent = 0
            def _publish_web_bridge_direct(self, *a, **k): self.sent += 1
            def after(self, *a): pass
        cc = _C(); cc._last_new_frame_t = __import__("time").monotonic() - 5.0
        A.SmartEVParkingApp._camloss_hold_tick(cc); self.assertEqual(cc.sent, 1)       # mat hinh 5s -> gui lai ket qua cuoi
        cc._last_new_frame_t -= 20.0; cc._camloss_pub_t = 0.0
        occ_flags = []
        cc._publish_web_bridge_direct = lambda *a, **k: occ_flags.append(k.get("occluded"))
        A.SmartEVParkingApp._camloss_hold_tick(cc); self.assertEqual(occ_flags, [True])   # qua 15s -> bao ngay mat Camera
        _src_all = inspect.getsource(A.SmartEVParkingApp)
        self.assertEqual(_src_all.count("if self._occlusion_hold_tick(scene_ok):"), 2)   # ca 2 nhanh bi che deu giu ket qua
        class _H:
            scene_has_parking_lot = False
            _last_pub = ({"Slot 1": {"occupied": True}}, {}, None, 0.0)
            def __init__(self): self.sent = []
            def _publish_web_bridge_direct(self, *a, **k): self.sent.append(k.get("occluded"))
            def after(self, *a): pass
        h = _H()
        self.assertTrue(A.SmartEVParkingApp._occlusion_hold_tick(h, False)); self.assertEqual(h.sent, [False])
        h._occl_since -= A.OCCLUSION_HOLD_SEC + 1
        self.assertTrue(A.SmartEVParkingApp._occlusion_hold_tick(h, False))            # qua han: van GIU (khong xoa)
        self.assertEqual(h.sent[-1], True)                                              # ...nhung bao occluded cho ESP32
        self.assertFalse(A.SmartEVParkingApp._occlusion_hold_tick(h, True))            # het che
        import tempfile, json as _js, time as _tm
        _p = tempfile.mktemp(suffix=".json")
        with open(_p, "w", encoding="utf-8") as _f:
            _js.dump({"t": _tm.time(), "slots": {"Slot 1": {"occupied": True, "cable_state": "CONNECTED", "status": "CHARGING"},
                                                  "Slot 2": {"occupied": False}}}, _f)
        st0 = A.load_startup_state(100.0, _p)
        self.assertEqual(st0["pending"], {"Slot 1"})
        empty = {"Slot 1": {"occupied": False}, "Slot 2": {"occupied": False}}
        r, oc = A.startup_state_merge(st0, empty, 103.0)                         # 3s sau khi mo lai: dung trang thai luu
        self.assertTrue(r["Slot 1"]["occupied"]); self.assertEqual(r["Slot 1"]["cable_state"], "CONNECTED"); self.assertFalse(oc)
        r, oc = A.startup_state_merge(st0, empty, 100.0 + A.OCCLUSION_HOLD_SEC + 1) # qua 10s chua nhan lai -> bao occluded
        self.assertTrue(oc)
        r, oc = A.startup_state_merge(st0, {"Slot 1": {"occupied": True}}, 115.0)  # nhan lai duoc xe -> het che do luu
        self.assertFalse(oc); self.assertFalse(st0["pending"])
        __import__("os").remove(_p)
        # 22/12 (phien chay that) cong chuyen dong theo o
        from core.motion_gate import MotionGate, hold_busy_slots
        mg, stab = MotionGate(), {}
        sl = {"Slot 1": [[100, 100], [100, 300], [220, 300], [220, 100]]}
        f0 = np.full((500, 400, 3), 150, np.uint8)
        mg.update(f0, sl, 0.0); self.assertFalse(mg.update(f0, sl, 1.5)["Slot 1"])          # dung yen -> khong ban
        f1 = f0.copy(); cv2.rectangle(f1, (90, 150), (230, 320), (60, 90, 160), -1)          # tay che
        self.assertTrue(mg.update(f1, sl, 2.0)["Slot 1"])
        good = {"Slot 1": {"occupied": True, "cable_state": "CONNECTED"}}
        hold_busy_slots(good, {"Slot 1": False}, stab)
        held = hold_busy_slots({"Slot 1": {"occupied": False}}, {"Slot 1": True}, stab)
        self.assertTrue(held["Slot 1"]["occupied"]); self.assertEqual(held["Slot 1"]["cable_state"], "CONNECTED")
        self.assertTrue(mg.update(f1, sl, 2.5)["Slot 1"])                                    # chua dung yen du 1 s
        self.assertFalse(mg.update(f1, sl, 3.6)["Slot 1"])
        # trong tai AI: vien mau CO DANG XE -> khong bac bo; AI thay xe de vach -> xac nhan MISALIGNED
        class _S2:
            ok = True
            def __init__(self): self.v = {}
            def get_with_t(self, s): return self.v.get(s)
        sg2, vt2 = _S2(), {"_slot_pts": {"Slot 2": [[686, 274], [688, 596], [962, 588], [952, 265]]}}
        car_c = np.array([[740, 300], [740, 580], [860, 580], [860, 300]])
        occ2 = {"Slot 2": {"occupied": True, "contour": car_c, "full_contour": car_c}}
        for k in range(4):
            sg2.v["Slot 2"] = (None, float(k)); r2 = A.apply_ai_car_veto(occ2, sg2, vt2)
        self.assertTrue(r2["Slot 2"]["occupied"], "xe bac do dung: vien mau co dang xe -> khong bi ep trong")
        strad = np.array([[880, 300], [880, 580], [1000, 580], [1000, 300]])                 # de vach sang o ben
        sg3, vt3 = _S2(), {"_slot_pts": vt2["_slot_pts"]}
        for k in range(4):
            sg3.v["Slot 2"] = (strad, float(k)); r3 = A.apply_ai_car_veto({"Slot 2": {"occupied": False}}, sg3, vt3)
        self.assertTrue(r3["Slot 2"]["occupied"]); self.assertEqual(r3["Slot 2"]["alignment"], "MISALIGNED")
        _src_pub = inspect.getsource(A.SmartEVParkingApp)
        self.assertIn("self._last_direct_pub = time.monotonic()", _src_pub)                # luong AI danh dau
        self.assertIn("ai_publishing and not getattr(self, \"demo_overrides\", None)", _src_pub)   # giao dien nhuong
        osd_src = inspect.getsource(A.SmartEVParkingApp)
        self.assertIn('esp_stop_osd and not cable_conn and not info.get("esp_charging")', osd_src)   # cam lai -> khong ghi DISCHARGED


if __name__ == "__main__":
    print("=" * 80)
    print("           BẮT ĐẦU CHẠY BỘ KIỂM THỬ TỰ ĐỘNG CHO AI VISION MONITOR")
    print("=" * 80)
    unittest.main(verbosity=2)
