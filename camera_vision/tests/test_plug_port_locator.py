#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kiem thu bo dinh vi CONG SAC (tim) / SUNG SAC + kim (vang) / DA CAM (xanh la) tren anh that 18/12/2026."""
import json
import os
import sys
import unittest

import cv2
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.car_detector import EVCarDetector  # noqa: E402
from core import plug_port_locator as ppl  # noqa: E402

DATA = os.path.join(BASE_DIR, "tests", "data")


def _run(img_name):
    img = cv2.imread(os.path.join(DATA, img_name))
    with open(os.path.join(BASE_DIR, "tests", "data", "slots_config_anh_mau_20261218.json"), encoding="utf-8") as f:
        slots = {k: v["points"] for k, v in json.load(f).items()}
    with open(os.path.join(BASE_DIR, "tests", "data", "ev_chargers_config_anh_mau_20261218.json"), encoding="utf-8") as f:
        evs = [np.mean(np.array(v["points"], np.float32), axis=0) for v in json.load(f).values() if len(v.get("points", [])) >= 4]
    raw = EVCarDetector().detect_slots_occupancy(img, slots)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    out = {}
    for s, pts in slots.items():
        r = raw.get(s) or {}
        cnt = r.get("full_contour") if r.get("full_contour") is not None else r.get("contour")
        if cnt is None:
            out[s] = None
            continue
        sc = np.mean(np.array(pts, np.float32), axis=0)
        toward = min(evs, key=lambda e: float(np.hypot(*(e - sc))))
        out[s] = ppl.locate_slot(img, np.asarray(cnt).reshape(-1, 2), tuple(toward), hsv, slot_pts=pts)
    return out


def _run_ai(img_name):
    """22/12/2026 (quy tac moi): khung xe = khung AI (YOLO11s-seg) da tinh san -> Port / EVGun theo khoi den.
    Anh camera that hom nay (phan cung hien tai: than sung den cam lien vao duoi xe, tu BEN TRAI)."""
    img = cv2.imread(os.path.join(DATA, img_name))
    with open(os.path.join(DATA, "car_contours_ai_20261222.json"), encoding="utf-8") as f:
        fx = json.load(f)
    evs = [np.mean(np.asarray(v, np.float32), axis=0) for v in fx["ev_chargers"].values()]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    out = {}
    for s, cnt in fx["contours"][img_name].items():
        pts = fx["slots"][s]
        sc = np.mean(np.asarray(pts, np.float32), axis=0)
        toward = min(evs, key=lambda e: float(np.hypot(*(e - sc))))
        out[s] = ppl.locate_slot(img, np.asarray(cnt, np.float32), (float(toward[0]), float(toward[1])), hsv, slot_pts=pts)
    return out


def _plugged(loc):
    """Quy tac nguoi dung chot 22/12: CAM <=> ti le khoi den / be ngang xe >= RUN_PLUG_CAR_FRAC VA co khoi den tho ra
    ben trai khung xe (EVGun)."""
    r = loc.get("run_car_ratio")
    return bool(r is not None and r >= ppl.RUN_PLUG_CAR_FRAC and loc.get("gun_from_run"))


