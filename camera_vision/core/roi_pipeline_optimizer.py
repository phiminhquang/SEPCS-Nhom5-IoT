"""Bộ tối ưu xử lý AI chỉ giữ vùng quan tâm (Master ROI + Reducto Diff Gate)."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np


class ROILatencyPipeline:
    """Pipeline lọc khung hình & vùng quan tâm kiểu Reducto/VaBUS cho Camera_Vision."""

    def __init__(
        self,
        car_detector: Any,
        cable_detector: Any = None,
        *,
        periodic_refresh_sec: float = 1.0,
        slot_diff_pixel_thresh: int = 18,
        slot_diff_ratio_thresh: float = 0.015,
        slot_diff_mean_thresh: float = 4.5,
        corridor_diff_ratio_thresh: float = 0.012,
        corridor_diff_mean_thresh: float = 4.0,
        motion_pixel_thresh: int = 20,
    ) -> None:
        self.car_detector = car_detector
        self.cable_detector = cable_detector

        self.periodic_refresh_sec = float(periodic_refresh_sec)
        self.slot_diff_pixel_thresh = int(slot_diff_pixel_thresh)
        self.slot_diff_ratio_thresh = float(slot_diff_ratio_thresh)
        self.slot_diff_mean_thresh = float(slot_diff_mean_thresh)
        self.corridor_diff_ratio_thresh = float(corridor_diff_ratio_thresh)
        self.corridor_diff_mean_thresh = float(corridor_diff_mean_thresh)
        self.motion_pixel_thresh = int(motion_pixel_thresh)

        self._geom_cache_key: Optional[Tuple[Any, ...]] = None
        self._geom_cache: Optional[Dict[str, Any]] = None

        self._prev_ds_gray: Optional[np.ndarray] = None
        self._ref_slot_gray: Dict[str, np.ndarray] = {}
        self._ref_corridor_gray: Optional[np.ndarray] = None

        self._last_raw_res: Dict[str, Dict[str, Any]] = {}
        self._last_dedup_res: Dict[str, Dict[str, Any]] = {}
        self._last_cable_res: Optional[Dict[str, Any]] = None
        self._last_cable_excl_mask: Optional[np.ndarray] = None
        self._prev_has_aligned: bool = True
        self._last_slot_eval_ts: Dict[str, float] = {}
        self._last_cable_eval_ts: float = 0.0
        self._post_motion_dirty: Set[str] = set()

    def reset(self) -> None:
        """Xóa toàn bộ bộ nhớ đệm khi mất cảnh / mở khóa ô / đổi camera."""
        self._prev_ds_gray = None
        self._ref_slot_gray.clear()
        self._ref_corridor_gray = None
        self._last_raw_res.clear()
        self._last_dedup_res.clear()
        self._last_cable_res = None
        self._last_cable_excl_mask = None
        self._prev_has_aligned = True
        self._last_slot_eval_ts.clear()
        self._last_cable_eval_ts = 0.0
        self._post_motion_dirty.clear()

    def _get_or_build_master_roi(
        self,
        w_orig: int,
        h_orig: int,
        slot_pts_dict: Dict[str, List[List[int]]],
        ev_pts_dict: Optional[Dict[str, List[List[int]]]] = None,
    ) -> Dict[str, Any]:
        ev_dict = ev_pts_dict or {}
        key = (
            w_orig,
            h_orig,
            tuple((k, tuple(tuple(int(c) for c in p) for p in v)) for k, v in sorted(slot_pts_dict.items())),
            tuple((k, tuple(tuple(int(c) for c in p) for p in v)) for k, v in sorted(ev_dict.items())),
        )
        if self._geom_cache is not None and self._geom_cache_key == key:
            return self._geom_cache

        all_pts: List[List[float]] = []
        for pts in slot_pts_dict.values():
            if len(pts) >= 4:
                all_pts.extend(pts)
        for pts in ev_dict.values():
            if len(pts) >= 4:
                all_pts.extend(pts)

        if not all_pts:
            mx1, my1, mx2, my2 = 0, 0, w_orig, h_orig
        else:
            xs = [float(p[0]) for p in all_pts]
            ys = [float(p[1]) for p in all_pts]
            pad_x = max(60, int(round(w_orig * 0.06)))
            pad_top = max(64, int(round(h_orig * 0.07)))
            pad_bot = max(64, int(round(h_orig * 0.06)))
            mx1 = max(0, int(round(min(xs))) - pad_x)
            my1 = max(0, int(round(min(ys))) - pad_top)
            mx2 = min(w_orig, int(round(max(xs))) + pad_x)
            my2 = min(h_orig, int(round(max(ys))) + pad_bot)

        mw = max(32, mx2 - mx1)
        mh = max(32, my2 - my1)
        ds_w = max(32, mw // 4)
        ds_h = max(32, mh // 4)
        sx = ds_w / float(mw)
        sy = ds_h / float(mh)

        slot_boxes_ds: Dict[str, Tuple[int, int, int, int]] = {}
        slot_masks_ds: Dict[str, np.ndarray] = {}
        all_slots_mask_u8 = np.zeros((ds_h, ds_w), dtype=np.uint8)
        all_borders_mask_u8 = np.zeros((ds_h, ds_w), dtype=np.uint8)
        corridor_u8 = np.zeros((ds_h, ds_w), dtype=np.uint8)
        k_slot_pad = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        k_corridor = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))

        for s_name, pts in slot_pts_dict.items():
            if len(pts) != 4:
                continue
            p_ds = np.array(
                [[int(round((p[0] - mx1) * sx)), int(round((p[1] - my1) * sy))] for p in pts],
                dtype=np.int32,
            )
            p_ds[:, 0] = np.clip(p_ds[:, 0], 0, ds_w - 1)
            p_ds[:, 1] = np.clip(p_ds[:, 1], 0, ds_h - 1)

            cv2.fillPoly(all_slots_mask_u8, [p_ds], 255)
            cv2.polylines(all_borders_mask_u8, [p_ds], True, 255, 5)
            cv2.fillPoly(corridor_u8, [p_ds], 255)

            m_s = np.zeros((ds_h, ds_w), dtype=np.uint8)
            cv2.fillPoly(m_s, [p_ds], 255)
            m_s_pad = cv2.dilate(m_s, k_slot_pad)
            bx, by, bw, bh = cv2.boundingRect(m_s_pad)
            x1, y1 = max(0, bx), max(0, by)
            x2, y2 = min(ds_w, bx + bw), min(ds_h, by + bh)
            slot_boxes_ds[s_name] = (x1, y1, x2, y2)
            slot_masks_ds[s_name] = (m_s_pad[y1:y2, x1:x2] > 0)

        for pts in ev_dict.values():
            if len(pts) >= 4:
                p_ds = np.array(
                    [[int(round((p[0] - mx1) * sx)), int(round((p[1] - my1) * sy))] for p in pts],
                    dtype=np.int32,
                )
                p_ds[:, 0] = np.clip(p_ds[:, 0], 0, ds_w - 1)
                p_ds[:, 1] = np.clip(p_ds[:, 1], 0, ds_h - 1)
                cv2.fillPoly(corridor_u8, [p_ds], 255)

        corridor_u8 = cv2.dilate(corridor_u8, k_corridor)
        corridor_bool = (corridor_u8 > 0)
        pixel_reduction_pct = (1.0 - (float(mw * mh) / float(max(1, w_orig * h_orig)))) * 100.0

        self.reset()

        self._geom_cache_key = key
        self._geom_cache = {
            "master_box": (mx1, my1, mx2, my2),
            "ds_size": (ds_w, ds_h),
            "sx": sx,
            "sy": sy,
            "slot_boxes_ds": slot_boxes_ds,
            "slot_masks_ds": slot_masks_ds,
            "all_slots_bool": (all_slots_mask_u8 > 0),
            "all_borders_bool": (all_borders_mask_u8 > 0),
            "corridor_bool": corridor_bool,
            "pixel_reduction_pct": pixel_reduction_pct,
        }
        return self._geom_cache

    @staticmethod
    def _check_scene_visible_from_master(
        ds_bgr: np.ndarray,
        ds_gray: np.ndarray,
        gcache: Dict[str, Any],
    ) -> Tuple[bool, str]:
        """Kiểm tra che khuất sa bàn siêu tốc (< 0.5ms) CHỈ trong Master ROI đã cache mặt nạ."""
        slots_bool = gcache["all_slots_bool"]
        borders_bool = gcache["all_borders_bool"]
        if not np.any(slots_bool) or not np.any(borders_bool):
            return True, "ok"

        slot_g = ds_gray[slots_bool]
        roi_std = float(np.std(slot_g))
        if roi_std < 8.5:
            return False, f"blank_roi(std={roi_std:.1f})"

        gx = cv2.Sobel(ds_gray, cv2.CV_16S, 1, 0, ksize=3)
        gy = cv2.Sobel(ds_gray, cv2.CV_16S, 0, 1, ksize=3)
        gmag_approx = np.abs(gx) + np.abs(gy)
        b_grad = float(np.mean(gmag_approx[borders_bool]))
        if b_grad < 12.0:
            return False, f"no_structure(b_grad={b_grad:.1f})"

        slot_bgr_1d = ds_bgr[slots_bool].reshape(-1, 1, 3)
        slot_hsv_1d = cv2.cvtColor(slot_bgr_1d, cv2.COLOR_BGR2HSV).reshape(-1, 3)
        paper_roi = float(np.mean((slot_hsv_1d[:, 1] < 105) & (slot_hsv_1d[:, 2] > 50)))
        if paper_roi < 0.12:
            return False, f"no_parking_surface(paper={paper_roi:.3f})"

        return True, "ok"

    @staticmethod
    def _is_slot_settled(stabilizer: Any, slot_name: str, now: float) -> bool:
        """Kiểm tra ô đỗ đã chốt ổn định (không đang di chuyển, không chờ cooldown, không có ứng viên chờ)."""
        if stabilizer is None:
            return False
        if hasattr(stabilizer, "is_slot_settled"):
            return bool(stabilizer.is_slot_settled(slot_name, now))
        slots_map = getattr(stabilizer, "_slots", None)
        if not isinstance(slots_map, dict):
            return False
        mem = slots_map.get(slot_name)
        if mem is None or not getattr(mem, "initialized", False):
            return False
        if getattr(mem, "in_motion", False) or now < getattr(mem, "settle_until", 0.0):
            return False
        if getattr(mem, "occ_pending_streak", 0) > 0:
            return False
        if getattr(mem, "align_pending_streak", 0) > 0:
            return False
        if getattr(mem, "cable_pending_streak", 0) > 0:
            return False
        return True

    def compute_gate_motion(
        self,
        ds_gray: np.ndarray,
        gate_pts: Optional[List[List[int]]],
        gcache: Dict[str, Any],
    ) -> float:
        """Tính tỷ lệ chuyển động vùng Cổng từ chính ảnh thu nhỏ Master ROI (0 resize thêm)."""
        if self._prev_ds_gray is None or not gate_pts or len(gate_pts) != 4:
            return 0.0
        mx1, my1, _, _ = gcache["master_box"]
        ds_w, ds_h = gcache["ds_size"]
        sx, sy = gcache["sx"], gcache["sy"]
        gxs = [int(round((p[0] - mx1) * sx)) for p in gate_pts]
        gys = [int(round((p[1] - my1) * sy)) for p in gate_pts]
        gx1, gy1 = max(0, min(gxs)), max(0, min(gys))
        gx2, gy2 = min(ds_w, max(gxs)), min(ds_h, max(gys))
        if gx2 <= gx1 or gy2 <= gy1:
            return 0.0
        gdiff = cv2.absdiff(ds_gray[gy1:gy2, gx1:gx2], self._prev_ds_gray[gy1:gy2, gx1:gx2])
        return float(np.mean(gdiff > self.motion_pixel_thresh))

    def process_frame(
        self,
        frame: np.ndarray,
        slot_pts_dict: Dict[str, List[List[int]]],
        ev_pts_dict: Optional[Dict[str, List[List[int]]]],
        stabilizer: Any,
        *,
        now: Optional[float] = None,
        force_full: bool = False,
        gate_pts: Optional[List[List[int]]] = None,
    ) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any], bool, Dict[str, Any]]:
        """Xử lý 1 khung hình 1080p với Master ROI + Reducto Diff Gate."""
        t0 = time.perf_counter()
        ts = time.monotonic() if now is None else float(now)
        h_f, w_f = frame.shape[:2]
        ev_dict = ev_pts_dict or {}

        gcache = self._get_or_build_master_roi(w_f, h_f, slot_pts_dict, ev_dict)
        mx1, my1, mx2, my2 = gcache["master_box"]
        ds_w, ds_h = gcache["ds_size"]

        master_bgr = frame[my1:my2, mx1:mx2]
        ds_bgr = cv2.resize(master_bgr, (ds_w, ds_h), interpolation=cv2.INTER_LINEAR)
        ds_gray = cv2.cvtColor(ds_bgr, cv2.COLOR_BGR2GRAY)

        scene_ok, scene_reason = self._check_scene_visible_from_master(ds_bgr, ds_gray, gcache)
        t_scene = (time.perf_counter() - t0) * 1000.0
        if not scene_ok:
            self.reset()
            return {}, {
                "connected": [], "in_slot_unplugged": [], "outside_unplugged": [],
                "plug_markers": [], "port_markers": [], "plug_labels": [],
            }, False, {
                "scene_ms": t_scene, "diff_ms": 0.0, "car_ms": 0.0, "cable_ms": 0.0, "stab_ms": 0.0,
                "total_ms": t_scene, "scene_reason": scene_reason,
                "skipped_car_slots": 0, "cable_skipped": True,
                "pixel_reduction_pct": gcache["pixel_reduction_pct"],
            }

        t1 = time.perf_counter()
        motion_ratios: Dict[str, float] = {}
        dirty_slots: Set[str] = set()
        slot_boxes_ds = gcache["slot_boxes_ds"]
        slot_masks_ds = gcache["slot_masks_ds"]

        for s_name in slot_pts_dict:
            box = slot_boxes_ds.get(s_name)
            if box is None:
                motion_ratios[s_name] = 0.0
                dirty_slots.add(s_name)
                continue
            x1, y1, x2, y2 = box
            cur_patch = ds_gray[y1:y2, x1:x2]
            mask_b = slot_masks_ds[s_name]

            if self._prev_ds_gray is not None and self._prev_ds_gray.shape == ds_gray.shape:
                prev_patch = self._prev_ds_gray[y1:y2, x1:x2]
                diff_m = cv2.absdiff(cur_patch, prev_patch)
                m_ratio = float(np.mean(diff_m[mask_b] > self.motion_pixel_thresh))
            else:
                m_ratio = 0.0
            motion_ratios[s_name] = m_ratio

            if force_full or (s_name not in self._last_raw_res) or (s_name not in self._ref_slot_gray):
                dirty_slots.add(s_name)
                continue

            last_eval = self._last_slot_eval_ts.get(s_name, 0.0)
            if (ts - last_eval) >= self.periodic_refresh_sec:
                dirty_slots.add(s_name)
                continue

            if not self._is_slot_settled(stabilizer, s_name, ts):
                dirty_slots.add(s_name)
                self._post_motion_dirty.add(s_name)
                continue

            if s_name in self._post_motion_dirty:
                dirty_slots.add(s_name)
                self._post_motion_dirty.discard(s_name)
                continue

            if stabilizer is not None and hasattr(stabilizer, "_slots"):
                mem = stabilizer._slots.get(s_name)
                cached_r = self._last_dedup_res.get(s_name, self._last_raw_res.get(s_name, {}))
                if mem is not None and (
                    bool(cached_r.get("occupied", False)) != bool(mem.occupied)
                    or (bool(mem.occupied) and str(cached_r.get("alignment", "NONE")) != str(mem.alignment))
                ):
                    dirty_slots.add(s_name)
                    continue

            if m_ratio >= 0.012:
                dirty_slots.add(s_name)
                self._post_motion_dirty.add(s_name)
                continue

            ref_patch = self._ref_slot_gray[s_name]
            if ref_patch.shape != cur_patch.shape:
                dirty_slots.add(s_name)
                continue
            diff_ref = cv2.absdiff(cur_patch, ref_patch)
            diff_vals = diff_ref[mask_b]
            changed_ratio = float(np.mean(diff_vals > self.slot_diff_pixel_thresh))
            mean_diff = float(np.mean(diff_vals))
            if changed_ratio >= self.slot_diff_ratio_thresh or mean_diff >= self.slot_diff_mean_thresh:
                dirty_slots.add(s_name)

        corridor_bool = gcache["corridor_bool"]
        corridor_cur = ds_gray[corridor_bool]
        corridor_dirty = force_full or (self._ref_corridor_gray is None) or ((ts - self._last_cable_eval_ts) >= self.periodic_refresh_sec)
        if not corridor_dirty and self._ref_corridor_gray is not None and self._ref_corridor_gray.shape == corridor_cur.shape:
            c_diff = np.abs(corridor_cur.astype(np.int16) - self._ref_corridor_gray.astype(np.int16))
            c_ratio = float(np.mean(c_diff > self.slot_diff_pixel_thresh))
            c_mean = float(np.mean(c_diff))
            if c_ratio >= self.corridor_diff_ratio_thresh or c_mean >= self.corridor_diff_mean_thresh:
                corridor_dirty = True

        gate_motion = self.compute_gate_motion(ds_gray, gate_pts, gcache) if gate_pts is not None else 0.0
        self._prev_ds_gray = ds_gray
        t_diff = (time.perf_counter() - t1) * 1000.0

        can_run_cable = (self.cable_detector is not None and bool(ev_dict))
        t_cable = 0.0
        t_car = 0.0
        cable_skipped = False
        cable_res = self._last_cable_res
        raw_cable_step3a: Optional[Dict[str, Any]] = None
        cable_excl_mask = cable_res.get("exclusion_mask") if isinstance(cable_res, dict) else self._last_cable_excl_mask

        ran_cable_this_frame = False
        if self._prev_has_aligned and can_run_cable and (corridor_dirty or bool(dirty_slots) or cable_excl_mask is None):
            tc0 = time.perf_counter()
            raw_cable_step3a = self.cable_detector.detect_cables(frame, slot_pts_dict, ev_dict)
            cable_excl_mask = raw_cable_step3a.get("exclusion_mask")
            self._last_cable_excl_mask = cable_excl_mask
            ran_cable_this_frame = True
            t_cable += (time.perf_counter() - tc0) * 1000.0

        raw_res: Dict[str, Dict[str, Any]] = {}
        if dirty_slots:
            tcar0 = time.perf_counter()
            fresh_car_res = self.car_detector.detect_slots_occupancy(
                frame, slot_pts_dict, cable_mask=cable_excl_mask, active_slots=dirty_slots, deduplicate=False
            )
            # If a dirty slot looks misaligned/tilted while no cable mask was applied yet
            # run cable detection once and re-evaluate those slots with the exclusion mask to avoid a MISALIGNED lock-in.
            if can_run_cable and not ran_cable_this_frame and cable_excl_mask is None:
                bad_dirty = {
                    s for s, r in fresh_car_res.items()
                    if r.get("occupied", False) and r.get("alignment", "NONE") in ("MISALIGNED", "TILTED")
                }
                if bad_dirty:
                    tc_retry = time.perf_counter()
                    raw_cable_step3a = self.cable_detector.detect_cables(frame, slot_pts_dict, ev_dict)
                    cable_excl_mask = raw_cable_step3a.get("exclusion_mask")
                    self._last_cable_excl_mask = cable_excl_mask
                    ran_cable_this_frame = True
                    t_cable += (time.perf_counter() - tc_retry) * 1000.0
                    if cable_excl_mask is not None:
                        re_res = self.car_detector.detect_slots_occupancy(
                            frame, slot_pts_dict, cable_mask=cable_excl_mask, active_slots=bad_dirty, deduplicate=False
                        )
                        fresh_car_res.update(re_res)
            t_car = (time.perf_counter() - tcar0) * 1000.0
            for s_name in slot_pts_dict:
                if s_name in dirty_slots and s_name in fresh_car_res:
                    raw_res[s_name] = dict(fresh_car_res[s_name])
                    self._last_raw_res[s_name] = dict(fresh_car_res[s_name])
                    self._last_slot_eval_ts[s_name] = ts
                    box = slot_boxes_ds.get(s_name)
                    if box is not None:
                        x1, y1, x2, y2 = box
                        self._ref_slot_gray[s_name] = ds_gray[y1:y2, x1:x2].copy()
                elif s_name in self._last_raw_res:
                    raw_res[s_name] = dict(self._last_raw_res[s_name])
            if hasattr(self.car_detector, "resolve_cross_slot_duplicates") and len(raw_res) >= 2:
                self.car_detector.resolve_cross_slot_duplicates(frame, slot_pts_dict, raw_res)
            self._last_dedup_res = {k: dict(v) for k, v in raw_res.items()}
        else:
            src_cache = self._last_dedup_res if self._last_dedup_res else self._last_raw_res
            for s_name in slot_pts_dict:
                if s_name in src_cache:
                    raw_res[s_name] = dict(src_cache[s_name])

        aligned_slots_now = [
            s for s, r in raw_res.items()
            if r.get("occupied", False) and r.get("alignment", "NONE") == "ALIGNED"
        ]

        raw_cable_slots_hint = (raw_cable_step3a.get("slot_cables", {}) if isinstance(raw_cable_step3a, dict) else {})
        if aligned_slots_now and can_run_cable:
            need_verify_cable = (
                force_full
                or corridor_dirty
                or any(s in dirty_slots for s in aligned_slots_now)
                or (cable_res is None)
                or any(not self._is_slot_settled(stabilizer, s, ts) for s in aligned_slots_now)
            )
            if need_verify_cable:
                tc1 = time.perf_counter()
                cable_input = raw_cable_step3a if (ran_cable_this_frame and raw_cable_step3a is not None) else self.cable_detector.detect_cables(frame, slot_pts_dict, ev_dict)
                cable_res = self.cable_detector.verify_car_connections(cable_input, raw_res, frame=frame)
                self._last_cable_res = cable_res
                self._last_cable_excl_mask = cable_res.get("exclusion_mask") if isinstance(cable_res, dict) else None
                self._last_cable_eval_ts = ts
                self._ref_corridor_gray = corridor_cur.copy()
                t_cable += (time.perf_counter() - tc1) * 1000.0
            else:
                cable_skipped = True
        else:
            cable_res = None
            self._last_cable_res = None
            if not any(r.get("occupied", False) for r in raw_res.values()):
                self._last_cable_excl_mask = None
            cable_skipped = True
            if self.cable_detector is not None and hasattr(self.cable_detector, "_port_anchors"):
                for s_old in list(self.cable_detector._port_anchors.keys()):
                    if not raw_res.get(s_old, {}).get("occupied", False):
                        self.cable_detector._port_anchors.pop(s_old, None)

        slot_cables_map = cable_res.get("slot_cables", {}) if cable_res else {}
        for s_name, r in raw_res.items():
            cb_hint = slot_cables_map.get(s_name) or raw_cable_slots_hint.get(s_name) or {}
            r["cable_near_slot"] = bool(cb_hint.get("in_slot", False) or cb_hint.get("has_wire_near", False))
            is_aligned_now = bool(r.get("occupied", False)) and (r.get("alignment", "NONE") == "ALIGNED")
            if not is_aligned_now:
                r["cable_state"] = "NONE"
                r["cable_connected"] = False
                r["cable_charger"] = None
                r["cable_confidence"] = 0.0
                r["cable_ai_prob"] = 0.0
                r["cable_in_slot"] = False
                r["cable_touches_car"] = False
                r["cable_plug_point"] = None
                r["cable_pin_visible"] = False
                r["cable_pin_disappeared"] = False
                continue
            cb = slot_cables_map.get(s_name, {})
            c_state = cb.get("state", "NONE")
            is_conn = (c_state == "CONNECTED")
            r["cable_state"] = c_state
            r["cable_connected"] = is_conn
            r["cable_charger"] = cb.get("charger") if is_conn else None
            r["cable_confidence"] = float(cb.get("confidence", 0.0)) if is_conn else 0.0
            r["cable_ai_prob"] = float(cb.get("ai_prob", 0.0))
            r["cable_in_slot"] = bool(cb.get("in_slot", c_state != "NONE"))
            r["cable_touches_car"] = bool(cb.get("plug_touches_car", is_conn))
            r["cable_plug_point"] = cb.get("plug_point")
            r["cable_pin_visible"] = bool(cb.get("pin_visible", False))
            r["cable_pin_disappeared"] = bool(cb.get("pin_disappeared", is_conn))

        ts0 = time.perf_counter()
        if stabilizer is not None:
            committed_res = stabilizer.update(raw_res, motion_ratios=motion_ratios, now=ts)
            osd_payload = stabilizer.stabilize_cable_osd(cable_res, committed_res, now=ts)
        else:
            committed_res = raw_res
            osd_payload = {
                "connected": cable_res.get("connected_polylines", []) if cable_res else [],
                "in_slot_unplugged": cable_res.get("in_slot_unplugged_polylines", []) if cable_res else [],
                "outside_unplugged": cable_res.get("outside_unplugged_polylines", []) if cable_res else [],
                "plug_markers": cable_res.get("plug_markers", []) if cable_res else [],
                "port_markers": cable_res.get("port_markers", []) if cable_res else [],
                "plug_labels": [],
            }
        t_stab = (time.perf_counter() - ts0) * 1000.0

        self._prev_has_aligned = (
            bool(aligned_slots_now)
            or any(v.get("occupied", False) for v in committed_res.values())
            or any(v.get("occupied", False) for v in raw_res.values())
        )
        t_total = (time.perf_counter() - t0) * 1000.0
        skipped_car_slots = max(0, len(slot_pts_dict) - len(dirty_slots))

        return committed_res, osd_payload, True, {
            "scene_ms": t_scene,
            "diff_ms": t_diff,
            "car_ms": t_car,
            "cable_ms": t_cable,
            "stab_ms": t_stab,
            "total_ms": t_total,
            "skipped_car_slots": skipped_car_slots,
            "cable_skipped": cable_skipped,
            "pixel_reduction_pct": gcache["pixel_reduction_pct"],
            "gate_motion": gate_motion,
        }
