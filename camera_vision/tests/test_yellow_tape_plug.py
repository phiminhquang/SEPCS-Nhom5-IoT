#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kiem thu ho tro bo tro dau sac dan bang vang chanh (23/12/2026)."""
import os
import sys
import unittest

import cv2
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core import plug_port_locator as ppl  # noqa: E402


def _make_scene(plugged=True, with_ferrule=True, with_tape=True, shift_left_px=45, gold_car=False):
    """Tao khung hinh 1080p gia lap 1 xe do trong o + cong sac den + dau sac bang vang."""
    img = np.full((1080, 1920, 3), 175, np.uint8)
    slot_pts = [[450, 300], [450, 620], [720, 620], [720, 300]]
    car_cnt = np.array([[500, 330], [605, 330], [605, 595], [500, 595]], np.int32)
    car_color = (22, 145, 200) if gold_car else (160, 120, 90)
    cv2.rectangle(img, (500, 330), (605, 595), car_color, -1)
    # Cong sac DuPont den nam ngang sat duoi xe
    cv2.rectangle(img, (505, 565), (598, 592), (35, 35, 35), -1)

    if with_tape:
        dx = 0 if plugged else -shift_left_px
        tx0, tx1 = 456 + dx, 504 + dx
        ty0, ty1 = 564, 594
        if with_ferrule:
            cv2.rectangle(img, (tx0 - 18, ty0 + 2), (tx0 - 1, ty1 - 2), (30, 30, 30), -1)
        # Bang vang chanh: HSV ~ (34, 110, 190) -> BGR ~(108, 190, 165)
        cv2.rectangle(img, (tx0, ty0), (tx1, ty1), (108, 190, 165), -1)
    return img, car_cnt, (585.0, 880.0), slot_pts


class TestYellowTapePlug(unittest.TestCase):
    def test_01_plugged_yellow_tape_detected(self):
        img, cnt, toward, slot = _make_scene(plugged=True, gold_car=True)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        loc = ppl.locate_slot(img, cnt, toward, hsv, slot_pts=slot)
        self.assertTrue(loc.get("yellow_tape_plug"))
        self.assertTrue(loc.get("touching"))
        self.assertTrue(loc.get("gun_from_run"))
        self.assertGreaterEqual(float(loc.get("run_car_ratio") or 0.0), ppl.RUN_PLUG_CAR_FRAC)

    def test_02_unplugged_yellow_tape_rejected(self):
        img, cnt, toward, slot = _make_scene(plugged=False, shift_left_px=45, gold_car=True)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        loc = ppl.locate_slot(img, cnt, toward, hsv, slot_pts=slot)
        self.assertTrue(loc.get("yellow_tape_plug"))
        self.assertFalse(loc.get("touching"))
        self.assertFalse(loc.get("gun_from_run"))
        self.assertLessEqual(float(loc.get("run_car_ratio") or 0.0), ppl.RUN_UNPLUG_CAR_FRAC)

    def test_03_yellow_without_dark_ferrule_ignored(self):
        img, cnt, toward, slot = _make_scene(plugged=True, with_ferrule=False, gold_car=True)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        loc = ppl.locate_slot(img, cnt, toward, hsv, slot_pts=slot)
        self.assertFalse(loc.get("yellow_tape_plug"))

    def test_04_gold_car_alone_no_false_tape(self):
        img, cnt, toward, slot = _make_scene(with_tape=False, gold_car=True)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        loc = ppl.locate_slot(img, cnt, toward, hsv, slot_pts=slot)
        self.assertFalse(loc.get("yellow_tape_plug"))
        self.assertFalse(loc.get("touching"))


if __name__ == "__main__":
    unittest.main()