class TestPlugPortLocator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cam = _run("plug_port_dang_cam_20261218.jpg")
        cls.rut = _run("plug_port_da_rut_20261218.jpg")
        cls.bt2 = _run("plug_port_vung_mo_bt2_20261218.jpg")   # A01 xam (sung gan), A02 bac vach DO, A03 vang (MO), A04 xanh (MO)
        cls.bt3 = _run("plug_port_vung_mo_bt3_20261218.jpg")
        cls.cam22 = _run_ai("plug_left_dang_cam_a01_20261222.jpg")
        cls.rut22 = _run_ai("plug_left_da_rut_a01_20261222.jpg")
        cls.cam4 = _run_ai("plug_left_4xe_dang_cam_20261222.jpg")
        cls.chua4 = _run_ai("plug_left_4xe_chua_cam_20261222.jpg")
        cls.bong = _run("plug_port_bong_do_20261219.jpg")      # vien xe vang bao ca bong do sau duoi   # A01 bac vach DO (sung gan), A02 vang, A03 xam dam (MO), A04 xanh (MO)

    def test_01_a01_dang_cam_khoi_den_tho_ra_ben_trai(self):
        # 22/12 (quy tac moi; thay test "kim cham cong" cua phan cung cu 18/12 - sung chot kim manh)
        a01 = self.cam22["Slot 1"]
        self.assertIsNotNone(a01["port_poly"], "A01 phai thay cong sac (khung tim) o duoi xe")
        self.assertIsNotNone(a01["gun_poly"], "A01 phai thay EVGun = khoi den tho ra ngoai khung xe")
        self.assertGreaterEqual(a01["gun_out_ratio"], ppl.GUN_OUT_MIN_FRAC)
        self.assertGreaterEqual(a01["run_car_ratio"], ppl.RUN_PLUG_CAR_FRAC)
        self.assertTrue(_plugged(a01))
        gun_cx = float(np.mean(np.asarray(a01["gun_poly"])[:, 0]))
        port_cx = float(np.mean(np.asarray(a01["port_poly"])[:, 0]))
        self.assertLess(gun_cx, port_cx, "EVGun luon o BEN TRAI xe")

    def test_02_a01_da_rut_khong_tho_ra(self):
        a01 = self.rut22["Slot 1"]
        self.assertIsNotNone(a01["port_poly"], "Da rut van thay cong sac")
        self.assertIsNone(a01["gun_poly"], "Khong co khoi den tho ra khung xe -> khong co EVGun")
        self.assertLessEqual(a01["run_car_ratio"], ppl.RUN_UNPLUG_CAR_FRAC)
        self.assertFalse(_plugged(a01))

    def test_03_xe_vang_co_cong_chua_co_sung(self):
        for res in (self.cam, self.rut):
            a02 = res["Slot 2"]
            self.assertIsNotNone(a02["port_poly"], "Xe vang A02 co cong sac")
            self.assertIsNone(a02["gun_poly"])

    def test_04_xe_chua_co_sung_khong_bao_nham_sung(self):
        for res in (self.cam, self.rut):
            for sl in ("Slot 3", "Slot 4"):
                self.assertIsNone(res[sl]["gun_poly"], f"{sl} khong co sung")
    def test_06_cong_vach_do_va_cong_vung_mo(self):
        self.assertIsNotNone(self.bt2["Slot 2"]["port_poly"], "Cong vach DO tren xe bac phai nhan ra")
        self.assertIsNotNone(self.bt2["Slot 3"]["port_poly"], "Cong xe vang o vung camera MO phai nhan ra")
        self.assertIsNotNone(self.bt3["Slot 1"]["port_poly"], "Cong vach DO tren xe bac (A01) phai nhan ra")

    def test_07_cong_vung_mo_khong_thay_vach_van_nhan(self):
        # Moi xe tren sa ban deu gan cong: khoi toi cham mep duoi o vung mo duoc nhan la cong (port_tentative)
        for res, sl in ((self.bt2, "Slot 4"), (self.bt3, "Slot 3"), (self.bt3, "Slot 4")):
            self.assertIsNotNone(res[sl]["port_poly"], f"{sl}: cong vung mo phai duoc nhan")
            self.assertTrue(res[sl].get("port_tentative"), f"{sl}: danh dau cong khong thay vach")
    def test_08_sung_treo_o_tru_chua_cam_4_xe_va_4_xe_dang_cam(self):
        # 4 xe (vang, bac, xanh, xam) chua cam - sung treo o tru gan duoi xe -> khong o nao CAM
        for s, loc in self.chua4.items():
            self.assertFalse(_plugged(loc), f"{s}: sung treo o tru, chua cam")
            self.assertIsNone(loc.get("gun_poly"), f"{s}: khong co khoi den tho ra ben trai")
        # 4 xe dang cam (co xe xam / bac do nghieng) -> ca 4 o CAM
        self.assertEqual(len(self.cam4), 4)
        for s, loc in self.cam4.items():
            self.assertTrue(_plugged(loc), f"{s}: dang cam, ti_le={loc.get('run_car_ratio')} tho={loc.get('gun_out_ratio')}")

    def test_09_cong_ro_khi_vien_xe_bao_ca_bong_do(self):
        self.assertIsNotNone(self.bong["Slot 1"]["port_poly"], "A01 bac vach do")
        self.assertIsNotNone(self.bong["Slot 2"]["port_poly"], "A02 vang: vien xe bao ca bong do, cong van phai nhan ra")

    def test_10_sung_bi_che_suy_ra_da_cam_tu_do_dai_khoi_den_port(self):
        t = ppl.PlugPortTracker()
        port = np.array([[0, 0], [100, 0], [100, 20], [0, 20]], np.float32)
        run = {"pc": np.array([50, 10], np.float32), "pa": np.array([1, 0], np.float32), "s_lo": -55.0, "s_hi": 55.0, "w": 20.0, "out_sign": 1.0}
        free = {"port_poly": port, "gun_poly": None, "touching": False, "gap_px": None, "port_run_len": 111.0, "port_run": run}
        for _ in range(4):
            r = t.stabilize("A01", free)
        self.assertFalse(r["touching"], "Khoi den 111px (moc chua cam) -> chua cam")
        run2 = dict(run, s_hi=110.0)
        hid = dict(free, port_run_len=165.0, port_run=run2, port_run_ext=60.0, run_cable_conf=0.8)   # sung bi che: khong thay EVGun, khoi den dai 1.49x
        r = t.stabilize("A01", hid)
        self.assertTrue(r["touching"] and r.get("plug_inferred"), "Khoi den dai ~1.5x -> suy ra da cam")
        self.assertIsNotNone(r["gun_poly"], "Phan dai them = dau EVGun")
        near = dict(free, port_run_len=120.0)                 # dao dong nho 1.08x -> van chua cam
        self.assertFalse(t.stabilize("A01", near)["touching"])

    def test_11_da_cam_giu_on_dinh_chi_nha_khi_thay_ro_da_rut(self):
        t = ppl.PlugPortTracker()
        for k in range(8):   # cham 2s, co 1 khung mat cham giua chung (khong reset bo dem)
            t.update("A01", k != 3, k * 0.25, unplug_evidence=False)
        self.assertTrue(t.update("A01", True, 2.0, unplug_evidence=False)["connected"])
        for k in range(40):  # 10s mat cham nhung KHONG co bang chung rut (sung bi che / mat khung) -> van da cam
            self.assertTrue(t.update("A01", False, 2.25 + k * 0.25, unplug_evidence=False)["connected"])
        self.assertTrue(t.update("A01", False, 12.5, unplug_evidence=True)["connected"])     # bang chung rut < 3s
        self.assertTrue(t.update("A01", False, 14.0, unplug_evidence=True)["connected"])
        self.assertFalse(t.update("A01", False, 15.6, unplug_evidence=True)["connected"])   # >= 3s -> nha

    def test_12_khoi_den_ngan_lai_mot_nua_la_bang_chung_da_rut(self):
        t = ppl.PlugPortTracker()
        port = np.array([[0, 0], [100, 0], [100, 20], [0, 20]], np.float32)
        run = {"pc": np.array([50, 10], np.float32), "pa": np.array([1, 0], np.float32), "s_lo": -55.0, "s_hi": 55.0, "w": 20.0, "out_sign": 1.0}
        free = {"port_poly": port, "gun_poly": None, "touching": False, "gap_px": None, "port_run_len": 111.0, "port_run": run}
        for _ in range(4):
            t.stabilize("A01", free)                                    # moc chua cam 111
        t.stabilize("A01", dict(free, port_run_len=165.0, port_run=dict(run, s_hi=110.0), port_run_ext=60.0, run_cable_conf=0.8))   # da cam 165
        self.assertFalse(t.run_unplug_evidence("A01", dict(free, port_run_len=150.0)), "Giam it (150) -> chua rut")
        self.assertTrue(t.run_unplug_evidence("A01", dict(free, port_run_len=130.0)), "Giam qua nua phan dai them (<=138) -> da rut")

    def test_13_khoi_den_dai_ra_nhung_khong_co_day_thi_chua_xac_dinh(self):
        t = ppl.PlugPortTracker()
        port = np.array([[0, 0], [100, 0], [100, 20], [0, 20]], np.float32)
        run = {"pc": np.array([50, 10], np.float32), "pa": np.array([1, 0], np.float32), "s_lo": -55.0, "s_hi": 55.0, "w": 20.0, "out_sign": 1.0}
        free = {"port_poly": port, "gun_poly": None, "touching": False, "gap_px": None, "port_run_len": 111.0, "port_run": run}
        for _ in range(4):
            t.stabilize("A04", free)
        r = t.stabilize("A04", dict(free, port_run_len=165.0, port_run=dict(run, s_hi=110.0), port_run_ext=60.0, run_cable_conf=0.0))
        self.assertFalse(r["touching"], "Khong co day sac -> khong xac nhan da cam")
        self.assertTrue(r.get("uncertain"))
        self.assertLess(r["plug_conf"], ppl.CONFIRM_CONF)
        # Khung Port phinh to (bao them bong / kinh): khoi den dai ra nhung nam trong khung Port -> khong suy ra da cam
        r = t.stabilize("A04", dict(free, port_run_len=165.0, port_run=dict(run, s_hi=110.0), port_run_ext=2.0, run_cable_conf=0.9))
        self.assertFalse(r["touching"])

    def test_14_cable_evidence_day_2_mau_va_than_xe_xanh(self):
        img = np.full((400, 600, 3), 200, np.uint8)
        cv2.line(img, (100, 100), (100, 330), (200, 60, 0), 4)    # day xanh duong (BGR)
        cv2.line(img, (106, 100), (106, 330), (40, 170, 40), 4)   # day xanh la
        ev = ppl.cable_evidence(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), (103, 95), None, 60.0, (103, 380))
        self.assertGreaterEqual(ev["score"], 0.9, ev)
        self.assertGreater(ev["blue_px"], 0)
        self.assertGreater(ev["green_px"], 0)
        self.assertEqual(ppl.cable_evidence(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), (400, 95), None, 60.0)["score"], 0.0)
        car = np.full((400, 600, 3), 200, np.uint8)
        cv2.rectangle(car, (300, 100), (360, 230), (200, 120, 40), -1)   # than xe xanh dac -> khong phai day
        self.assertEqual(ppl.cable_evidence(cv2.cvtColor(car, cv2.COLOR_BGR2HSV), (330, 240), None, 60.0)["score"], 0.0)
        cnt = np.array([[290, 90], [370, 90], [370, 240], [290, 240]], np.int32)
        self.assertEqual(ppl.cable_evidence(cv2.cvtColor(car, cv2.COLOR_BGR2HSV), (330, 245), cnt, 60.0)["score"], 0.0)
        one = np.full((400, 600, 3), 200, np.uint8)
        cv2.line(one, (100, 100), (100, 330), (200, 60, 0), 4)
        e1 = ppl.cable_evidence(cv2.cvtColor(one, cv2.COLOR_BGR2HSV), (100, 95), None, 60.0)
        self.assertAlmostEqual(e1["score"], 0.55 + 0.15 * 0.5 + 0.30 * 0.6, places=2)
        self.assertEqual(ppl.cable_evidence(np.zeros((5, 5, 3), np.uint8), (2, 2), None, 1.0)["score"], 0.0)
        self.assertEqual(ppl.plug_confidence(False, 0.0, 1.0), 0.0)
        self.assertAlmostEqual(ppl.plug_confidence(True, 0.0, 1.0), 1.0)
        self.assertLess(ppl.plug_confidence(True, 45.0, 0.25), ppl.CONFIRM_CONF)

    def test_05_tracker_chot_da_cam_sau_1_5s_va_nha_sau_1s(self):
        t = ppl.PlugPortTracker()
        self.assertFalse(t.update("A01", True, 0.0)["connected"])
        self.assertFalse(t.update("A01", True, 1.4)["connected"])
        self.assertTrue(t.update("A01", True, 1.6)["connected"])
        self.assertTrue(t.update("A01", False, 2.0)["connected"], "Mat cham < 1s van giu da cam")
        self.assertTrue(t.update("A01", False, 2.9)["connected"])
        self.assertFalse(t.update("A01", False, 3.1)["connected"], "Mat cham >= 1s -> bo da cam")
        self.assertFalse(t.update("A01", True, 3.2)["connected"], "Cham lai phai dem lai tu dau")


if __name__ == "__main__":
    unittest.main(verbosity=2)
