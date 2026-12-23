"""Mô-đun Nhận diện Xe Tự Do (mọi vị trí trên làn đường sa bàn) & Điều khiển Barie Tự động 2 Chiều."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

STD_WIDTH: int = 1920
STD_HEIGHT: int = 1080


def get_default_barrier_config(
    slots_pts: Optional[Dict[str, List[List[int]]]] = None,
    w_frame: int = STD_WIDTH,
    h_frame: int = STD_HEIGHT,
) -> Dict[str, Any]:
    """Tạo cấu hình vạch Barie mặc định trên làn đường phía trên hàng 4 ô đỗ (tọa độ chuẩn 1080p)."""
    p1 = [420, 75]
    p2 = [420, 295]
    if slots_pts:
        valid_ys = [p[1] for pts in slots_pts.values() if len(pts) == 4 for p in pts]
        valid_xs = [p[0] for pts in slots_pts.values() if len(pts) == 4 for p in pts]
        if valid_ys and valid_xs:
            top_slots_y = int(min(valid_ys))
            left_slots_x = int(min(valid_xs))
            lane_y2 = max(140, top_slots_y - 18)
            lane_y1 = max(25, lane_y2 - 200)
            bar_x = max(180, min(w_frame - 220, left_slots_x + 40))
            p1 = [int(bar_x), int(lane_y1)]
            p2 = [int(bar_x), int(lane_y2)]
    return {
        "enabled": True,
        "locked": False,
        "locked_geometry": None,
        "custom_before_poly": None,
        "custom_after_poly": None,
        "auto_snap_zones_once": False,
        "p1": p1,
        "p2": p2,
        "flip_side": False,
        "before_depth_px": 280,
        "after_depth_px": 280,
        "under_half_width_px": 45,
        "close_delay_sec": 0.35,
        "empty_close_delay_sec": 1.50,
        "min_open_hold_sec": 0.60,
        "reopen_cooldown_sec": 0.40,
        "hand_occlusion_grace_sec": 4.5,
        "entry_observe_clear_sec": 1.0,
        "exit_observe_clear_sec": 0.9,
        "max_slots": 4,
    }


ZONE_SNAP_MAX_OFFSET_PX = 28.0   # tim net but chi trong +-28 px theo phap tuyen moi canh
ZONE_SNAP_MAX_ANGLE_DEG = 8.0    # va xoay +-8 do quanh trung diem canh
ZONE_SNAP_MAX_CORNER_PX = 30.0   # moi goc dich toi da 30 px, vuot -> giu goc cu
ZONE_SNAP_MIN_INK = 3.0          # net but chi mo: do thuc 6-7 (mep/bong tam bang 20-26)
ZONE_SNAP_MAX_OUTWARD_PX = 6.0   # chi cho dich RA NGOAI toi da 6 px: net but chi nam TRONG mep tam bang


BARRIER_PRIOR_MAX_DEV_PX = 12.0  # vung sau khi bam net khong duoc lech qua 12 px so voi vung chieu tu bo cuc da duyet


def _poly_max_dev(a, b) -> float:
    a = np.asarray(a, np.float32); b = np.asarray(b, np.float32)
    return float(max(np.min(np.hypot(b[:, 0] - p[0], b[:, 1] - p[1])) for p in a))


def refine_zone_to_pencil_lines(frame: Optional[np.ndarray], poly: Optional[List[List[int]]],
                                max_corner_px: float = None) -> Optional[List[List[int]]]:
    """22/12/2026: hut tung canh vung Truoc/Sau ve DUNG net but chi da ke (duong muc manh).
    Do thuc: goc trai tren vung Truoc thua ~23 px vi canh tren lech goc voi net ke."""
    if frame is None or poly is None or len(poly) != 4:
        return poly
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    gray = gray.astype(np.float32)
    ink = np.clip(cv2.blur(gray, (21, 21)) - gray, 0.0, 255.0)   # net manh toi hon nen cuc bo; vung toi rong bi triet
    ink = cv2.GaussianBlur(ink, (3, 3), 0)
    h, w = ink.shape[:2]
    pts = np.asarray(poly, dtype=np.float32)
    centroid = np.mean(pts, axis=0)
    offsets = np.arange(-ZONE_SNAP_MAX_OUTWARD_PX, ZONE_SNAP_MAX_OFFSET_PX + 0.5, 1.0, dtype=np.float32)  # > 0 = vao trong
    angles = np.deg2rad(np.arange(-ZONE_SNAP_MAX_ANGLE_DEG, ZONE_SNAP_MAX_ANGLE_DEG + 0.1, 1.0, dtype=np.float32))
    ts = np.linspace(0.12, 0.88, 31, dtype=np.float32)
    lines = []
    for k in range(4):
        a, b = pts[k], pts[(k + 1) % 4]
        mid = (a + b) * 0.5
        v = b - a
        L = float(np.linalg.norm(v))
        if L < 20.0:
            return poly
        v /= L
        best_e, best_line = -1.0, None
        for th in angles:
            c, s_ = float(np.cos(th)), float(np.sin(th))
            vr = np.array([v[0] * c - v[1] * s_, v[0] * s_ + v[1] * c], dtype=np.float32)
            nr = np.array([-vr[1], vr[0]], dtype=np.float32)
            if float(np.dot(centroid - mid, nr)) < 0.0:
                nr = -nr                      # nr huong VAO trong vung -> offset > 0 = vao trong
            seg = mid[None, :] + ((ts - 0.5) * L)[:, None] * vr[None, :]
            grid = seg[None, :, :] + offsets[:, None, None] * nr[None, None, :]
            xs = np.clip(np.round(grid[..., 0]).astype(np.int32), 0, w - 1)
            ys = np.clip(np.round(grid[..., 1]).astype(np.int32), 0, h - 1)
            e = np.mean(ink[ys, xs], axis=1) - 0.04 * np.abs(offsets)
            i = int(np.argmax(e))
            if float(e[i]) > best_e:
                best_e = float(e[i])
                best_line = (vr, mid + offsets[i] * nr)
        lines.append(best_line if best_e >= ZONE_SNAP_MIN_INK else None)

    def _isect(l1, l2):
        if l1 is None or l2 is None:
            return None
        (d1, p1), (d2, p2) = l1, l2
        den = float(d1[0] * d2[1] - d1[1] * d2[0])
        if abs(den) < 1e-6:
            return None
        t = float((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / den
        return p1 + t * d1

    out = []
    for k in range(4):
        q = _isect(lines[(k - 1) % 4], lines[k])   # goc k = giao canh (k-1) va canh k
        lim = ZONE_SNAP_MAX_CORNER_PX if max_corner_px is None else float(max_corner_px)
        if q is None or float(np.hypot(*(q - pts[k]))) > lim:
            q = pts[k]
        out.append([int(round(float(q[0]))), int(round(float(q[1])))])
    a0 = abs(float(cv2.contourArea(pts)))
    a1 = abs(float(cv2.contourArea(np.asarray(out, dtype=np.float32))))
    if a0 > 0 and not (0.75 <= a1 / a0 <= 1.30):
        return poly
    return out


class Kalman1DScalar:
    """Bộ lọc Kalman 1D vô hướng liên tục theo thời gian (Q tỷ lệ dt) để lọc độ tin cậy & tín hiệu đóng/mở Barie."""

    def __init__(self, q_rate: float = 0.35, r_meas: float = 0.25, x0: float = 0.0, p0: float = 0.5) -> None:
        self.q_rate = float(q_rate)
        self.r_meas = float(r_meas)
        self.x = float(x0)
        self.p = float(p0)

    def reset(self, x0: float = 0.0, p0: float = 0.5) -> None:
        self.x = float(x0)
        self.p = float(p0)

    def update(self, z: float, dt: float = 0.05, r_override: Optional[float] = None) -> float:
        dt_c = max(0.01, min(1.5, float(dt)))
        self.p += self.q_rate * dt_c
        r_eff = self.r_meas if r_override is None else float(r_override)
        k = self.p / (self.p + max(1e-6, r_eff))
        self.x += k * (float(z) - self.x)
        self.p = max(1e-4, (1.0 - k) * self.p)
        return self.x


class Kalman1DConstantVelocity:
    """Bộ lọc Kalman 1D vận tốc hằng (trạng thái [s, v] = [khoảng cách có dấu tới vạch Barie (px), vận tốc (px/s)])."""

    def __init__(
        self,
        s0: float,
        *,
        q_accel: float = 1800.0,
        r_meas: float = 225.0,
    ) -> None:
        self.s = float(s0)
        self.v = 0.0
        self.q_accel = float(q_accel)
        self.r_meas = float(r_meas)
        self.p00 = 250.0
        self.p01 = 0.0
        self.p11 = 4000.0
        self.updates = 1
        self._jump_cand: Optional[float] = None
        self._jump_streak: int = 0

    def predict(self, dt: float, *, missed: bool = False) -> Tuple[float, float]:
        dt_c = max(0.015, min(0.35, float(dt)))
        vel_damp = 0.84 if missed else 0.96
        self.s += self.v * dt_c
        self.v *= vel_damp

        dt2 = dt_c * dt_c
        dt3 = dt2 * dt_c
        dt4 = dt2 * dt2
        p00 = self.p00 + 2.0 * dt_c * self.p01 + dt2 * self.p11 + 0.25 * dt4 * self.q_accel
        p01 = self.p01 + dt_c * self.p11 + 0.5 * dt3 * self.q_accel
        p11 = self.p11 + dt2 * self.q_accel
        self.p00 = min(p00, 1.0e5)
        self.p01 = max(-1.0e5, min(p01, 1.0e5))
        self.p11 = min(p11, 2.5e5)
        return self.s, self.v

    def update(self, z_s: float, *, confidence: float = 0.85, dt: float = 0.05) -> Tuple[float, float]:
        self.predict(dt, missed=False)
        z = float(z_s)
        innov = z - self.s
        r_eff = self.r_meas * (1.0 if float(confidence) >= 0.70 else 2.2)
        s_var = max(1e-3, self.p00 + r_eff)
        gate_px = max(72.0, 3.0 * math.sqrt(s_var))

        if self.updates >= 2 and abs(innov) > gate_px:
            if self._jump_cand is not None and abs(z - self._jump_cand) <= 50.0:
                self._jump_streak += 1
            else:
                self._jump_cand = z
                self._jump_streak = 1

            if self._jump_streak >= 2:
                self.p00 = max(self.p00, 1400.0)
                s_var = max(1e-3, self.p00 + r_eff)
                self._jump_streak = 0
                self._jump_cand = None
            else:
                innov = max(-30.0, min(30.0, innov))
                r_eff *= 4.0
                s_var = max(1e-3, self.p00 + r_eff)
        else:
            self._jump_streak = 0
            self._jump_cand = None

        k0 = self.p00 / s_var
        k1 = self.p01 / s_var
        self.s += k0 * innov
        self.v = max(-1400.0, min(1400.0, self.v + k1 * innov))

        p00_new = max(1.0, (1.0 - k0) * self.p00)
        p01_new = (1.0 - k0) * self.p01
        p11_new = max(25.0, self.p11 - k1 * self.p01)
        self.p00, self.p01, self.p11 = p00_new, p01_new, p11_new
        self.updates += 1
        return self.s, self.v


@dataclass
class _TrackedBarrierCar:
    track_id: int
    centroid: Tuple[float, float]
    bbox: Tuple[int, int, int, int]
    box_pts: List[List[int]]
    zone: str
    origin_zone: str
    signed_dist: float
    confidence: float
    kf_1d: Kalman1DConstantVelocity = field(default_factory=lambda: Kalman1DConstantVelocity(0.0))
    kf_conf: Kalman1DScalar = field(default_factory=lambda: Kalman1DScalar(q_rate=0.4, r_meas=0.18, x0=0.85, p0=0.25))
    kf_signed_dist: float = 0.0
    seen_frames: int = 1
    missed_frames: int = 0
    visited_under: bool = False
    opposite_streak: int = 0
    zone_cand: str = ""
    zone_cand_frames: int = 0
    passed: bool = False
    last_seen_ts: float = 0.0
    velocity_n: float = 0.0
    zone_history: List[str] = field(default_factory=list)


class BarrierAutoController:
    """Bộ nhận diện xe tự do quanh vạch Barie + Kalman 1D + Máy trạng thái điều khiển đóng/mở tự động 2 chiều."""

    def __init__(
        self,
        car_detector: Any = None,
        config: Optional[Dict[str, Any]] = None,
        *,
        confirm_frames: int = 2,
        max_missed_frames: int = 8,
        periodic_refresh_sec: float = 0.6,
    ) -> None:
        self.car_detector = car_detector
        self.confirm_frames = max(1, int(confirm_frames))
        self.max_missed_frames = max(1, int(max_missed_frames))
        self.periodic_refresh_sec = float(periodic_refresh_sec)

        base_cfg = get_default_barrier_config()
        if isinstance(config, dict):
            base_cfg.update(config)
        self.config: Dict[str, Any] = base_cfg

        self._k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._k_bg_close = cv2.getStructuringElement(cv2.MORPH_RECT, (19, 19))

        self._geom_key: Optional[Tuple[Any, ...]] = None
        self._geom: Optional[Dict[str, Any]] = None

        self._ref_corridor_gray: Optional[np.ndarray] = None
        self._last_eval_ts: float = 0.0
        self._last_detections: List[Dict[str, Any]] = []

        self._zone_kf: Dict[str, Kalman1DScalar] = {
            "BEFORE_BARRIER": Kalman1DScalar(q_rate=2.4, r_meas=0.18, x0=0.0, p0=0.5),
            "UNDER_BARRIER": Kalman1DScalar(q_rate=3.0, r_meas=0.14, x0=0.0, p0=0.5),
            "AFTER_BARRIER": Kalman1DScalar(q_rate=2.4, r_meas=0.18, x0=0.0, p0=0.5),
        }
        self._zone_hits: Dict[str, int] = {"BEFORE_BARRIER": 0, "UNDER_BARRIER": 0, "AFTER_BARRIER": 0}
        self._zone_missed: Dict[str, int] = {"BEFORE_BARRIER": 99, "UNDER_BARRIER": 99, "AFTER_BARRIER": 99}
        self._zone_det: Dict[str, Optional[Dict[str, Any]]] = {"BEFORE_BARRIER": None, "UNDER_BARRIER": None, "AFTER_BARRIER": None}
        self._zone_last_seen_ts: Dict[str, float] = {"BEFORE_BARRIER": -999.0, "UNDER_BARRIER": -999.0, "AFTER_BARRIER": -999.0}
        self._car_kf: Kalman1DConstantVelocity = Kalman1DConstantVelocity(0.0)
        self._car_kf_inited: bool = False
        self._car_kf_last_ts: float = 0.0

        self._fsm: str = "IDLE"
        self._passage_done: bool = False
        self._recent_closed_dir: str = "NONE"
        self._recent_closed_ts: float = -999.0
        self._obs_entry_base_slots: int = 0
        self._obs_started_ts: float = 0.0
        self._obs_empty_since: Optional[float] = None
        self._dual_wait_active: bool = False
        self._dual_wait_clear_since: Optional[float] = None

        self.gate_state: str = "CLOSED"
        self.status_code: str = "IDLE_CLOSED"
        self.status_text: str = "BARIE DONG - CHO XE"
        self.active_direction: str = "NONE"
        self.lot_full_denied: bool = False
        self._clear_since_ts: Optional[float] = None
        self._opened_at_ts: float = 0.0
        self._closed_at_ts: float = -999.0
        self._last_update_ts: float = 0.0
        self._gate_demand_kf: Kalman1DScalar = Kalman1DScalar(q_rate=1.60, r_meas=0.16, x0=0.0, p0=0.5)

        self._arm_closed_ref: Optional[np.ndarray] = None
        self._arm_ref_geom_key: Optional[Tuple[int, int, int, int]] = None
        self._arm_closed_kf: Kalman1DScalar = Kalman1DScalar(q_rate=3.2, r_meas=0.16, x0=1.0, p0=0.4)
        self._arm_expected_gate: str = "CLOSED"
        self._arm_expected_changed_ts: float = -999.0
        self._arm_mismatch_since_ts: Optional[float] = None
        self._arm_visual_state: str = "CALIBRATING"
        self._arm_verified: bool = False
        self._arm_mismatch: bool = False
        self._arm_status_text: str = "DANG HOC CAN"

        self._last_output: Dict[str, Any] = self._build_idle_result()

    def update_config(self, new_cfg: Dict[str, Any]) -> None:
        if not isinstance(new_cfg, dict):
            return
        self.config.update(new_cfg)
        self._geom_key = None
        self._geom = None
        self.reset_tracking()

    def is_locked(self) -> bool:
        """Kiểm tra trạng thái khóa cố định độc lập của vị trí Barie (không liên quan khóa 4 ô đỗ / EV)."""
        return bool(self.config.get("locked", False))

    @staticmethod
    def _extract_ordered_slot_points_16(slots_pts: Optional[Dict[str, List[List[int]]]]) -> Optional[np.ndarray]:
        """Trích xuất đúng 16 đỉnh [4 ô x 4 góc chuẩn hóa] làm hệ quy chiếu phẳng Homography của tấm Formex."""
        if not isinstance(slots_pts, dict):
            return None
        pts_all: List[List[float]] = []
        for idx in range(1, 5):
            key = f"Slot {idx}"
            raw = slots_pts.get(key)
            if not isinstance(raw, list) or len(raw) != 4:
                return None
            arr = np.asarray(raw, dtype=np.float32)
            ys = np.argsort(arr[:, 1])
            top2 = arr[ys[:2]]
            bot2 = arr[ys[2:]]
            tl, tr = (top2[0], top2[1]) if top2[0, 0] <= top2[1, 0] else (top2[1], top2[0])
            bl, br = (bot2[0], bot2[1]) if bot2[0, 0] <= bot2[1, 0] else (bot2[1], bot2[0])
            pts_all.extend([tl.tolist(), bl.tolist(), br.tolist(), tr.tolist()])
        return np.asarray(pts_all, dtype=np.float32)

    def _update_slot_anchor_ref(
        self,
        slots_pts: Optional[Dict[str, List[List[int]]]],
        geom: Optional[Dict[str, Any]],
    ) -> None:
        """Lưu hệ quy chiếu Homography gắn chặt Barie (P1, P2, TRƯỚC, SAU) vào 4 ô đỗ trên cùng tấm Formex."""
        if geom is None or self._extract_ordered_slot_points_16(slots_pts) is None:
            return
        assert slots_pts is not None
        self.config["slot_anchor_ref"] = {
            "slots": {f"Slot {i}": [[int(round(p[0])), int(round(p[1]))] for p in slots_pts[f"Slot {i}"]] for i in range(1, 5)},
            "p1": [round(float(geom["p1"][0]), 2), round(float(geom["p1"][1]), 2)],
            "p2": [round(float(geom["p2"][0]), 2), round(float(geom["p2"][1]), 2)],
            "before_poly": [[int(round(p[0])), int(round(p[1]))] for p in geom["before_poly"]],
            "after_poly": [[int(round(p[0])), int(round(p[1]))] for p in geom["after_poly"]],
        }

    def reproject_and_resnap_to_slots(
        self,
        frame: np.ndarray,
        new_slots_pts: Dict[str, List[List[int]]],
        new_ev_pts: Optional[Dict[str, List[List[int]]]] = None,
        *,
        auto_lock: bool = True,
        resnap_visual: bool = True,
    ) -> Dict[str, Any]:
        """Tự động chiếu lại (Homography 16 điểm) toàn bộ Barie + 2 ô Trước/Sau theo 4 ô đỗ mới khi camera xê dịch/khởi động,"""
        anchor = self.config.get("slot_anchor_ref")
        if not isinstance(anchor, dict):
            return self.auto_detect_barrier_zones(frame, slots_pts=new_slots_pts, ev_pts=new_ev_pts, auto_lock=auto_lock)

        src16 = self._extract_ordered_slot_points_16(anchor.get("slots"))
        dst16 = self._extract_ordered_slot_points_16(new_slots_pts)
        if src16 is None or dst16 is None:
            return self.auto_detect_barrier_zones(frame, slots_pts=new_slots_pts, ev_pts=new_ev_pts, auto_lock=auto_lock)

        M_sim, inliers = cv2.estimateAffinePartial2D(
            src16, dst16, method=cv2.RANSAC, ransacReprojThreshold=6.0, maxIters=2000, confidence=0.995
        )
        if M_sim is None or inliers is None or int(np.sum(inliers)) < 8:
            return self.auto_detect_barrier_zones(frame, slots_pts=new_slots_pts, ev_pts=new_ev_pts, auto_lock=auto_lock)
        scale_est = float(np.hypot(M_sim[0, 0], M_sim[1, 0]))
        if not (0.60 <= scale_est <= 1.65):
            return self.auto_detect_barrier_zones(frame, slots_pts=new_slots_pts, ev_pts=new_ev_pts, auto_lock=auto_lock)

        def _warp_pts(pts_in: List[List[float]], as_int: bool = True) -> List[List[Any]]:
            arr = np.asarray(pts_in, dtype=np.float32).reshape(-1, 1, 2)
            out = cv2.transform(arr, M_sim).reshape(-1, 2)
            res_pts = []
            for px, py in out:
                cx = max(4.0, min(float(STD_WIDTH - 5), float(px)))
                cy = max(4.0, min(float(STD_HEIGHT - 5), float(py)))
                if as_int:
                    res_pts.append([int(round(cx)), int(round(cy))])
                else:
                    res_pts.append([round(cx, 2), round(cy, 2)])
            return res_pts

        ref_p1 = anchor.get("p1")
        ref_p2 = anchor.get("p2")
        ref_bp = anchor.get("before_poly")
        ref_ap = anchor.get("after_poly")
        if not (isinstance(ref_p1, list) and isinstance(ref_p2, list) and len(ref_p1) >= 2 and len(ref_p2) >= 2):
            return self.auto_detect_barrier_zones(frame, slots_pts=new_slots_pts, ev_pts=new_ev_pts, auto_lock=auto_lock)

        warped_line = _warp_pts([ref_p1, ref_p2], as_int=True)
        warped_bp = _warp_pts(ref_bp, as_int=True) if (isinstance(ref_bp, list) and len(ref_bp) == 4) else None
        warped_ap = _warp_pts(ref_ap, as_int=True) if (isinstance(ref_ap, list) and len(ref_ap) == 4) else None

        self.config["p1"] = warped_line[0]
        self.config["p2"] = warped_line[1]
        self.config["custom_before_poly"] = warped_bp
        self.config["custom_after_poly"] = warped_ap
        self.config["locked"] = False
        self.config["locked_geometry"] = None
        self._geom_key = None
        self._geom = None

        if not resnap_visual or frame is None or frame.size == 0:
            if auto_lock:
                self.lock_barrier(STD_WIDTH, STD_HEIGHT, slots_pts=new_slots_pts, ev_pts=new_ev_pts)
            g_now = self.get_geometry(STD_WIDTH, STD_HEIGHT, slots_pts=new_slots_pts, ev_pts=new_ev_pts)
            return {
                "found_before": warped_bp is not None,
                "found_after": warped_ap is not None,
                "reprojected": True,
                "before_poly": g_now["before_poly"] if g_now else warped_bp,
                "after_poly": g_now["after_poly"] if g_now else warped_ap,
            }

        res = self.auto_detect_barrier_zones(frame, slots_pts=new_slots_pts, ev_pts=new_ev_pts, auto_lock=False)

        def _poly_iou_local(p_a: Optional[List[List[int]]], p_b: Optional[List[List[int]]]) -> float:
            if not p_a or not p_b or len(p_a) != 4 or len(p_b) != 4:
                return 0.0
            a = np.asarray(p_a, dtype=np.int32)
            b = np.asarray(p_b, dtype=np.int32)
            x0 = max(0, int(min(np.min(a[:, 0]), np.min(b[:, 0]))))
            y0 = max(0, int(min(np.min(a[:, 1]), np.min(b[:, 1]))))
            x1 = min(STD_WIDTH, int(max(np.max(a[:, 0]), np.max(b[:, 0]))) + 2)
            y1 = min(STD_HEIGHT, int(max(np.max(a[:, 1]), np.max(b[:, 1]))) + 2)
            if x1 <= x0 or y1 <= y0:
                return 0.0
            m1 = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
            m2 = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
            cv2.fillPoly(m1, [a - np.array([x0, y0], dtype=np.int32)], 255)
            cv2.fillPoly(m2, [b - np.array([x0, y0], dtype=np.int32)], 255)
            inter = int(np.count_nonzero((m1 > 0) & (m2 > 0)))
            union = int(np.count_nonzero((m1 > 0) | (m2 > 0)))
            return (inter / float(union)) if union > 0 else 0.0

        def _is_consistent_with_prior(det_p: Optional[List[List[int]]], war_p: Optional[List[List[int]]]) -> bool:
            if not det_p or not war_p or len(det_p) != 4 or len(war_p) != 4:
                return False
            if _poly_iou_local(det_p, war_p) < 0.68:
                return False
            a_det = float(cv2.contourArea(np.asarray(det_p, dtype=np.int32)))
            a_war = float(cv2.contourArea(np.asarray(war_p, dtype=np.int32)))
            if a_war <= 100.0:
                return True
            ratio = a_det / a_war
            return (0.86 <= ratio <= 1.15)

        det_bp = self.config.get("custom_before_poly")
        det_ap = self.config.get("custom_after_poly")
        use_bp = det_bp
        use_ap = det_ap
        if warped_bp is not None and (not res.get("found_before") or not _is_consistent_with_prior(det_bp, warped_bp)):
            use_bp = warped_bp
        if warped_ap is not None and (not res.get("found_after") or not _is_consistent_with_prior(det_ap, warped_ap)):
            use_ap = warped_ap

        _work = frame if frame.shape[1::-1] == (STD_WIDTH, STD_HEIGHT) else cv2.resize(frame, (STD_WIDTH, STD_HEIGHT))
        use_bp = refine_zone_to_pencil_lines(_work, use_bp)   # 22/12/2026: ca khi dung vung chieu lai
        use_ap = refine_zone_to_pencil_lines(_work, use_ap)
        # 22/12/2026: chot chan theo bo cuc da duyet - lech qua xa vung chieu lai (anh sang la, bam nham net) -> dung vung chieu lai
        if warped_bp is not None and (use_bp is None or _poly_max_dev(use_bp, warped_bp) > BARRIER_PRIOR_MAX_DEV_PX):
            use_bp = refine_zone_to_pencil_lines(_work, warped_bp, max_corner_px=6.0)
        if warped_ap is not None and (use_ap is None or _poly_max_dev(use_ap, warped_ap) > BARRIER_PRIOR_MAX_DEV_PX):
            use_ap = refine_zone_to_pencil_lines(_work, warped_ap, max_corner_px=6.0)
        self.config["custom_before_poly"] = use_bp
        self.config["custom_after_poly"] = use_ap
        self._geom_key = None
        self._geom = None
        if auto_lock:
            self.lock_barrier(STD_WIDTH, STD_HEIGHT, slots_pts=new_slots_pts, ev_pts=new_ev_pts)
        self.reset_tracking()
        final_g = self.get_geometry(STD_WIDTH, STD_HEIGHT, slots_pts=new_slots_pts, ev_pts=new_ev_pts)
        return {
            "found_before": use_bp is not None,
            "found_after": use_ap is not None,
            "reprojected": True,
            "before_poly": final_g["before_poly"] if final_g else use_bp,
            "after_poly": final_g["after_poly"] if final_g else use_ap,
        }

    def lock_barrier(
        self,
        w_frame: int = STD_WIDTH,
        h_frame: int = STD_HEIGHT,
        slots_pts: Optional[Dict[str, List[List[int]]]] = None,
        ev_pts: Optional[Dict[str, List[List[int]]]] = None,
    ) -> Dict[str, Any]:
        """Khóa cứng vị trí & góc song song hiện tại của Barie, đóng băng tọa độ để không bị ảnh hưởng khi mở/quét lại 4 ô hoặc EV."""
        self.config["locked"] = False
        self.config["locked_geometry"] = None
        self._geom_key = None
        self._geom = None
        geom = self.get_geometry(w_frame, h_frame, slots_pts=slots_pts, ev_pts=ev_pts)
        if geom is not None:
            self.config["locked_geometry"] = {
                "p1": [round(float(geom["p1"][0]), 2), round(float(geom["p1"][1]), 2)],
                "p2": [round(float(geom["p2"][0]), 2), round(float(geom["p2"][1]), 2)],
                "drive_dir": [round(float(geom["drive_dir"][0]), 6), round(float(geom["drive_dir"][1]), 6)],
                "before_depth": round(float(geom["before_depth"]), 2),
                "after_depth": round(float(geom["after_depth"]), 2),
                "under_hw": round(float(geom["under_hw"]), 2),
                "before_poly": [list(pt) for pt in geom["before_poly"]],
                "under_poly": [list(pt) for pt in geom["under_poly"]],
                "after_poly": [list(pt) for pt in geom["after_poly"]],
            }
            self._update_slot_anchor_ref(slots_pts, geom)
        self.config["locked"] = True
        self._geom_key = None
        self._geom = None
        return dict(self.config)

    def unlock_barrier(self) -> Dict[str, Any]:
        """Mở khóa Barie độc lập để vẽ lại vạch hoặc đảo chiều Trước/Sau (giữ nguyên 2 ô Trước/Sau đã xác định)."""
        lgeo = self.config.get("locked_geometry")
        if isinstance(lgeo, dict):
            if not self.config.get("custom_before_poly") and isinstance(lgeo.get("before_poly"), list) and len(lgeo["before_poly"]) == 4:
                self.config["custom_before_poly"] = [list(pt) for pt in lgeo["before_poly"]]
            if not self.config.get("custom_after_poly") and isinstance(lgeo.get("after_poly"), list) and len(lgeo["after_poly"]) == 4:
                self.config["custom_after_poly"] = [list(pt) for pt in lgeo["after_poly"]]
        self.config["locked"] = False
        self.config["locked_geometry"] = None
        self._geom_key = None
        self._geom = None
        return dict(self.config)

    def auto_detect_barrier_zones(
        self,
        frame: np.ndarray,
        slots_pts: Optional[Dict[str, List[List[int]]]] = None,
        ev_pts: Optional[Dict[str, List[List[int]]]] = None,
        *,
        auto_lock: bool = False,
    ) -> Dict[str, Any]:
        """Tự động nhận diện & bám khít 2 ô TRƯỚC / SAU vẽ bằng bút chì/bút lông 2 bên vạch Barie hiện tại"""
        if frame is None or frame.size == 0:
            return {"found_before": False, "found_after": False, "before_poly": None, "after_poly": None}

        h_f, w_f = frame.shape[:2]
        if (w_f, h_f) != (STD_WIDTH, STD_HEIGHT):
            work = cv2.resize(frame, (STD_WIDTH, STD_HEIGHT), interpolation=cv2.INTER_LINEAR)
            w_f, h_f = STD_WIDTH, STD_HEIGHT
        else:
            work = frame

        prev_locked = self.is_locked()
        prev_lgeo = self.config.get("locked_geometry")
        prev_cb = self.config.get("custom_before_poly")
        prev_ca = self.config.get("custom_after_poly")
        self.config["locked"] = False
        self.config["locked_geometry"] = None
        self.config["custom_before_poly"] = None
        self.config["custom_after_poly"] = None
        self._geom_key = None
        self._geom = None
        base_geom = self.get_geometry(w_f, h_f, slots_pts=slots_pts, ev_pts=ev_pts)
        if base_geom is None:
            self.config["locked"] = prev_locked
            self.config["locked_geometry"] = prev_lgeo
            self.config["custom_before_poly"] = prev_cb
            self.config["custom_after_poly"] = prev_ca
            return {"found_before": False, "found_after": False, "before_poly": None, "after_poly": None}

        p1 = np.asarray(base_geom["p1"], dtype=np.float32)
        p2 = np.asarray(base_geom["p2"], dtype=np.float32)
        p_top, p_bot = (p2, p1) if float(p2[1]) < float(p1[1]) else (p1, p2)
        t_up_v = p_top - p_bot
        line_len = float(np.linalg.norm(t_up_v))
        if line_len < 30.0:
            self.config["locked"] = prev_locked
            self.config["locked_geometry"] = prev_lgeo
            self.config["custom_before_poly"] = prev_cb
            self.config["custom_after_poly"] = prev_ca
            return {"found_before": False, "found_after": False, "before_poly": None, "after_poly": None}
        t_up = t_up_v / line_len
        drive_dir = np.asarray(base_geom["drive_dir"], dtype=np.float32)
        under_hw = float(base_geom["under_hw"])

        slot_excl = np.zeros((h_f, w_f), dtype=np.uint8)
        for pts in (slots_pts or {}).values():
            if len(pts) >= 4:
                cv2.fillPoly(slot_excl, [np.round(np.asarray(pts, dtype=np.float32)).astype(np.int32)], 255)
        if np.any(slot_excl):
            k_slot = np.zeros((37, 15), dtype=np.uint8)
            k_slot[:24, :] = 1
            slot_excl = cv2.dilate(slot_excl, k_slot)

        excl_mask = slot_excl.copy()
        for pts in (ev_pts or {}).values():
            if len(pts) >= 4:
                cv2.fillPoly(excl_mask, [np.round(np.asarray(pts, dtype=np.float32)).astype(np.int32)], 255)

        ez_logo_full = np.zeros((h_f, w_f), dtype=np.uint8)
        ez_logo_solid = np.zeros((h_f, w_f), dtype=np.uint8)
        work_clean = work.copy()
        ez_h, ez_w = min(135, h_f), min(340, w_f)
        if ez_h > 10 and ez_w > 10:
            ez_roi = work[:ez_h, :ez_w]
            ez_g = cv2.cvtColor(ez_roi, cv2.COLOR_BGR2GRAY)
            ez_s = cv2.cvtColor(ez_roi, cv2.COLOR_BGR2HSV)[:, :, 1]
            ez_bg = cv2.GaussianBlur(ez_g, (17, 17), 0)
            ez_raw = ((ez_g >= 238) & (ez_s < 32) & ((ez_g.astype(np.int16) - ez_bg.astype(np.int16)) > 12)).astype(np.uint8) * 255
            if int(np.count_nonzero(ez_raw)) > 30:
                ez_inp_mask = cv2.dilate(ez_raw, np.ones((5, 5), np.uint8))
                work_clean[:ez_h, :ez_w] = cv2.inpaint(ez_roi, ez_inp_mask, 5, cv2.INPAINT_TELEA)
                ez_logo_full[:ez_h, :ez_w] = ez_inp_mask
                ez_solid = cv2.morphologyEx(ez_inp_mask, cv2.MORPH_CLOSE, np.ones((17, 17), np.uint8))
                ez_logo_solid[:ez_h, :ez_w] = cv2.dilate(ez_solid, np.ones((5, 5), np.uint8))

        valid_frame_mask = np.full((h_f, w_f), 255, dtype=np.uint8)
        valid_frame_mask[:2, :] = 0
        valid_frame_mask[-2:, :] = 0
        valid_frame_mask[:, :2] = 0
        valid_frame_mask[:, -2:] = 0

        work_g = cv2.cvtColor(work_clean, cv2.COLOR_BGR2GRAY)
        work_hsv = cv2.cvtColor(work_clean, cv2.COLOR_BGR2HSV)
        board_full = self._compute_board_surface_mask(work_clean, work_g, work_hsv)
        board_inner = cv2.erode(
            board_full,
            cv2.getStructuringElement(cv2.MORPH_RECT, (13, 13)),
            borderType=cv2.BORDER_REPLICATE,
        )
        valid_frame_mask = cv2.bitwise_and(valid_frame_mask, board_inner)

        def _top_peaks_1d(arr: np.ndarray, lo: int, hi: int, min_sep: int = 16, max_k: int = 14, min_val: float = 0.20) -> List[int]:
            sub = arr[lo:hi]
            if sub.size < 3:
                return []
            idxs = []
            for i in range(1, sub.size - 1):
                v = float(sub[i])
                if v >= min_val and v >= float(sub[i - 1]) and v >= float(sub[i + 1]):
                    idxs.append((v, lo + i))
            idxs.sort(reverse=True)
            picked: List[Tuple[float, int]] = []
            for v, pos in idxs:
                if all(abs(pos - p) >= min_sep for _, p in picked):
                    picked.append((v, pos))
                    if len(picked) >= max_k:
                        break
            return [p for _, p in picked]

        def _detect_side(side_sign: float) -> Optional[List[List[int]]]:
            axis_d = side_sign * drive_dir
            pad_top = 80
            pad_bot = 280
            W_r = 440
            H_r = int(round(line_len)) + pad_top + pad_bot

            origin_img = p_top + float(pad_top) * t_up
            src_pts = np.float32([
                origin_img,
                origin_img + float(W_r) * axis_d,
                origin_img - float(H_r) * t_up,
            ])
            dst_pts = np.float32([[0.0, 0.0], [float(W_r), 0.0], [0.0, float(H_r)]])
            M = cv2.getAffineTransform(src_pts, dst_pts)
            M_inv = cv2.getAffineTransform(dst_pts, src_pts)

            rect_bgr = cv2.warpAffine(work_clean, M, (W_r, H_r), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            rect_excl = cv2.warpAffine(excl_mask, M, (W_r, H_r), flags=cv2.INTER_NEAREST, borderValue=0)
            rect_ez = cv2.warpAffine(ez_logo_full, M, (W_r, H_r), flags=cv2.INTER_NEAREST, borderValue=0)
            rect_ez_v = cv2.warpAffine(ez_logo_solid, M, (W_r, H_r), flags=cv2.INTER_NEAREST, borderValue=0)
            rect_slot_excl = cv2.warpAffine(slot_excl, M, (W_r, H_r), flags=cv2.INTER_NEAREST, borderValue=0)
            rect_valid = cv2.warpAffine(valid_frame_mask, M, (W_r, H_r), flags=cv2.INTER_NEAREST, borderValue=0)

            gray = cv2.GaussianBlur(cv2.cvtColor(rect_bgr, cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.float32)
            hsv = cv2.cvtColor(rect_bgr, cv2.COLOR_BGR2HSV)

            pad_x = cv2.copyMakeBorder(gray, 0, 0, 10, 10, cv2.BORDER_REPLICATE)
            left_bg = cv2.blur(pad_x[:, :-14], (6, 3))[:, :W_r]
            right_bg = cv2.blur(pad_x[:, 14:], (6, 3))[:, :W_r]
            v_bg_norm = 160.0 / np.maximum(75.0, 0.5 * (left_bg + right_bg))
            both_v = (
                (left_bg > 78.0)
                & (right_bg > 78.0)
                & (np.abs(left_bg - right_bg) < 28.0)
                & (hsv[:, :, 1] < 58)
                & (rect_excl == 0)
                & (rect_ez_v == 0)
                & (rect_valid > 0)
            )
            v_drop = (np.minimum(left_bg, right_bg) - gray) * v_bg_norm
            v_ink = np.where((v_drop > 2.2) & (v_drop < 240.0) & both_v, np.minimum(v_drop - 2.0, 52.0), 0.0).astype(np.float32)

            pad_y = cv2.copyMakeBorder(gray, 10, 10, 0, 0, cv2.BORDER_REPLICATE)
            top_bg = cv2.blur(pad_y[:-14, :], (3, 6))[:H_r, :]
            bot_bg = cv2.blur(pad_y[14:, :], (3, 6))[:H_r, :]
            h_bg_norm = 160.0 / np.maximum(75.0, 0.5 * (top_bg + bot_bg))
            both_h = (
                (top_bg > 78.0)
                & (bot_bg > 78.0)
                & (np.abs(top_bg - bot_bg) < 28.0)
                & (hsv[:, :, 1] < 58)
                & (rect_excl == 0)
                & (rect_ez == 0)
                & (rect_valid > 0)
            )
            h_drop = (np.minimum(top_bg, bot_bg) - gray) * h_bg_norm
            h_ink = np.where((h_drop > 2.2) & (h_drop < 240.0) & both_h, np.minimum(h_drop - 2.0, 52.0), 0.0).astype(np.float32)

            v_ink_s = cv2.dilate(v_ink, np.ones((1, 13), np.uint8))
            h_ink_s = cv2.dilate(h_ink, np.ones((15, 1), np.uint8))

            v_prof = cv2.GaussianBlur(np.mean(cv2.dilate(v_ink, np.ones((1, 9), np.uint8)), axis=0).reshape(1, -1), (7, 1), 0).ravel()
            h_prof = cv2.GaussianBlur(np.mean(cv2.dilate(h_ink, np.ones((7, 1), np.uint8)), axis=1).reshape(-1, 1), (1, 7), 0).ravel()

            u_cands = _top_peaks_1d(v_prof, 10, W_r - 8, min_sep=9, max_k=24, min_val=0.14)
            if all(abs(u - 12) >= 12 for u in u_cands):
                u_cands.append(12)
            u_cands.sort()

            v_cands = _top_peaks_1d(h_prof, 6, H_r - 10, min_sep=16, max_k=20, min_val=0.14)
            v_cands.sort()

            bar_mid_v = float(pad_top) + 0.5 * float(line_len)

            def _vis_cov(strip_ink: np.ndarray, strip_ez: np.ndarray) -> Tuple[float, float]:
                vis = (strip_ez == 0)
                n_vis = int(np.count_nonzero(vis))
                if n_vis < 8:
                    return 0.0, 0.0
                vals = strip_ink[vis]
                return float(np.mean(vals)), float(np.mean(vals > 1.2))

            def _search_best(min_u1: int) -> Tuple[float, Optional[Tuple[int, int, int, int]]]:
                b_score = -1.0
                b_quad: Optional[Tuple[int, int, int, int]] = None
                for i1 in range(len(u_cands)):
                    u1 = u_cands[i1]
                    if u1 < min_u1 or u1 > 165:
                        continue
                    for i2 in range(i1 + 1, len(u_cands)):
                        u2 = u_cands[i2]
                        w_box = u2 - u1
                        if w_box < 100 or w_box > 290:
                            continue
                        for j1 in range(len(v_cands)):
                            v1 = v_cands[j1]
                            for j2 in range(j1 + 1, len(v_cands)):
                                v2 = v_cands[j2]
                                h_box = v2 - v1
                                if h_box < 140 or h_box > 315:
                                    continue
                                if int(np.count_nonzero(rect_slot_excl[v1:v2, u1:u2])) > 0:
                                    continue
                                if int(np.count_nonzero(rect_excl[v1:v2, u1:u2])) > int(0.015 * w_box * h_box):
                                    continue
                                if float(np.mean(rect_valid[v1:v2, u1:u2] > 0)) < 0.72:
                                    continue
                                if float(np.mean(gray[v1 + 10:v2 - 10, u1 + 10:u2 - 10])) < 95.0:
                                    continue
                                if float(np.mean(hsv[v1 + 10:v2 - 10, u1 + 10:u2 - 10, 1])) > 52.0:
                                    continue

                                s_left, cov_l = _vis_cov(v_ink_s[v1 + 6:v2 - 6, u1], rect_ez[v1 + 6:v2 - 6, u1])
                                s_right, cov_r = _vis_cov(v_ink_s[v1 + 6:v2 - 6, u2], rect_ez[v1 + 6:v2 - 6, u2])
                                s_top, cov_t = _vis_cov(h_ink_s[v1, u1 + 6:u2 - 6], rect_ez[v1, u1 + 6:u2 - 6])
                                s_bot, cov_b = _vis_cov(h_ink_s[v2, u1 + 6:u2 - 6], rect_ez[v2, u1 + 6:u2 - 6])

                                if cov_r < 0.28 or cov_t < 0.25 or cov_b < 0.28:
                                    continue
                                if u1 > 20 and cov_l < 0.28:
                                    continue

                                interior_ink = float(np.mean(v_ink[v1 + 12:v2 - 12, u1 + 11:u2 - 11])) if w_box > 34 else 0.0
                                interior_h_ink = float(np.mean(h_ink[v1 + 12:v2 - 12, u1 + 11:u2 - 11])) if h_box > 34 else 0.0
                                inner_v_pen = 0.0
                                if (u2 - u1) > 40 and (v2 - v1) > 60:
                                    sub_v_cov = np.mean(v_ink_s[v1 + 18:v2 - 18, u1 + 9:u2 - 9] > 1.8, axis=0)
                                    if sub_v_cov.size > 0:
                                        max_in_cov = float(np.max(sub_v_cov))
                                        if max_in_cov >= 0.42:
                                            inner_v_pen = 3.2 * (max_in_cov - 0.30)
                                eff_l = s_left if u1 > 20 else max(s_left, 0.7 * s_right)
                                eff_cov_l = cov_l if u1 > 20 else max(cov_l, 0.75)
                                gmean_cov = (eff_cov_l * cov_r * cov_t * cov_b) ** 0.25
                                gmean_str = (max(0.1, eff_l) * max(0.1, s_right) * max(0.1, s_top) * max(0.1, s_bot)) ** 0.25
                                prox_u = 1.0 / (1.0 + max(0.0, float(u1) - 75.0) / 145.0)
                                v_mid = 0.5 * (float(v1) + float(v2))
                                prox_v = 1.0 / (1.0 + abs(v_mid - bar_mid_v) / 420.0)
                                score = (gmean_cov * (1.0 + 0.16 * gmean_str) * prox_u * prox_v) / (1.0 + 3.0 * interior_ink + 2.0 * interior_h_ink + inner_v_pen)
                                if score > b_score:
                                    b_score = score
                                    b_quad = (u1, u2, v1, v2)
                return b_score, b_quad

            _, best_quad = _search_best(12)
            if best_quad is None:
                _, best_quad = _search_best(4)
            if best_quad is None:
                return None

            u1, u2, v1, v2 = best_quad

            def _fit_robust_line(xs: List[float], ys: List[float], ws: List[float], x_a: float, x_b: float, fallback: float, max_span: float, lo_c: float, hi_c: float) -> Tuple[float, float]:
                if len(xs) < 2:
                    val = float(ys[0]) if len(ys) == 1 else float(fallback)
                    return val, val
                med_y = float(np.median(ys))
                inliers = [(x, y, w) for x, y, w in zip(xs, ys, ws) if abs(y - med_y) <= 10.0]
                if len(inliers) < 2:
                    return float(np.clip(med_y, lo_c, hi_c)), float(np.clip(med_y, lo_c, hi_c))
                slopes = []
                for idx_i in range(len(inliers)):
                    for idx_j in range(idx_i + 1, len(inliers)):
                        dx = inliers[idx_j][0] - inliers[idx_i][0]
                        if abs(dx) >= 18.0:
                            slopes.append((inliers[idx_j][1] - inliers[idx_i][1]) / dx)
                sl = float(np.median(slopes)) if slopes else 0.0
                intercepts = [y - sl * x for x, y, _ in inliers]
                b0 = float(np.median(intercepts))
                ya = sl * x_a + b0
                yb = sl * x_b + b0
                if abs(yb - ya) > max_span:
                    return float(np.clip(med_y, lo_c, hi_c)), float(np.clip(med_y, lo_c, hi_c))
                return float(np.clip(ya, lo_c, hi_c)), float(np.clip(yb, lo_c, hi_c))

            def _refine_horiz(v_est: int) -> Tuple[float, float, List[Tuple[float, float]]]:
                ua, ub = max(0, u1 + 6), min(W_r, u2 - 6)
                lo, hi = max(2, v_est - 16), min(H_r - 2, v_est + 17)
                n_slices = 7
                xs_p, ys_p, ws_p = [], [], []
                step = (ub - ua) / float(n_slices)
                for k in range(n_slices):
                    sa = int(round(ua + k * step))
                    sb = max(sa + 4, int(round(ua + (k + 1) * step)))
                    sub_ink = h_ink[lo:hi, sa:sb]
                    sub_vis = (rect_ez[lo:hi, sa:sb] == 0)
                    vis_cnt = np.sum(sub_vis, axis=1)
                    raw_prof = np.where(vis_cnt >= 3, np.sum(np.where(sub_vis, sub_ink, 0.0), axis=1) / np.maximum(1, vis_cnt), 0.0).astype(np.float32)
                    prof = cv2.GaussianBlur(raw_prof.reshape(-1, 1), (1, 5), 0).ravel()
                    pk = float(np.max(prof))
                    if pk >= 0.55:
                        xs_p.append(0.5 * (sa + sb))
                        ys_p.append(float(lo + int(np.argmax(prof))))
                        ws_p.append(pk)
                ya, yb = _fit_robust_line(xs_p, ys_p, ws_p, float(u1), float(u2), float(v_est), 28.0, 2.0, float(H_r - 3))
                return ya, yb, list(zip(xs_p, ys_p))

            def _refine_vert(u_est: int, va: int, vb: int, is_outer: bool = False) -> Tuple[float, float]:
                if u_est <= 10:
                    return float(u_est), float(u_est)
                lo, hi = max(2, u_est - 9), min(W_r - 2, u_est + 10)
                ya, yb = max(0, va + 6), min(H_r, vb - 6)
                n_slices = 7
                xs_p, ys_p, ws_p = [], [], []
                step = (yb - ya) / float(n_slices)
                for k in range(n_slices):
                    sa = int(round(ya + k * step))
                    sb = max(sa + 4, int(round(ya + (k + 1) * step)))
                    sub_ink = v_ink[sa:sb, lo:hi]
                    sub_vis = (rect_ez_v[sa:sb, lo:hi] == 0)
                    vis_cnt = np.sum(sub_vis, axis=0)
                    raw_prof = np.where(vis_cnt >= 4, np.sum(np.where(sub_vis, sub_ink, 0.0), axis=0) / np.maximum(1, vis_cnt), 0.0).astype(np.float32)
                    prof = cv2.GaussianBlur(raw_prof.reshape(1, -1), (5, 1), 0).ravel()
                    pk = float(np.max(prof))
                    if pk >= 0.55:
                        xs_p.append(0.5 * (sa + sb))
                        ys_p.append(float(lo + int(np.argmax(prof))))
                        ws_p.append(pk)
                base_ut, base_ub = _fit_robust_line(xs_p, ys_p, ws_p, float(va), float(vb), float(u_est), 24.0, 2.0, float(W_r - 3))
                # Slanted-line search follows faint perspective-tilted pencil edges (>24px drift in rectified frame)
                if (yb - ya) >= 40:
                    v_ink3 = cv2.dilate(v_ink, np.ones((1, 3), np.uint8))
                    vs = np.linspace(float(ya), float(yb), 48)
                    vi = np.clip(np.round(vs).astype(int), 0, H_r - 1)
                    v_mid = 0.5 * float(va + vb)
                    dv = vs - v_mid
                    u_min_s = max(2.0, float(u_est) - (22.0 if is_outer else 12.0))
                    if is_outer:
                        u_min_s = max(u_min_s, float(u1) + 95.0)
                    u_max_s = min(float(W_r - 3), float(u_est) + (30.0 if is_outer else 12.0))
                    if u_max_s >= u_min_s:
                        u_mids = np.arange(u_min_s, u_max_s + 0.5, 1.0, dtype=np.float32)
                        slopes = np.linspace(-0.22, 0.22, 45, dtype=np.float32)
                        span_v = max(1.0, float(vb - va))
                        us_b = base_ut + (base_ub - base_ut) * (vs - float(va)) / span_v
                        ui_b = np.clip(np.round(us_b).astype(int), 0, W_r - 1)
                        vis_b = (rect_ez_v[vi, ui_b] == 0)
                        if int(np.count_nonzero(vis_b)) >= 12:
                            vb_ink = v_ink3[vi[vis_b], ui_b[vis_b]]
                            base_cov = float(np.mean(vb_ink > 0.6))
                            base_sc = base_cov * (1.0 + 0.15 * float(np.mean(np.minimum(vb_ink, 18.0))))
                        else:
                            base_cov, base_sc = 0.0, 0.0
                        best_sc, best_ut, best_ub = -1.0, base_ut, base_ub
                        prox_w = 1.0 / (1.0 + np.abs(u_mids - float(u_est)) / 140.0)
                        if base_cov < 0.75:
                            for sl in slopes:
                                us = u_mids[:, None] + sl * dv[None, :]
                                ui = np.clip(np.round(us).astype(int), 0, W_r - 1)
                                vis_m = (rect_ez_v[vi[None, :], ui] == 0)
                                vis_n = np.sum(vis_m, axis=1)
                                vals = np.where(vis_m, v_ink3[vi[None, :], ui], 0.0)
                                cov = np.sum((vals > 0.6) & vis_m, axis=1) / np.maximum(1, vis_n)
                                mean_v = np.sum(np.minimum(vals, 18.0), axis=1) / np.maximum(1, vis_n)
                                sc = np.where((vis_n >= 12) & (cov >= max(0.48, base_cov + 0.12)), cov * (1.0 + 0.15 * mean_v) * prox_w, -1.0)
                                bi = int(np.argmax(sc))
                                if float(sc[bi]) > best_sc:
                                    ut_c = float(np.clip(u_mids[bi] + sl * (float(va) - v_mid), 2.0, float(W_r - 3)))
                                    ub_c = float(np.clip(u_mids[bi] + sl * (float(vb) - v_mid), 2.0, float(W_r - 3)))
                                    near_anchor = (min(ut_c, ub_c) - 10.0) <= float(u_est) <= (max(ut_c, ub_c) + 10.0)
                                    if near_anchor and abs(ub_c - ut_c) <= 48.0:
                                        best_sc, best_ut, best_ub = float(sc[bi]), ut_c, ub_c
                        if best_sc > max(0.35, base_sc * 1.08):
                            return best_ut, best_ub
                return base_ut, base_ub

            vt1, vt2, top_pts = _refine_horiz(v1)
            vb1, vb2, bot_pts = _refine_horiz(v2)
            if (len(top_pts) < 3 and len(bot_pts) >= 3) or abs((vt2 - vt1) - (vb2 - vb1)) > 18.0:
                du_box = max(1.0, float(u2 - u1))
                sl_b = (vb2 - vb1) / du_box
                if top_pts:
                    b0_t = float(np.median([yp - sl_b * xp for xp, yp in top_pts]))
                else:
                    b0_t = float(v1) - sl_b * (0.5 * float(u1 + u2))
                vt1 = float(np.clip(sl_b * float(u1) + b0_t, 2.0, float(H_r - 3)))
                vt2 = float(np.clip(sl_b * float(u2) + b0_t, 2.0, float(H_r - 3)))
            u1_t, u1_b = _refine_vert(u1, int(min(vt1, vt2)), int(max(vb1, vb2)), is_outer=False)
            u2_t, u2_b = _refine_vert(u2, int(min(vt1, vt2)), int(max(vb1, vb2)), is_outer=True)

            rect_corners = np.float32([
                [u2_b, vb2],
                [u2_t, vt2],
                [u1_t, vt1],
                [u1_b, vb1],
            ]).reshape(-1, 1, 2)
            img_corners = cv2.transform(rect_corners, M_inv).reshape(-1, 2)
            poly = [
                [max(4, min(w_f - 5, int(round(float(pt[0]))))), max(4, min(h_f - 5, int(round(float(pt[1])))))]
                for pt in img_corners
            ]
            if slots_pts:
                for pt in poly:
                    for s_pts in slots_pts.values():
                        if len(s_pts) < 4:
                            continue
                        s_xs = [float(p[0]) for p in s_pts]
                        s_ys = [float(p[1]) for p in s_pts]
                        if (min(s_xs) - 10.0) <= float(pt[0]) <= (max(s_xs) + 10.0):
                            max_allowed_y = int(round(min(s_ys) - 12.0))
                            if pt[1] > max_allowed_y:
                                pt[1] = max(4, max_allowed_y)
            p_arr = np.array(poly, dtype=np.int32)
            if cv2.contourArea(p_arr) < 14000.0:
                return None
            return poly

        p_mid_bar = 0.5 * (p1 + p2)

        def _is_valid_side_poly(poly: Optional[List[List[int]]], expected_sign: float) -> bool:
            if not isinstance(poly, list) or len(poly) != 4:
                return False
            arr = np.asarray(poly, dtype=np.float32)
            ctr = np.mean(arr, axis=0)
            signed_d = float(np.dot(ctr - p_mid_bar, drive_dir))
            return (signed_d * expected_sign) > 25.0

        bp = _detect_side(-1.0)
        ap = _detect_side(+1.0)
        if not _is_valid_side_poly(bp, -1.0):
            bp = None
        if not _is_valid_side_poly(ap, +1.0):
            ap = None

        fallback_bp = prev_cb if _is_valid_side_poly(prev_cb, -1.0) else None
        fallback_ap = prev_ca if _is_valid_side_poly(prev_ca, +1.0) else None
        final_bp = bp if bp is not None else fallback_bp
        final_ap = ap if ap is not None else fallback_ap

        if final_bp is not None and final_ap is not None:
            if self._convex_overlap_area(np.array(final_bp, dtype=np.int32), np.array(final_ap, dtype=np.int32)) > 500.0:
                if bp is None:
                    final_bp = None
                elif ap is None:
                    final_ap = None

        # 22/12/2026: hut canh ve dung net but chi
        final_bp = refine_zone_to_pencil_lines(work, final_bp)
        final_ap = refine_zone_to_pencil_lines(work, final_ap)
        self.config["custom_before_poly"] = final_bp
        self.config["custom_after_poly"] = final_ap
        self.config["auto_snap_zones_once"] = False
        self._geom_key = None
        self._geom = None

        if auto_lock:
            self.lock_barrier(w_f, h_f, slots_pts=slots_pts, ev_pts=ev_pts)
        elif prev_locked:
            self.lock_barrier(w_f, h_f, slots_pts=slots_pts, ev_pts=ev_pts)

        self.reset_tracking()
        final_g = self.get_geometry(w_f, h_f, slots_pts=slots_pts, ev_pts=ev_pts)
        return {
            "found_before": bp is not None,
            "found_after": ap is not None,
            "before_poly": final_g["before_poly"] if final_g else None,
            "after_poly": final_g["after_poly"] if final_g else None,
        }

    def set_barrier_line(
        self,
        p1: List[int],
        p2: List[int],
        *,
        flip_side: Optional[bool] = None,
        enabled: Optional[bool] = None,
        force: bool = False,
        slots_pts: Optional[Dict[str, List[List[int]]]] = None,
        ev_pts: Optional[Dict[str, List[List[int]]]] = None,
    ) -> Dict[str, Any]:
        """Chỉ cập nhật lại đường vạch Barie (P1->P2), TUYỆT ĐỐI giữ nguyên 2 ô TRƯỚC / SAU & chiều mũi tên đã xác định."""
        was_locked = self.is_locked()
        if was_locked and not force:
            return dict(self.config)

        lgeo = self.config.get("locked_geometry")
        if isinstance(lgeo, dict):
            if not self.config.get("custom_before_poly") and isinstance(lgeo.get("before_poly"), list) and len(lgeo["before_poly"]) == 4:
                self.config["custom_before_poly"] = [list(pt) for pt in lgeo["before_poly"]]
            if not self.config.get("custom_after_poly") and isinstance(lgeo.get("after_poly"), list) and len(lgeo["after_poly"]) == 4:
                self.config["custom_after_poly"] = [list(pt) for pt in lgeo["after_poly"]]

        old_p1 = self.config.get("p1")
        old_p2 = self.config.get("p2")
        new_p1 = [int(round(p1[0])), int(round(p1[1]))]
        new_p2 = [int(round(p2[0])), int(round(p2[1]))]

        if flip_side is None and isinstance(old_p1, list) and isinstance(old_p2, list) and len(old_p1) >= 2 and len(old_p2) >= 2:
            old_v = np.array([float(old_p2[0]) - float(old_p1[0]), float(old_p2[1]) - float(old_p1[1])], dtype=np.float32)
            new_v = np.array([float(new_p2[0]) - float(new_p1[0]), float(new_p2[1]) - float(new_p1[1])], dtype=np.float32)
            if float(np.dot(old_v, new_v)) < 0.0:
                new_p1, new_p2 = new_p2, new_p1

        self.config["p1"] = new_p1
        self.config["p2"] = new_p2
        self.config["locked_geometry"] = None
        if flip_side is not None:
            self.config["flip_side"] = bool(flip_side)
        if enabled is not None:
            self.config["enabled"] = bool(enabled)
        self._geom_key = None
        self._geom = None

        if was_locked:
            self.lock_barrier(STD_WIDTH, STD_HEIGHT, slots_pts=slots_pts, ev_pts=ev_pts)

        self.reset_tracking()
        return dict(self.config)

    def flip_barrier_direction(self, *, force: bool = False) -> Dict[str, Any]:
        if self.is_locked() and not force:
            return dict(self.config)
        self.config["flip_side"] = not bool(self.config.get("flip_side", False))
        self.config["locked_geometry"] = None
        cb = self.config.get("custom_before_poly")
        ca = self.config.get("custom_after_poly")
        self.config["custom_before_poly"] = ca
        self.config["custom_after_poly"] = cb
        self._geom_key = None
        self._geom = None
        self.reset_tracking()
        return dict(self.config)

    def reset_tracking(self) -> None:
        """Xóa cache theo dõi khi mất cảnh / đổi vạch Barie / ngắt camera."""
        self._ref_corridor_gray = None
        self._last_eval_ts = 0.0
        self._last_detections = []
        for zk in ("BEFORE_BARRIER", "UNDER_BARRIER", "AFTER_BARRIER"):
            self._zone_kf[zk].reset(0.0, 0.5)
            self._zone_hits[zk] = 0
            self._zone_missed[zk] = 99
            self._zone_det[zk] = None
            self._zone_last_seen_ts[zk] = -999.0
        self._car_kf = Kalman1DConstantVelocity(0.0)
        self._car_kf_inited = False
        self._car_kf_last_ts = 0.0
        self._fsm = "IDLE"
        self._passage_done = False
        self._recent_closed_dir = "NONE"
        self._recent_closed_ts = -999.0
        self._obs_entry_base_slots = 0
        self._obs_started_ts = 0.0
        self._obs_empty_since = None
        self._dual_wait_active = False
        self._dual_wait_clear_since = None
        self.gate_state = "CLOSED"
        self.status_code = "IDLE_CLOSED"
        self.status_text = "BARIE DONG - CHO XE"
        self.active_direction = "NONE"
        self.lot_full_denied = False
        self._clear_since_ts = None
        self._opened_at_ts = 0.0
        self._closed_at_ts = -999.0
        self._last_update_ts = 0.0
        self._gate_demand_kf.reset(0.0, 0.5)
        self._arm_closed_ref = None
        self._arm_ref_geom_key = None
        self._arm_closed_kf.reset(1.0, 0.4)
        self._arm_expected_gate = "CLOSED"
        self._arm_expected_changed_ts = -999.0
        self._arm_mismatch_since_ts = None
        self._arm_visual_state = "CALIBRATING"
        self._arm_verified = False
        self._arm_mismatch = False
        self._arm_status_text = "DANG HOC CAN"

    def _build_idle_result(self) -> Dict[str, Any]:
        return {
            "enabled": bool(self.config.get("enabled", True)),
            "locked": self.is_locked(),
            "p1": list(self.config.get("p1", [420, 75])),
            "p2": list(self.config.get("p2", [420, 295])),
            "flip_side": bool(self.config.get("flip_side", False)),
            "gateCommand": self.gate_state,
            "statusCode": self.status_code,
            "statusText": self.status_text,
            "direction": self.active_direction,
            "carZone": "NONE",
            "lotFullDenied": bool(self.lot_full_denied),
            "beforeCount": 0,
            "underCount": 0,
            "afterCount": 0,
            "frontLaneCount": 0,
            "cars": [],
            "beforePoly": [],
            "underPoly": [],
            "afterPoly": [],
            "corridorPoly": [],
            "frontLanePoly": [],
            "skippedByDiffGate": False,
            "kalmanEnabled": True,
            "kalmanDemand": 0.0,
            "armVisualState": self._arm_visual_state,
            "armVerified": bool(self._arm_verified),
            "armMismatch": bool(self._arm_mismatch),
            "armClosedProb": round(float(self._arm_closed_kf.x), 3),
            "armStatusText": self._arm_status_text,
        }

    @staticmethod
    def _compute_board_surface_mask(roi_bgr: np.ndarray, gray: np.ndarray, hsv: np.ndarray) -> np.ndarray:
        """Tách mặt tấm Formex/giấy sa bàn, loại trừ bàn gỗ & đồ thừa ngoài mép."""
        rh, rw = gray.shape[:2]
        sw, sh = max(16, rw // 4), max(16, rh // 4)
        gray_s = cv2.resize(gray, (sw, sh), interpolation=cv2.INTER_NEAREST)
        hsv_s = cv2.resize(hsv, (sw, sh), interpolation=cv2.INTER_NEAREST)
        is_wood_wide = (
            (((hsv_s[:, :, 0] <= 19) | (hsv_s[:, :, 0] >= 160)) & (hsv_s[:, :, 1] >= 40))
            | ((hsv_s[:, :, 0] <= 35) & (hsv_s[:, :, 1] >= 75))
        )
        non_wood_g = gray_s[~is_wood_wide]
        p85 = float(np.percentile(non_wood_g, 85)) if non_wood_g.size >= 40 else float(np.percentile(gray_s, 85))
        surf_thr = max(28.0, p85 * 0.52)
        surf_s = ((gray_s > surf_thr) & (~is_wood_wide)).astype(np.uint8) * 255

        n_c, lbl_c, st_c, _ = cv2.connectedComponentsWithStats(surf_s)
        if n_c <= 1:
            return np.full((rh, rw), 255, dtype=np.uint8)

        min_cc_area = max(35, int(0.04 * sw * sh))
        keep_mask = np.zeros((sh, sw), dtype=np.uint8)
        best_i = 1 + int(np.argmax(st_c[1:, cv2.CC_STAT_AREA]))
        kept_any = False
        for ci in range(1, n_c):
            if int(st_c[ci, cv2.CC_STAT_AREA]) >= min_cc_area or ci == best_i:
                keep_mask[lbl_c == ci] = 255
                kept_any = True
        if not kept_any:
            return np.full((rh, rw), 255, dtype=np.uint8)

        cnts_k, _ = cv2.findContours(keep_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts_k:
            return np.full((rh, rw), 255, dtype=np.uint8)
        all_board_pts = np.vstack(cnts_k).astype(np.int32)
        hull = cv2.convexHull(all_board_pts)
        hull_s = np.zeros((sh, sw), dtype=np.uint8)
        cv2.fillConvexPoly(hull_s, hull, 255)
        hull_s = cv2.erode(
            hull_s,
            cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)),
            borderType=cv2.BORDER_REPLICATE,
        )
        return cv2.resize(hull_s, (rw, rh), interpolation=cv2.INTER_NEAREST)

    @staticmethod
    def _compute_lane_drive_axis(
        p1: np.ndarray,
        p2: np.ndarray,
        n_in: np.ndarray,
        slots_pts: Dict[str, List[List[int]]],
    ) -> Tuple[np.ndarray, Optional[np.ndarray], Optional[float]]:
        """Tính trục di chuyển song song với hàng xe / cạnh trên của các ô đỗ gần Barie nhất,"""
        if not slots_pts:
            return n_in.copy(), None, None

        valid_slots = [np.asarray(v, dtype=np.float32) for v in slots_pts.values() if len(v) == 4]
        if not valid_slots:
            return n_in.copy(), None, None

        bar_mid = 0.5 * (p1 + p2)
        all_centers = np.array([np.mean(s, axis=0) for s in valid_slots], dtype=np.float32)
        slots_center = np.mean(all_centers, axis=0)

        if len(valid_slots) >= 2:
            if len(valid_slots) >= 3:
                ln = cv2.fitLine(all_centers, cv2.DIST_L2, 0, 0.01, 0.01)
                row_vec = np.array([float(ln[0][0]), float(ln[1][0])], dtype=np.float32)
            else:
                row_vec = all_centers[1] - all_centers[0]
            rn = float(np.linalg.norm(row_vec))
            if rn > 1e-4:
                row_vec /= rn
                approx_u = np.array([row_vec[1], -row_vec[0]], dtype=np.float32)
                if float(np.dot(approx_u, bar_mid - slots_center)) < 0.0:
                    approx_u = -approx_u
            else:
                approx_u = np.array([0.0, -1.0], dtype=np.float32)
        else:
            to_lane = bar_mid - slots_center
            to_lane_norm = float(np.linalg.norm(to_lane))
            approx_u = (to_lane / to_lane_norm) if to_lane_norm > 1e-4 else np.array([0.0, -1.0], dtype=np.float32)

        slot_edges: List[Tuple[float, np.ndarray, np.ndarray]] = []
        for s in valid_slots:
            c = np.mean(s, axis=0)
            dist_bar = float(np.linalg.norm(c - bar_mid))
            projs = (s - slots_center) @ approx_u
            top2_idx = np.argsort(projs)[-2:]
            ea, eb = s[top2_idx[0]], s[top2_idx[1]]
            ev = eb - ea
            en = float(np.linalg.norm(ev))
            if en > 15.0:
                eu = ev / en
                if float(np.dot(eu, n_in)) < 0.0:
                    eu = -eu
                slot_edges.append((dist_bar, eu, s))

        if not slot_edges:
            return n_in.copy(), None, None

        slot_edges.sort(key=lambda x: x[0])
        if len(slot_edges) >= 2:
            axis = 0.70 * slot_edges[0][1] + 0.30 * slot_edges[1][1]
        else:
            axis = slot_edges[0][1].copy()
        an = float(np.linalg.norm(axis))
        if an < 1e-4:
            return n_in.copy(), None, None
        axis /= an

        if abs(float(np.dot(axis, n_in))) < 0.65:
            return n_in.copy(), None, None

        drive_dir = axis if float(np.dot(axis, n_in)) >= 0.0 else -axis
        u_lane = np.array([drive_dir[1], -drive_dir[0]], dtype=np.float32)
        if float(np.dot(u_lane, bar_mid - slots_center)) < 0.0:
            u_lane = -u_lane

        all_slot_pts = np.vstack(valid_slots)
        u_slot_ceil = float(np.max(all_slot_pts @ u_lane))
        return drive_dir, u_lane, u_slot_ceil

    def get_geometry(
        self,
        w_frame: int = STD_WIDTH,
        h_frame: int = STD_HEIGHT,
        slots_pts: Optional[Dict[str, List[List[int]]]] = None,
        ev_pts: Optional[Dict[str, List[List[int]]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Tính & lưu cache toàn bộ đa giác 3 vùng (TRƯỚC / DƯỚI / SAU barie) song song xe & không đè ô đỗ."""
        p1_raw = self.config.get("p1")
        p2_raw = self.config.get("p2")
        if not p1_raw or not p2_raw or len(p1_raw) < 2 or len(p2_raw) < 2:
            return None

        p1 = np.array([float(p1_raw[0]), float(p1_raw[1])], dtype=np.float32)
        p2 = np.array([float(p2_raw[0]), float(p2_raw[1])], dtype=np.float32)
        line_vec = p2 - p1
        line_len = float(np.linalg.norm(line_vec))
        if line_len < 20.0:
            return None

        flip = bool(self.config.get("flip_side", False))
        locked = self.is_locked()
        locked_geo = self.config.get("locked_geometry") if locked else None
        locked_geo_key = None
        if isinstance(locked_geo, dict):
            try:
                lp1 = locked_geo.get("p1")
                lp2 = locked_geo.get("p2")
                ldir = locked_geo.get("drive_dir")
                if lp1 and lp2 and ldir and len(lp1) == 2 and len(lp2) == 2 and len(ldir) == 2:
                    locked_geo_key = (
                        round(float(lp1[0]), 2), round(float(lp1[1]), 2),
                        round(float(lp2[0]), 2), round(float(lp2[1]), 2),
                        round(float(ldir[0]), 5), round(float(ldir[1]), 5),
                        round(float(locked_geo.get("before_depth", 210)), 2),
                        round(float(locked_geo.get("after_depth", 210)), 2),
                        round(float(locked_geo.get("under_hw", 45)), 2),
                    )
            except Exception:
                locked_geo_key = None

        before_d = float(self.config.get("before_depth_px", 210))
        after_d = float(self.config.get("after_depth_px", 210))
        under_hw = float(self.config.get("under_half_width_px", 45))

        cust_b = self.config.get("custom_before_poly")
        cust_a = self.config.get("custom_after_poly")
        cust_b_key = tuple(tuple(int(c) for c in pt) for pt in cust_b) if (isinstance(cust_b, list) and len(cust_b) == 4) else None
        cust_a_key = tuple(tuple(int(c) for c in pt) for pt in cust_a) if (isinstance(cust_a, list) and len(cust_a) == 4) else None

        s_dict = slots_pts or {}
        e_dict = ev_pts or {}
        key = (
            w_frame,
            h_frame,
            int(round(p1[0])), int(round(p1[1])),
            int(round(p2[0])), int(round(p2[1])),
            flip, locked, locked_geo_key, cust_b_key, cust_a_key,
            int(round(before_d)), int(round(after_d)), int(round(under_hw)),
            tuple((k, tuple(tuple(int(c) for c in pt) for pt in v)) for k, v in sorted(s_dict.items())),
            tuple((k, tuple(tuple(int(c) for c in pt) for pt in v)) for k, v in sorted(e_dict.items())),
        )
        if self._geom is not None and self._geom_key == key:
            return self._geom

        if locked and locked_geo_key is not None and isinstance(locked_geo, dict):
            p1_eff = np.array([float(locked_geo["p1"][0]), float(locked_geo["p1"][1])], dtype=np.float32)
            p2_eff = np.array([float(locked_geo["p2"][0]), float(locked_geo["p2"][1])], dtype=np.float32)
            eff_vec = p2_eff - p1_eff
            eff_len = float(np.linalg.norm(eff_vec))
            if eff_len < 20.0:
                p1_eff, p2_eff = p1.copy(), p2.copy()
                eff_vec, eff_len = line_vec, line_len
            t_eff = eff_vec / eff_len
            d_raw = np.array([float(locked_geo["drive_dir"][0]), float(locked_geo["drive_dir"][1])], dtype=np.float32)
            dn = float(np.linalg.norm(d_raw))
            drive_dir = (d_raw / dn) if dn > 1e-4 else np.array([t_eff[1], -t_eff[0]], dtype=np.float32)
            before_eff = float(locked_geo.get("before_depth", before_d))
            after_eff = float(locked_geo.get("after_depth", after_d))
            under_hw = float(locked_geo.get("under_hw", under_hw))
        else:
            t_vec = line_vec / line_len
            n_in = np.array([t_vec[1], -t_vec[0]], dtype=np.float32)
            if flip:
                n_in = -n_in

            drive_dir, u_lane, _ = self._compute_lane_drive_axis(p1, p2, n_in, s_dict)

            p1_eff = p1.copy()
            p2_eff = p2.copy()
            if u_lane is not None and s_dict:
                valid_slots = [np.asarray(v, dtype=np.float32) for v in s_dict.values() if len(v) == 4]
                if valid_slots:
                    r_p1 = float(np.dot(p1_eff, drive_dir))
                    r_p2 = float(np.dot(p2_eff, drive_dir))
                    r_min = min(r_p1, r_p2) - before_d - 16.0
                    r_max = max(r_p1, r_p2) + after_d + 16.0
                    near_u = []
                    for s in valid_slots:
                        sr = s @ drive_dir
                        if float(np.max(sr)) >= r_min and float(np.min(sr)) <= r_max:
                            near_u.append(float(np.max(s @ u_lane)))
                    if near_u:
                        u_limit = max(near_u) + 14.0
                        u1 = float(np.dot(p1_eff, u_lane))
                        u2 = float(np.dot(p2_eff, u_lane))
                        du = u2 - u1
                        if abs(du) > 25.0:
                            if u1 < u_limit and u2 > u_limit + 50.0:
                                alpha = (u_limit - u1) / du
                                p1_eff = p1_eff + alpha * (p2_eff - p1_eff)
                            elif u2 < u_limit and u1 > u_limit + 50.0:
                                alpha = (u_limit - u2) / (-du)
                                p2_eff = p2_eff + alpha * (p1_eff - p2_eff)

            eff_vec = p2_eff - p1_eff
            eff_len = float(np.linalg.norm(eff_vec))
            if eff_len < 30.0:
                p1_eff = p1.copy()
                p2_eff = p2.copy()
                eff_vec = line_vec
                eff_len = line_len
            t_eff = eff_vec / eff_len

            def _max_safe_depth(sign_dir: float, req_d: float) -> float:
                d_vec = sign_dir * drive_dir
                max_d = req_d
                margin = 6.0
                for pt in (p1_eff, p2_eff):
                    if d_vec[0] < -1e-4 and float(pt[0]) > margin:
                        max_d = min(max_d, (margin - float(pt[0])) / float(d_vec[0]))
                    elif d_vec[0] > 1e-4 and float(pt[0]) < (w_frame - 1 - margin):
                        max_d = min(max_d, (w_frame - 1 - margin - float(pt[0])) / float(d_vec[0]))
                    if abs(float(d_vec[1])) > 0.15:
                        if d_vec[1] < -1e-4 and float(pt[1]) > margin:
                            max_d = min(max_d, (margin - float(pt[1])) / float(d_vec[1]))
                        elif d_vec[1] > 1e-4 and float(pt[1]) < (h_frame - 1 - margin):
                            max_d = min(max_d, (h_frame - 1 - margin - float(pt[1])) / float(d_vec[1]))
                return max(under_hw + 30.0, min(req_d, float(max_d)))

            before_eff = _max_safe_depth(-1.0, before_d)
            after_eff = _max_safe_depth(+1.0, after_d)

        vis_gap = 4.0

        def _clamp(pt: np.ndarray) -> List[int]:
            return [
                max(0, min(w_frame - 1, int(round(float(pt[0]))))),
                max(0, min(h_frame - 1, int(round(float(pt[1]))))),
            ]

        def _band_poly(d0: float, d1: float) -> List[List[int]]:
            return [
                _clamp(p1_eff + d0 * drive_dir),
                _clamp(p2_eff + d0 * drive_dir),
                _clamp(p2_eff + d1 * drive_dir),
                _clamp(p1_eff + d1 * drive_dir),
            ]

        before_poly = _band_poly(-before_eff, -(under_hw + vis_gap))
        under_poly = _band_poly(-(under_hw - 1.0), (under_hw - 1.0))
        after_poly = _band_poly((under_hw + vis_gap), after_eff)

        p_mid_eff = 0.5 * (p1_eff + p2_eff)

        def _valid_side(poly_pts: Any, sign: float) -> bool:
            if not isinstance(poly_pts, list) or len(poly_pts) != 4:
                return False
            ctr = np.mean(np.asarray(poly_pts, dtype=np.float32), axis=0)
            return float(np.dot(ctr - p_mid_eff, drive_dir)) * sign > 15.0

        has_explicit_zones = False
        locked_bp = locked_geo.get("before_poly") if (locked and isinstance(locked_geo, dict)) else None
        locked_ap = locked_geo.get("after_poly") if (locked and isinstance(locked_geo, dict)) else None
        if isinstance(locked_bp, list) and len(locked_bp) == 4:
            cand_bp = [[int(round(p[0])), int(round(p[1]))] for p in locked_bp]
            if _valid_side(cand_bp, -1.0):
                before_poly = cand_bp
                has_explicit_zones = True
        elif cust_b_key is not None:
            cand_bp = [list(pt) for pt in cust_b_key]
            if _valid_side(cand_bp, -1.0):
                before_poly = cand_bp
                has_explicit_zones = True

        if isinstance(locked_ap, list) and len(locked_ap) == 4:
            cand_ap = [[int(round(p[0])), int(round(p[1]))] for p in locked_ap]
            if _valid_side(cand_ap, +1.0):
                after_poly = cand_ap
                has_explicit_zones = True
        elif cust_a_key is not None:
            cand_ap = [list(pt) for pt in cust_a_key]
            if _valid_side(cand_ap, +1.0):
                after_poly = cand_ap
                has_explicit_zones = True

        bridged_under = self._build_connecting_under_poly(before_poly, after_poly, drive_dir, t_eff)
        if bridged_under is not None:
            under_poly = bridged_under

        if has_explicit_zones:
            corridor_poly = before_poly + under_poly + after_poly
        else:
            corridor_poly = _band_poly(-before_eff, after_eff)
        front_lane_poly = None

        n_t = np.array([t_eff[1], -t_eff[0]], dtype=np.float32)
        if float(np.dot(n_t, drive_dir)) < 0.0:
            n_t = -n_t
        denom_d = max(0.35, float(np.dot(drive_dir, n_t)))

        n_d = np.array([drive_dir[1], -drive_dir[0]], dtype=np.float32)
        if float(np.dot(n_d, t_eff)) < 0.0:
            n_d = -n_d
        denom_s = max(0.35, float(np.dot(t_eff, n_d)))

        before_arr = np.array(before_poly, dtype=np.int32)
        under_arr = np.array(under_poly, dtype=np.int32)
        after_arr = np.array(after_poly, dtype=np.int32)
        corr_arr = np.array(corridor_poly, dtype=np.int32)
        union_pts = np.vstack([corr_arr, before_arr, under_arr, after_arr])
        fl_arr = None

        bx, by, bw, bh = cv2.boundingRect(union_pts)
        rx1 = max(0, bx - 6)
        ry1 = max(0, by - 6)
        rx2 = min(w_frame, bx + bw + 6)
        ry2 = min(h_frame, by + bh + 6)
        rw = max(16, rx2 - rx1)
        rh = max(16, ry2 - ry1)

        corridor_mask_roi = np.zeros((rh, rw), dtype=np.uint8)
        if not has_explicit_zones:
            cv2.fillPoly(corridor_mask_roi, [corr_arr - [rx1, ry1]], 255)
        cv2.fillPoly(corridor_mask_roi, [before_arr - [rx1, ry1]], 255)
        cv2.fillPoly(corridor_mask_roi, [under_arr - [rx1, ry1]], 255)
        cv2.fillPoly(corridor_mask_roi, [after_arr - [rx1, ry1]], 255)

        before_mask_u8 = np.zeros((rh, rw), dtype=np.uint8)
        after_mask_u8 = np.zeros((rh, rw), dtype=np.uint8)
        cv2.fillPoly(before_mask_u8, [before_arr - [rx1, ry1]], 255)
        cv2.fillPoly(after_mask_u8, [after_arr - [rx1, ry1]], 255)
        barrier_zones_u8 = cv2.bitwise_or(before_mask_u8, after_mask_u8)
        cv2.fillPoly(barrier_zones_u8, [under_arr - [rx1, ry1]], 255)

        front_lane_mask_roi = np.zeros((rh, rw), dtype=np.uint8)
        if fl_arr is not None:
            cv2.fillPoly(front_lane_mask_roi, [fl_arr - [rx1, ry1]], 255)

        excl_mask_roi = np.zeros((rh, rw), dtype=np.uint8)
        for pts in s_dict.values():
            if len(pts) >= 4:
                arr = np.round(np.asarray(pts, dtype=np.float32)).astype(np.int32) - [rx1, ry1]
                cv2.fillPoly(excl_mask_roi, [arr], 255)
        if np.any(excl_mask_roi):
            excl_slots_pad = cv2.dilate(excl_mask_roi, cv2.getStructuringElement(cv2.MORPH_RECT, (11, 15)))
        else:
            excl_slots_pad = excl_mask_roi
        for pts in e_dict.values():
            if len(pts) >= 4:
                arr = np.round(np.asarray(pts, dtype=np.float32)).astype(np.int32) - [rx1, ry1]
                cv2.fillPoly(excl_mask_roi, [arr], 255)
                cv2.fillPoly(excl_slots_pad, [arr], 255)

        corridor_active_u8 = cv2.bitwise_and(corridor_mask_roi, cv2.bitwise_not(excl_mask_roi))
        barrier_zones_active_u8 = cv2.bitwise_and(barrier_zones_u8, cv2.bitwise_not(excl_mask_roi))
        before_zone_active_u8 = cv2.bitwise_and(before_mask_u8, cv2.bitwise_not(excl_mask_roi))
        after_zone_active_u8 = cv2.bitwise_and(after_mask_u8, cv2.bitwise_not(excl_mask_roi))
        front_lane_active_u8 = cv2.bitwise_and(front_lane_mask_roi, cv2.bitwise_not(excl_slots_pad))
        active_mask_roi = cv2.bitwise_or(corridor_active_u8, front_lane_active_u8)
        corridor_active_bool = (corridor_active_u8 == 255)
        front_lane_active_bool = (front_lane_active_u8 == 255)
        active_bool = (active_mask_roi == 255)

        ds_w = max(24, rw // 3)
        ds_h = max(24, rh // 3)
        active_ds_bool = (cv2.resize(active_mask_roi, (ds_w, ds_h), interpolation=cv2.INTER_NEAREST) > 0)

        s_span_min = -35.0
        s_span_max = line_len + 35.0
        for z_arr in (before_arr, after_arr):
            if z_arr is not None and len(z_arr) == 4:
                zs = ((z_arr.astype(np.float32) - p1_eff[None, :]) @ n_d) / denom_s
                s_span_min = min(s_span_min, float(np.min(zs)) - 15.0)
                s_span_max = max(s_span_max, float(np.max(zs)) + 15.0)

        self._geom_key = key
        self._geom = {
            "p1": p1_eff,
            "p2": p2_eff,
            "p1_raw": p1,
            "p2_raw": p2,
            "t_vec": t_eff,
            "n_in": drive_dir,
            "drive_dir": drive_dir,
            "n_t": n_t,
            "denom_d": denom_d,
            "n_d": n_d,
            "denom_s": denom_s,
            "line_len": eff_len,
            "s_span_min": s_span_min,
            "s_span_max": s_span_max,
            "before_depth": before_eff,
            "after_depth": after_eff,
            "under_hw": under_hw,
            "before_poly": before_poly,
            "under_poly": under_poly,
            "after_poly": after_poly,
            "before_arr": before_arr,
            "under_arr": under_arr,
            "after_arr": after_arr,
            "corridor_poly": corridor_poly,
            "front_lane_poly": front_lane_poly or [],
            "front_lane_arr": fl_arr,
            "roi_box": (rx1, ry1, rx2, ry2),
            "active_mask_roi": active_mask_roi,
            "barrier_zones_mask_roi": barrier_zones_active_u8,
            "before_zone_mask_roi": before_zone_active_u8,
            "after_zone_mask_roi": after_zone_active_u8,
            "has_explicit_zones": has_explicit_zones,
            "active_bool": active_bool,
            "corridor_active_bool": corridor_active_bool,
            "front_lane_active_bool": front_lane_active_bool,
            "ds_size": (ds_w, ds_h),
            "active_ds_bool": active_ds_bool,
        }
        return self._geom

    @staticmethod
    def _build_connecting_under_poly(
        before_poly: List[List[int]],
        after_poly: List[List[int]],
        drive_dir: np.ndarray,
        t_eff: np.ndarray,
    ) -> Optional[List[List[int]]]:
        """Xây dựng đa giác vùng vàng GIỮA nối liền khít cạnh trong ô TRƯỚC với cạnh trong ô SAU (không khe hở)."""
        if not before_poly or not after_poly or len(before_poly) != 4 or len(after_poly) != 4:
            return None
        b_pts = np.asarray(before_poly, dtype=np.float32)
        a_pts = np.asarray(after_poly, dtype=np.float32)

        b_in_idx = np.argsort(b_pts @ drive_dir)[-2:]
        b_in = b_pts[b_in_idx]
        b_t = b_in @ t_eff
        b_lo, b_hi = (b_in[0], b_in[1]) if b_t[0] <= b_t[1] else (b_in[1], b_in[0])

        a_in_idx = np.argsort(a_pts @ drive_dir)[:2]
        a_in = a_pts[a_in_idx]
        a_t = a_in @ t_eff
        a_lo, a_hi = (a_in[0], a_in[1]) if a_t[0] <= a_t[1] else (a_in[1], a_in[0])

        gap_d = float(np.mean(a_in @ drive_dir) - np.mean(b_in @ drive_dir))
        if gap_d < 6.0:
            return None

        poly = [
            [int(round(float(b_lo[0]))), int(round(float(b_lo[1])))],
            [int(round(float(b_hi[0]))), int(round(float(b_hi[1])))],
            [int(round(float(a_hi[0]))), int(round(float(a_hi[1])))],
            [int(round(float(a_lo[0]))), int(round(float(a_lo[1])))],
        ]
        if cv2.contourArea(np.array(poly, dtype=np.int32)) < 250.0:
            return None
        return poly

    @staticmethod
    def _convex_overlap_area(poly_a: Optional[np.ndarray], poly_b: np.ndarray) -> float:
        if poly_a is None or len(poly_a) < 3 or poly_b is None or len(poly_b) < 3:
            return 0.0
        try:
            a_f = np.asarray(poly_a, dtype=np.float32).reshape(-1, 2)
            b_f = np.asarray(poly_b, dtype=np.float32).reshape(-1, 2)
            area, _ = cv2.intersectConvexConvex(a_f, b_f)
            return float(area) if area > 0.0 else 0.0
        except Exception:
            return 0.0

    @staticmethod
    def classify_box_zone(
        centroid: Tuple[float, float],
        box_pts: np.ndarray,
        geom: Dict[str, Any],
    ) -> Tuple[str, float]:
        """Phân loại vị trí xe chính xác tuyệt đối theo 3 đa giác nối liền + hành lang phía trước."""
        p1 = geom["p1"]
        n_t = geom.get("n_t", geom["n_in"])
        denom_d = float(geom.get("denom_d", 1.0))
        n_d = geom.get("n_d", geom["t_vec"])
        denom_s = float(geom.get("denom_s", 1.0))
        line_len = geom["line_len"]
        under_hw = geom["under_hw"]
        before_d = geom["before_depth"]
        after_d = geom["after_depth"]

        ctr = np.array([float(centroid[0]), float(centroid[1])], dtype=np.float32)
        s_ctr = float(np.dot(ctr - p1, n_d)) / denom_s
        d_ctr = float(np.dot(ctr - p1, n_t)) / denom_d

        box_f = np.asarray(box_pts, dtype=np.float32).reshape(-1, 2)
        box_area = max(1.0, float(cv2.contourArea(box_f)))
        pts_all = np.vstack([ctr[None, :], box_f])
        rel = pts_all - p1[None, :]
        s_vals = (rel @ n_d) / denom_s
        d_vals = (rel @ n_t) / denom_d
        d_min = float(np.min(d_vals))
        d_max = float(np.max(d_vals))

        s_lo = float(geom.get("s_span_min", -35.0))
        s_hi = float(geom.get("s_span_max", line_len + 35.0))
        in_bar_span = (s_lo <= s_ctr <= s_hi) or (
            float(np.max(s_vals)) >= (s_lo + 15.0) and float(np.min(s_vals)) <= (s_hi - 15.0)
        )

        u_arr = geom.get("under_arr")
        b_arr = geom.get("before_arr")
        a_arr = geom.get("after_arr")
        u_dist = cv2.pointPolygonTest(u_arr, (float(centroid[0]), float(centroid[1])), True) if (u_arr is not None and len(u_arr) >= 4) else -9999.0
        b_dist = cv2.pointPolygonTest(b_arr, (float(centroid[0]), float(centroid[1])), True) if (b_arr is not None and len(b_arr) == 4) else -9999.0
        a_dist = cv2.pointPolygonTest(a_arr, (float(centroid[0]), float(centroid[1])), True) if (a_arr is not None and len(a_arr) == 4) else -9999.0
        u_ov = (BarrierAutoController._convex_overlap_area(u_arr, box_f) / box_area) if (u_arr is not None and len(u_arr) >= 4) else 0.0
        b_ov = BarrierAutoController._convex_overlap_area(b_arr, box_f) / box_area
        a_ov = BarrierAutoController._convex_overlap_area(a_arr, box_f) / box_area

        if u_arr is not None and len(u_arr) >= 4:
            if u_dist >= -2.0 and max(b_ov, a_ov) < 0.72:
                return "UNDER_BARRIER", d_ctr
            if u_ov >= 0.30 and (u_ov * box_area) >= 320.0:
                return "UNDER_BARRIER", d_ctr
            if b_ov >= 0.12 and a_ov >= 0.12:
                return "UNDER_BARRIER", d_ctr
        if in_bar_span and d_min <= -14.0 and d_max >= 14.0:
            return "UNDER_BARRIER", d_ctr

        if b_dist >= -14.0 or a_dist >= -14.0 or b_ov >= 0.14 or a_ov >= 0.14:
            if (b_ov > a_ov + 0.02) or (abs(b_ov - a_ov) <= 0.02 and b_dist >= a_dist):
                return "BEFORE_BARRIER", d_ctr
            return "AFTER_BARRIER", d_ctr

        if (s_lo <= s_ctr <= s_hi) and (-(before_d + 40.0) <= d_ctr <= (after_d + 40.0)):
            if d_ctr < -under_hw:
                return "BEFORE_BARRIER", d_ctr
            return "AFTER_BARRIER", d_ctr

        if in_bar_span and (d_min <= after_d - 20.0) and (d_min > under_hw) and (d_ctr <= after_d + 95.0):
            return "AFTER_BARRIER", d_ctr

        return "OUTSIDE", d_ctr

    @staticmethod
    def _measure_mask_rect(
        mask_u8: np.ndarray,
        sx_r: float,
        sy_r: float,
    ) -> Optional[Tuple[float, float, float, float, float, np.ndarray]]:
        """Đo kích thước chuẩn 1080p (short, long, solidity, area, aspect, contour) của vùng lớn nhất trong mask."""
        cs, _ = cv2.findContours(mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cs:
            return None
        c_main = max(cs, key=cv2.contourArea)
        area_s = float(cv2.contourArea(c_main))
        area = area_s * sx_r * sy_r
        if area < 400.0:
            return None
        rect_s = cv2.minAreaRect(c_main)
        box_s = cv2.boxPoints(rect_s)
        box_g = np.column_stack([box_s[:, 0] * sx_r, box_s[:, 1] * sy_r]).astype(np.float32)
        d01 = float(np.linalg.norm(box_g[1] - box_g[0]))
        d12 = float(np.linalg.norm(box_g[2] - box_g[1]))
        short_s = min(d01, d12)
        long_s = max(d01, d12)
        solidity = area / (short_s * long_s + 1e-5)
        aspect = long_s / (short_s + 1e-5)
        return short_s, long_s, solidity, area, aspect, c_main

    @staticmethod
    def _lane_aligned_box_pts(
        contour: np.ndarray,
        sx_r: float,
        sy_r: float,
        rx1: int,
        ry1: int,
        drive_dir: np.ndarray,
    ) -> Tuple[np.ndarray, float, float, Tuple[float, float]]:
        """Tính hộp chữ nhật ôm khít contour theo đúng trục làn xe (chống nổ hình thoi xoay 45° khi dính vật cản)."""
        pts = contour.reshape(-1, 2).astype(np.float32)
        gx = pts[:, 0] * sx_r + float(rx1)
        gy = pts[:, 1] * sy_r + float(ry1)
        g_pts = np.column_stack([gx, gy])
        u = np.asarray(drive_dir, dtype=np.float32).reshape(2)
        u_n = float(np.linalg.norm(u))
        u = (u / u_n) if u_n > 1e-5 else np.array([1.0, 0.0], dtype=np.float32)
        v = np.array([-u[1], u[0]], dtype=np.float32)
        u_proj = g_pts @ u
        v_proj = g_pts @ v
        u_lo, u_hi = float(np.min(u_proj)), float(np.max(u_proj))
        v_lo, v_hi = float(np.min(v_proj)), float(np.max(v_proj))
        corners = np.array([
            u_lo * u + v_lo * v,
            u_hi * u + v_lo * v,
            u_hi * u + v_hi * v,
            u_lo * u + v_hi * v,
        ], dtype=np.float32)
        du = max(1.0, u_hi - u_lo)
        dv = max(1.0, v_hi - v_lo)
        ctr = 0.5 * (u_lo + u_hi) * u + 0.5 * (v_lo + v_hi) * v
        return corners, min(du, dv), max(du, dv), (float(ctr[0]), float(ctr[1]))

    @classmethod
    def _prune_thin_protrusions(
        cls,
        fg_u8: np.ndarray,
        sx_r: float,
        sy_r: float,
        drive_dir: np.ndarray,
    ) -> Tuple[np.ndarray, bool]:
        """Cắt bỏ phần cần barie dựng dọc / vật cản mảnh dính vào thân xe bằng Distance Transform mở đĩa thích nghi."""
        n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(fg_u8, connectivity=8)
        if n_cc <= 1:
            return fg_u8, False

        h_fg, w_fg = fg_u8.shape[:2]
        scale_min = max(0.5, min(float(sx_r), float(sy_r)))
        area_scale = float(sx_r * sy_r)
        out = np.zeros_like(fg_u8)
        did_prune_any = False

        u_dir = np.asarray(drive_dir, dtype=np.float32).reshape(2)
        u_n = float(np.linalg.norm(u_dir))
        u_dir = (u_dir / u_n) if u_n > 1e-5 else np.array([1.0, 0.0], dtype=np.float32)
        v_dir = np.array([-u_dir[1], u_dir[0]], dtype=np.float32)

        for cc_i in range(1, n_cc):
            area_s = int(stats[cc_i, cv2.CC_STAT_AREA])
            area_1080 = float(area_s) * area_scale
            if area_1080 < 500.0:
                continue

            x0 = int(stats[cc_i, cv2.CC_STAT_LEFT])
            y0 = int(stats[cc_i, cv2.CC_STAT_TOP])
            cw = int(stats[cc_i, cv2.CC_STAT_WIDTH])
            ch = int(stats[cc_i, cv2.CC_STAT_HEIGHT])
            pad = 2
            x1 = max(0, x0 - pad)
            y1 = max(0, y0 - pad)
            x2 = min(w_fg, x0 + cw + pad)
            y2 = min(h_fg, y0 + ch + pad)
            sub = ((labels[y1:y2, x1:x2] == cc_i).astype(np.uint8)) * 255

            m0 = cls._measure_mask_rect(sub, sx_r, sy_r)
            if m0 is None:
                continue
            ss0, ls0, sol0, a0, asp0, _ = m0

            dt = cv2.distanceTransform(sub, cv2.DIST_L2, 5)
            max_r_1080 = float(np.max(dt)) * scale_min
            if max_r_1080 < 10.5 or (asp0 > 3.15 and max_r_1080 < 26.0):
                did_prune_any = True
                continue

            if sol0 >= 0.66 and ss0 <= 118.0 and ls0 <= 230.0 and a0 <= 36000.0:
                out[y1:y2, x1:x2] = cv2.bitwise_or(out[y1:y2, x1:x2], sub)
                continue

            best_mask = None
            best_score = -1e9
            for r_1080 in (16.0, 17.5, 19.5, 22.0, 25.0):
                r_s = r_1080 / scale_min
                if r_s >= float(np.max(dt)) - 0.5:
                    continue
                core = (dt >= r_s).astype(np.uint8) * 255
                if not np.any(core):
                    continue
                k_sz = max(3, int(round(2.0 * r_s)) | 1)
                k_ell = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_sz, k_sz))
                opened = cv2.bitwise_and(cv2.dilate(core, k_ell), sub)
                n_o, lbl_o, st_o, _ = cv2.connectedComponentsWithStats(opened, connectivity=8)
                if n_o <= 1:
                    continue
                main_o = 1 + int(np.argmax(st_o[1:, cv2.CC_STAT_AREA]))
                cand_m = ((lbl_o == main_o).astype(np.uint8)) * 255
                m1 = cls._measure_mask_rect(cand_m, sx_r, sy_r)
                if m1 is None:
                    continue
                ss1, ls1, sol1, a1, asp1, _ = m1
                if a1 < 4800.0:
                    continue
                if ss1 <= 116.0 and ls1 <= 225.0 and sol1 >= 0.56 and a1 >= 5200.0:
                    best_mask = cand_m
                    break
                sc1 = (
                    sol1 * 100.0
                    - max(0.0, ss1 - 118.0) * 1.4
                    - max(0.0, ls1 - 230.0) * 0.6
                    + min(a1, 18000.0) / 1200.0
                )
                if sc1 > best_score:
                    best_score = sc1
                    best_mask = cand_m

            if best_mask is not None:
                ys_b, xs_b = np.nonzero(best_mask)
                if xs_b.size >= 16:
                    gx_b = xs_b.astype(np.float32) * float(sx_r)
                    gy_b = ys_b.astype(np.float32) * float(sy_r)
                    v_b = gx_b * float(v_dir[0]) + gy_b * float(v_dir[1])
                    v_lo = float(np.percentile(v_b, 2)) - 8.0
                    v_hi = float(np.percentile(v_b, 98)) + 8.0
                    ys_s, xs_s = np.nonzero(sub)
                    v_s = xs_s.astype(np.float32) * float(sx_r) * float(v_dir[0]) + ys_s.astype(np.float32) * float(sy_r) * float(v_dir[1])
                    in_band = (v_s >= v_lo) & (v_s <= v_hi)
                    band_m = np.zeros_like(sub)
                    band_m[ys_s[in_band], xs_s[in_band]] = 255
                    n_r, lbl_r, _, _ = cv2.connectedComponentsWithStats(band_m, connectivity=8)
                    touch_lbls = set(np.unique(lbl_r[best_mask > 0]).tolist()) - {0}
                    if touch_lbls:
                        restored = np.isin(lbl_r, list(touch_lbls)).astype(np.uint8) * 255
                        m_rest = cls._measure_mask_rect(restored, sx_r, sy_r)
                        if m_rest is not None and m_rest[0] <= 118.0 and m_rest[1] <= 230.0 and m_rest[2] >= 0.56:
                            best_mask = restored
                out[y1:y2, x1:x2] = cv2.bitwise_or(out[y1:y2, x1:x2], best_mask)
                did_prune_any = True
            else:
                out[y1:y2, x1:x2] = cv2.bitwise_or(out[y1:y2, x1:x2], sub)

        return out, did_prune_any

    @staticmethod
    def _bridge_split_contours(
        cnts: List[np.ndarray],
        sx_r: float,
        sy_r: float,
        area_scale: float,
        hsv: np.ndarray,
        grad: np.ndarray,
        chroma_diff: np.ndarray,
    ) -> List[np.ndarray]:
        """Nối lại 2 mảnh thân xe bị cần barie sáng màu (trắng/bạc) cắt đôi TRƯỚC cổng lọc diện tích & ONNX."""
        if len(cnts) < 2:
            return list(cnts)

        h_r, w_r = grad.shape[:2]
        metas: List[Dict[str, Any]] = []
        for idx, c in enumerate(cnts):
            area = float(cv2.contourArea(c)) * area_scale
            if area < 750.0:
                continue
            bx, by, bw, bh = cv2.boundingRect(c)
            bx2, by2 = min(w_r, bx + bw), min(h_r, by + bh)
            pg = grad[by:by2, bx:bx2]
            phsv = hsv[by:by2, bx:bx2]
            pch = chroma_diff[by:by2, bx:bx2]
            if pg.size == 0:
                continue
            is_flat_neutral = (
                float(np.mean(pg)) < 7.5
                and float(np.mean(phsv[:, :, 1])) < 28.0
                and float(np.mean(pch)) < 11.0
            )
            rect_s = cv2.minAreaRect(c)
            box_s = cv2.boxPoints(rect_s)
            box_g = np.column_stack([box_s[:, 0] * sx_r, box_s[:, 1] * sy_r]).astype(np.float32)
            d01 = float(np.linalg.norm(box_g[1] - box_g[0]))
            d12 = float(np.linalg.norm(box_g[2] - box_g[1]))
            ss, ls = min(d01, d12), max(d01, d12)
            metas.append({
                "idx": idx,
                "c": c,
                "area": area,
                "x1": bx * sx_r,
                "y1": by * sy_r,
                "x2": (bx + bw) * sx_r,
                "y2": (by + bh) * sy_r,
                "ss": ss,
                "ls": ls,
                "asp": ls / (ss + 1e-5),
                "flat": is_flat_neutral,
            })

        if len(metas) < 2:
            return list(cnts)

        parent = list(range(len(metas)))

        def _find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(len(metas)):
            mi = metas[i]
            if mi["flat"] or mi["asp"] > 2.95:
                continue
            for j in range(i + 1, len(metas)):
                mj = metas[j]
                if mj["flat"] or mj["asp"] > 2.95:
                    continue
                if mi["area"] >= 10000.0 and mi["ls"] >= 150.0 and mj["area"] >= 10000.0 and mj["ls"] >= 150.0:
                    continue
                gap_x = max(0.0, max(mi["x1"] - mj["x2"], mj["x1"] - mi["x2"]))
                gap_y = max(0.0, max(mi["y1"] - mj["y2"], mj["y1"] - mi["y2"]))
                ov_y = max(0.0, min(mi["y2"], mj["y2"]) - max(mi["y1"], mj["y1"])) / max(1.0, min(mi["y2"] - mi["y1"], mj["y2"] - mj["y1"]))
                ov_x = max(0.0, min(mi["x2"], mj["x2"]) - max(mi["x1"], mj["x1"])) / max(1.0, min(mi["x2"] - mi["x1"], mj["x2"] - mj["x1"]))
                if not ((gap_x <= 70.0 and ov_y >= 0.40) or (gap_y <= 52.0 and ov_x >= 0.45)):
                    continue
                hull = cv2.convexHull(np.vstack([mi["c"], mj["c"]]))
                h_area = float(cv2.contourArea(hull)) * area_scale
                r_h = cv2.minAreaRect(hull)
                b_h = cv2.boxPoints(r_h)
                bg_h = np.column_stack([b_h[:, 0] * sx_r, b_h[:, 1] * sy_r]).astype(np.float32)
                dh01 = float(np.linalg.norm(bg_h[1] - bg_h[0]))
                dh12 = float(np.linalg.norm(bg_h[2] - bg_h[1]))
                hs, hl = min(dh01, dh12), max(dh01, dh12)
                h_sol = (mi["area"] + mj["area"]) / (hs * hl + 1e-5)
                if hs <= 134.0 and hl <= 265.0 and h_area <= 34000.0 and h_sol >= 0.36:
                    ri, rj = _find(i), _find(j)
                    if ri != rj:
                        parent[rj] = ri

        groups: Dict[int, List[np.ndarray]] = {}
        used_orig = set()
        for idx_m, m in enumerate(metas):
            root = _find(idx_m)
            groups.setdefault(root, []).append(m["c"])
            used_orig.add(m["idx"])

        out_cnts: List[np.ndarray] = []
        for grp in groups.values():
            if len(grp) == 1:
                out_cnts.append(grp[0])
            else:
                out_cnts.append(cv2.convexHull(np.vstack(grp)))
        for idx_c, c in enumerate(cnts):
            if idx_c not in used_orig:
                out_cnts.append(c)
        return out_cnts

    def _detect_free_space_cars(
        self,
        frame: np.ndarray,
        geom: Dict[str, Any],
        cable_mask: Optional[np.ndarray],
        now: float,
        *,
        force_full: bool = False,
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Phát hiện tất cả xe mô hình trong hành lang Barie (có Reducto Diff Gate + xác thực ONNX)."""
        h_f, w_f = frame.shape[:2]
        rx1, ry1, rx2, ry2 = geom["roi_box"]
        roi_bgr = frame[ry1:ry2, rx1:rx2]
        rh, rw = roi_bgr.shape[:2]
        active_bool = geom["active_bool"]
        if rh < 16 or rw < 16 or not np.any(active_bool):
            return [], True

        ds_w, ds_h = geom["ds_size"]
        active_ds_bool = geom["active_ds_bool"]
        ds_gray = cv2.cvtColor(cv2.resize(roi_bgr, (ds_w, ds_h), interpolation=cv2.INTER_LINEAR), cv2.COLOR_BGR2GRAY)

        has_active_zone_state = (
            self._fsm != "IDLE"
            or any(self._zone_hits[z] > 0 or self._zone_missed[z] <= 4 for z in ("BEFORE_BARRIER", "UNDER_BARRIER", "AFTER_BARRIER"))
        )
        can_skip = (
            (not force_full)
            and (self._ref_corridor_gray is not None)
            and (self._ref_corridor_gray.shape == ds_gray.shape)
            and (not has_active_zone_state)
            and (self.gate_state == "CLOSED")
            and ((now - self._last_eval_ts) < self.periodic_refresh_sec)
        )
        if can_skip and np.any(active_ds_bool):
            diff_ds = cv2.absdiff(ds_gray, self._ref_corridor_gray)
            d_vals = diff_ds[active_ds_bool]
            changed_ratio = float(np.mean(d_vals > 18))
            mean_diff = float(np.mean(d_vals))
            if changed_ratio < 0.012 and mean_diff < 3.8:
                return list(self._last_detections), True

        ws_r = max(24, rw // 2)
        hs_r = max(24, rh // 2)
        sx_r = rw / float(ws_r)
        sy_r = rh / float(hs_r)
        area_scale = sx_r * sy_r

        roi_s = cv2.resize(roi_bgr, (ws_r, hs_r), interpolation=cv2.INTER_LINEAR)
        active_s = cv2.resize(geom["active_mask_roi"], (ws_r, hs_r), interpolation=cv2.INTER_NEAREST) > 0
        bz_raw = geom.get("barrier_zones_mask_roi")
        barrier_zones_s = (
            cv2.resize(bz_raw, (ws_r, hs_r), interpolation=cv2.INTER_NEAREST) > 0
            if bz_raw is not None
            else active_s
        )

        gray = cv2.GaussianBlur(cv2.cvtColor(roi_s, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        hsv = cv2.cvtColor(roi_s, cv2.COLOR_BGR2HSV)
        lab = cv2.cvtColor(roi_s, cv2.COLOR_BGR2LAB)

        is_wood = (
            ((hsv[:, :, 0] <= 12) | (hsv[:, :, 0] >= 168))
            & (hsv[:, :, 1] >= 55)
            & (hsv[:, :, 2] < 135)
        )
        board_mask_s = self._compute_board_surface_mask(roi_s, gray, hsv)
        if geom.get("has_explicit_zones", False):
            effective_active = (active_s & (board_mask_s == 255)) | barrier_zones_s
        else:
            effective_active = active_s & (board_mask_s == 255)
        if int(np.count_nonzero(effective_active)) < 40:
            effective_active = active_s

        valid_zone = effective_active & (~is_wood)
        if cable_mask is not None and cable_mask.shape[:2] == (h_f, w_f):
            cab_s = cv2.resize(cable_mask[ry1:ry2, rx1:rx2], (ws_r, hs_r), interpolation=cv2.INTER_NEAREST)
            valid_zone = valid_zone & (cab_s == 0)

        grad = np.zeros((hs_r, ws_r), dtype=np.uint8)
        if hs_r > 2 and ws_r > 2:
            grad[1:-1, 1:-1] = cv2.add(
                cv2.absdiff(gray[1:-1, 2:], gray[1:-1, :-2]),
                cv2.absdiff(gray[2:, 1:-1], gray[:-2, 1:-1]),
            )

        zone_gray = gray[valid_zone]
        if zone_gray.size < 40:
            self._ref_corridor_gray = ds_gray
            self._last_eval_ts = now
            self._last_detections = []
            return [], False

        bg_p75, bg_bright = [float(v) for v in np.percentile(zone_gray, (75, 84))]
        bg_mask = valid_zone & (gray >= bg_p75)
        if int(np.count_nonzero(bg_mask)) >= 25:
            bg_a = int(np.median(lab[:, :, 1][bg_mask]))
            bg_b = int(np.median(lab[:, :, 2][bg_mask]))
            bg_s = int(np.median(hsv[:, :, 1][bg_mask]))
        else:
            bg_a = int(np.median(lab[:, :, 1][valid_zone]))
            bg_b = int(np.median(lab[:, :, 2][valid_zone]))
            bg_s = int(np.median(hsv[:, :, 1][valid_zone]))

        bg_cap = int(round(min(245.0, max(bg_bright + 18.0, bg_p75 + 24.0))))
        gray_for_bg = np.minimum(gray, bg_cap)

        ez_mask_s = None
        if rx1 < 295 and ry1 < 115:
            ex_e = max(0, min(ws_r, int(round((295 - rx1) / sx_r))))
            ey_e = max(0, min(hs_r, int(round((115 - ry1) / sy_r))))
            if ex_e > 0 and ey_e > 0:
                ez_bg_s = cv2.GaussianBlur(gray[:ey_e, :ex_e], (9, 9), 0)
                ez_core = (
                    (gray[:ey_e, :ex_e] >= 242)
                    & (hsv[:ey_e, :ex_e, 1] < 30)
                    & ((gray[:ey_e, :ex_e].astype(np.int16) - ez_bg_s.astype(np.int16)) > 16)
                ).astype(np.uint8) * 255
                if np.any(ez_core):
                    ez_dil = cv2.dilate(ez_core, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
                    ez_mask_s = ez_dil > 0
                    gray_for_bg[:ey_e, :ex_e][ez_mask_s] = int(round(bg_bright))

        bg_w = max(16, ws_r // 2)
        bg_h = max(16, hs_r // 2)
        g_small = cv2.resize(gray_for_bg, (bg_w, bg_h), interpolation=cv2.INTER_AREA)
        bg_small = cv2.morphologyEx(g_small, cv2.MORPH_CLOSE, self._k_bg_close)
        bg_small = cv2.GaussianBlur(bg_small, (7, 7), 0)
        local_bg = cv2.resize(bg_small, (ws_r, hs_r), interpolation=cv2.INTER_LINEAR).astype(np.float32)
        floor_bg = float(bg_p75) * 0.86
        local_bg = np.where(barrier_zones_s, np.maximum(local_bg, floor_bg), local_bg)
        gray_f = gray.astype(np.float32)
        local_drop = local_bg - gray_f

        chroma_diff = cv2.add(
            cv2.absdiff(lab[:, :, 1], bg_a),
            cv2.absdiff(lab[:, :, 2], bg_b),
        )
        lum_scale = float(np.clip(bg_bright / 150.0, 0.40, 1.0))
        dark_drop = max(18.0, 32.0 * lum_scale)
        shadow_drop = max(28.0, 48.0 * lum_scale)
        chroma_thr = max(14, int(round(22.0 * lum_scale)))
        sat_thr = max(54, int(round(88.0 * lum_scale)))
        val_thr = max(26, int(round(52.0 * lum_scale)))
        grad_thr = max(9, int(round(15.0 * lum_scale)))

        is_soft_shadow = (
            (local_drop <= shadow_drop)
            & (chroma_diff <= max(9, int(round(12.0 * lum_scale))))
            & (hsv[:, :, 1] < bg_s + 22)
            & (grad < grad_thr)
        )

        fg = (
            (local_drop > dark_drop)
            | ((hsv[:, :, 1] > sat_thr) & (hsv[:, :, 2] > val_thr))
            | (chroma_diff > chroma_thr)
            | ((local_drop > max(10.0, 16.0 * lum_scale)) & (grad > grad_thr))
        ) & (~is_soft_shadow) & valid_zone

        if ez_mask_s is not None:
            ey_e, ex_e = ez_mask_s.shape[:2]
            fg[:ey_e, :ex_e] = fg[:ey_e, :ex_e] & (~ez_mask_s)

        fg_u8 = cv2.morphologyEx(fg.astype(np.uint8) * 255, cv2.MORPH_OPEN, self._k_open)
        fg_u8 = cv2.morphologyEx(fg_u8, cv2.MORPH_CLOSE, self._k_close)

        drive_dir = geom.get("drive_dir", geom.get("n_in", np.array([1.0, 0.0], dtype=np.float32)))
        clean_fg_u8, did_prune_obstacles = self._prune_thin_protrusions(fg_u8, sx_r, sy_r, drive_dir)
        cnts_raw, _ = cv2.findContours(clean_fg_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cnts = self._bridge_split_contours(cnts_raw, sx_r, sy_r, area_scale, hsv, grad, chroma_diff)

        raw_cands: List[Dict[str, Any]] = []
        patches_for_onnx: List[np.ndarray] = []
        onnx_gain = float(np.clip(145.0 / max(bg_bright, 35.0), 1.0, 2.3)) if bg_bright < 125.0 else 1.0
        ycrcb_roi = None

        for c in cnts:
            area_s = float(cv2.contourArea(c))
            area = area_s * area_scale
            if area < 5000.0 or area > 40000.0:
                continue

            rect_s = cv2.minAreaRect(c)
            box_s = cv2.boxPoints(rect_s)
            box_glob = np.column_stack([box_s[:, 0] * sx_r + rx1, box_s[:, 1] * sy_r + ry1]).astype(np.float32)
            d01 = float(np.linalg.norm(box_glob[1] - box_glob[0]))
            d12 = float(np.linalg.norm(box_glob[2] - box_glob[1]))
            short_s = min(d01, d12)
            long_s = max(d01, d12)
            ctr_glob = (float(rect_s[0][0] * sx_r + rx1), float(rect_s[0][1] * sy_r + ry1))

            if did_prune_obstacles or (long_s / (short_s + 1e-5)) < 1.65:
                long_edge = (box_glob[1] - box_glob[0]) if d01 >= d12 else (box_glob[2] - box_glob[1])
                long_edge_n = float(np.linalg.norm(long_edge))
                u_dn = float(np.linalg.norm(drive_dir))
                if long_edge_n > 1e-4 and u_dn > 1e-4:
                    cos_lane = abs(float(np.dot(long_edge / long_edge_n, drive_dir / u_dn)))
                    if 0.38 <= cos_lane <= 0.89:
                        l_box, l_ss, l_ls, l_ctr = self._lane_aligned_box_pts(c, sx_r, sy_r, rx1, ry1, drive_dir)
                        if l_ss <= short_s * 1.28 and l_ls <= long_s * 1.20:
                            box_glob = l_box
                            short_s = l_ss
                            long_s = l_ls
                            ctr_glob = l_ctr

            if short_s < 46.0 or short_s > 190.0 or long_s < 90.0 or long_s > 315.0:
                continue
            aspect = long_s / (short_s + 1e-5)
            solidity = area / (short_s * long_s + 1e-5)
            if aspect > 3.15 or solidity < 0.45:
                continue

            bx_s, by_s, bw_s, bh_s = cv2.boundingRect(c)
            gx1 = max(0, int(round(rx1 + bx_s * sx_r)))
            gy1 = max(0, int(round(ry1 + by_s * sy_r)))
            gx2 = min(w_f, int(round(rx1 + (bx_s + bw_s) * sx_r)))
            gy2 = min(h_f, int(round(ry1 + (by_s + bh_s) * sy_r)))
            bw = max(1, gx2 - gx1)
            bh = max(1, gy2 - gy1)

            if ycrcb_roi is None:
                ycrcb_roi = cv2.cvtColor(roi_s, cv2.COLOR_BGR2YCrCb)
            patch_ycc = ycrcb_roi[by_s:by_s + bh_s, bx_s:bx_s + bw_s]
            patch_hsv = hsv[by_s:by_s + bh_s, bx_s:bx_s + bw_s]
            patch_g = grad[by_s:by_s + bh_s, bx_s:bx_s + bw_s]
            patch_ch = chroma_diff[by_s:by_s + bh_s, bx_s:bx_s + bw_s]

            mean_grad = float(np.mean(patch_g))
            mean_sat = float(np.mean(patch_hsv[:, :, 1]))
            mean_chroma = float(np.mean(patch_ch))
            if mean_grad < 6.5 and mean_sat < 26.0 and mean_chroma < 10.0:
                continue

            is_gold_car_px = (patch_hsv[:, :, 0] >= 18) & (patch_hsv[:, :, 0] <= 35) & (patch_hsv[:, :, 1] > 115)
            skin_px = (
                (patch_ycc[:, :, 1] >= 132) & (patch_ycc[:, :, 1] <= 178)
                & (patch_ycc[:, :, 2] >= 76) & (patch_ycc[:, :, 2] <= 130)
                & (~is_gold_car_px)
            )
            skin_ratio = float(np.mean(skin_px))
            low_texture = float(np.mean(patch_g < max(9, grad_thr)))
            if skin_ratio > 0.46 and low_texture > 0.56:
                continue

            zone, s_dist = self.classify_box_zone(ctr_glob, box_glob, geom)
            if zone == "OUTSIDE":
                continue

            touches_side = (gx1 <= 4 or gx2 >= w_f - 4 or gy2 >= h_f - 4)
            touches_top = (gy1 <= 4)
            in_core_barrier = zone in ("BEFORE_BARRIER", "UNDER_BARRIER", "AFTER_BARRIER")
            if not in_core_barrier:
                if touches_side or touches_top or area < 6200.0 or area > 36000.0 or short_s < 52.0 or long_s < 105.0 or solidity < 0.50:
                    continue
            if touches_side and (
                (long_s > 235.0 or area > 25000.0 or solidity < 0.52)
                or (skin_ratio > 0.28)
            ):
                continue
            if touches_top and (
                area > 30000.0
                or long_s > 280.0
                or solidity < 0.52
                or (skin_ratio > 0.28 and low_texture > 0.45)
            ):
                continue

            pad = max(12, int(round(0.20 * max(bw, bh))))
            px1 = max(0, gx1 - pad)
            py1 = max(0, gy1 - pad)
            px2 = min(w_f, gx2 + pad)
            py2 = min(h_f, gy2 + pad)
            patch_bgr = frame[py1:py2, px1:px2]
            if onnx_gain > 1.02 and patch_bgr.size > 0:
                patch_bgr = np.clip(patch_bgr.astype(np.float32) * onnx_gain, 0, 255).astype(np.uint8)

            idx_orig = len(patches_for_onnx)
            patches_for_onnx.append(patch_bgr)
            idx_rot = -1
            idx_deskew = -1
            if (in_core_barrier or bw > int(bh * 1.15)) and patch_bgr.size > 0:
                idx_rot = len(patches_for_onnx)
                patches_for_onnx.append(cv2.rotate(patch_bgr, cv2.ROTATE_90_CLOCKWISE))
            if in_core_barrier and patch_bgr.size > 0 and patch_bgr.shape[0] >= 16 and patch_bgr.shape[1] >= 16:
                ang = float(rect_s[2])
                ang_mod = abs(ang % 90.0)
                if 15.0 <= ang_mod <= 75.0:
                    ph_p, pw_p = patch_bgr.shape[:2]
                    rmat = cv2.getRotationMatrix2D((pw_p * 0.5, ph_p * 0.5), ang, 1.0)
                    deskewed = cv2.warpAffine(patch_bgr, rmat, (pw_p, ph_p), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                    idx_deskew = len(patches_for_onnx)
                    patches_for_onnx.append(deskewed)

            raw_cands.append({
                "centroid": ctr_glob,
                "bbox": (gx1, gy1, gx2, gy2),
                "box_pts": np.round(box_glob).astype(int).tolist(),
                "zone": zone,
                "signed_dist": s_dist,
                "area": area,
                "skin_ratio": skin_ratio,
                "low_texture": low_texture,
                "touches_top": touches_top,
                "_idx_orig": idx_orig,
                "_idx_rot": idx_rot,
                "_idx_deskew": idx_deskew,
            })

        verified: List[Dict[str, Any]] = []
        if raw_cands:
            if self.car_detector is not None and hasattr(self.car_detector, "predict_slot_patches_batch"):
                preds = self.car_detector.predict_slot_patches_batch(patches_for_onnx)
            else:
                preds = [(True, 0.90) for _ in patches_for_onnx]

            for cand in raw_cands:
                idx_0 = cand.pop("_idx_orig")
                is_car, conf = preds[idx_0] if (0 <= idx_0 < len(preds)) else (False, 0.0)
                best_p = conf if is_car else (1.0 - conf)
                for extra_key in ("_idx_rot", "_idx_deskew"):
                    idx_e = cand.pop(extra_key, -1)
                    if 0 <= idx_e < len(preds):
                        is_c_e, cf_e = preds[idx_e]
                        p_e = cf_e if is_c_e else (1.0 - cf_e)
                        if p_e > best_p:
                            best_p = p_e
                            is_car, conf = is_c_e, cf_e

                low_tex = float(cand.pop("low_texture", 0.0))
                t_top = bool(cand.pop("touches_top", False))
                if cand["skin_ratio"] > 0.30 and low_tex > 0.50 and (not is_car or conf < 0.88):
                    continue
                in_core = cand["zone"] in ("BEFORE_BARRIER", "UNDER_BARRIER", "AFTER_BARRIER")
                if not in_core:
                    min_conf = 0.86
                elif t_top or cand["skin_ratio"] > 0.28:
                    min_conf = 0.84
                else:
                    min_conf = 0.72
                if is_car and conf >= min_conf:
                    cand["confidence"] = round(float(conf), 3)
                    verified.append(cand)

        if len(verified) >= 2:
            verified = self._merge_split_car_detections(verified, geom)

        covered_zones = {d.get("zone") for d in verified}
        if "UNDER_BARRIER" not in covered_zones:
            zone_specs = (
                ("BEFORE_BARRIER", geom.get("before_zone_mask_roi")),
                ("AFTER_BARRIER", geom.get("after_zone_mask_roi")),
            )
            for z_name, z_mask_full in zone_specs:
                if z_name in covered_zones or z_mask_full is None:
                    continue
                z_s = cv2.resize(z_mask_full, (ws_r, hs_r), interpolation=cv2.INTER_NEAREST) > 0
                z_px = int(np.count_nonzero(z_s))
                if z_px < 120:
                    continue
                fg_in_z = (clean_fg_u8 > 0) & z_s
                fg_px = int(np.count_nonzero(fg_in_z))
                fill_ratio = fg_px / float(z_px)
                if fill_ratio < 0.22 or (fg_px * area_scale) < 5200.0:
                    continue
                ys_z, xs_z = np.nonzero(fg_in_z)
                zx1_s, zx2_s = int(xs_z.min()), int(xs_z.max()) + 1
                zy1_s, zy2_s = int(ys_z.min()), int(ys_z.max()) + 1
                bw_z = int(round((zx2_s - zx1_s) * sx_r))
                bh_z = int(round((zy2_s - zy1_s) * sy_r))
                if bw_z < 46 or bh_z < 46:
                    continue
                if ycrcb_roi is None:
                    ycrcb_roi = cv2.cvtColor(roi_s, cv2.COLOR_BGR2YCrCb)
                pycc = ycrcb_roi[zy1_s:zy2_s, zx1_s:zx2_s]
                phsv = hsv[zy1_s:zy2_s, zx1_s:zx2_s]
                pg_z = grad[zy1_s:zy2_s, zx1_s:zx2_s]
                is_gold_z = (phsv[:, :, 0] >= 18) & (phsv[:, :, 0] <= 35) & (phsv[:, :, 1] > 115)
                s_ratio = float(np.mean(
                    (pycc[:, :, 1] >= 132) & (pycc[:, :, 1] <= 178)
                    & (pycc[:, :, 2] >= 76) & (pycc[:, :, 2] <= 130)
                    & (~is_gold_z)
                ))
                l_tex = float(np.mean(pg_z < max(9, grad_thr)))
                if s_ratio > 0.34 and l_tex > 0.50:
                    continue

                gx1 = max(0, int(round(rx1 + zx1_s * sx_r)))
                gy1 = max(0, int(round(ry1 + zy1_s * sy_r)))
                gx2 = min(w_f, int(round(rx1 + zx2_s * sx_r)))
                gy2 = min(h_f, int(round(ry1 + zy2_s * sy_r)))
                if (gy1 <= 4 or gx1 <= 4) and s_ratio > 0.25:
                    continue
                pad_z = max(12, int(round(0.18 * max(gx2 - gx1, gy2 - gy1))))
                patch_z = frame[max(0, gy1 - pad_z):min(h_f, gy2 + pad_z), max(0, gx1 - pad_z):min(w_f, gx2 + pad_z)]
                if patch_z.size == 0:
                    continue
                if onnx_gain > 1.02:
                    patch_z = np.clip(patch_z.astype(np.float32) * onnx_gain, 0, 255).astype(np.uint8)
                if self.car_detector is not None and hasattr(self.car_detector, "predict_slot_patches_batch"):
                    zp = self.car_detector.predict_slot_patches_batch(
                        [patch_z, cv2.rotate(patch_z, cv2.ROTATE_90_CLOCKWISE)]
                    )
                    best_ok, best_cf = False, 0.0
                    for ok_i, cf_i in zp:
                        if ok_i and cf_i > best_cf:
                            best_ok, best_cf = True, float(cf_i)
                else:
                    best_ok, best_cf = True, 0.85
                if best_ok and best_cf >= 0.80:
                    box_z = np.array([[gx1, gy1], [gx2, gy1], [gx2, gy2], [gx1, gy2]], dtype=np.float32)
                    ctr_z = (0.5 * (gx1 + gx2), 0.5 * (gy1 + gy2))
                    z_cls, sd_z = self.classify_box_zone(ctr_z, box_z, geom)
                    if z_cls == "OUTSIDE":
                        z_cls = z_name
                    verified.append({
                        "centroid": ctr_z,
                        "bbox": (gx1, gy1, gx2, gy2),
                        "box_pts": [[gx1, gy1], [gx2, gy1], [gx2, gy2], [gx1, gy2]],
                        "zone": z_cls,
                        "signed_dist": sd_z,
                        "area": float(fg_px * area_scale),
                        "skin_ratio": s_ratio,
                        "confidence": round(best_cf, 3),
                    })

        self._ref_corridor_gray = ds_gray
        self._last_eval_ts = now
        self._last_detections = verified
        return verified, False

    def _merge_split_car_detections(
        self,
        dets: List[Dict[str, Any]],
        geom: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Hợp nhất các mảnh bị cần Barie / bóng cột cắt đôi của CÙNG 1 xe thành 1 khung duy nhất (không trùng khung)."""
        n = len(dets)
        if n < 2:
            return dets

        parent = list(range(n))

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def _union(a: int, b: int) -> None:
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[rb] = ra

        for i in range(n):
            ax1, ay1, ax2, ay2 = dets[i]["bbox"]
            aw = max(1, ax2 - ax1)
            ah = max(1, ay2 - ay1)
            for j in range(i + 1, n):
                bx1, by1, bx2, by2 = dets[j]["bbox"]
                bw = max(1, bx2 - bx1)
                bh = max(1, by2 - by1)

                mx1, my1 = min(ax1, bx1), min(ay1, by1)
                mx2, my2 = max(ax2, bx2), max(ay2, by2)
                m_long = max(mx2 - mx1, my2 - my1)
                m_short = min(mx2 - mx1, my2 - my1)
                if m_long > 355 or m_short > 215:
                    continue

                ix1, iy1 = max(ax1, bx1), max(ay1, by1)
                ix2, iy2 = min(ax2, bx2), min(ay2, by2)
                iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
                inter = iw * ih
                min_area = max(1, min(aw * ah, bw * bh))
                gap_x = max(0, max(ax1 - bx2, bx1 - ax2))
                gap_y = max(0, max(ay1 - by2, by1 - ay2))
                ov_x = iw / float(max(1, min(aw, bw)))
                ov_y = ih / float(max(1, min(ah, bh)))

                in_bar_pair = (
                    dets[i].get("zone") in ("BEFORE_BARRIER", "UNDER_BARRIER", "AFTER_BARRIER")
                    or dets[j].get("zone") in ("BEFORE_BARRIER", "UNDER_BARRIER", "AFTER_BARRIER")
                )
                max_gx = 84 if in_bar_pair else 36
                max_gy = 52 if in_bar_pair else 34
                min_ovy = 0.32 if in_bar_pair else 0.45
                min_ovx = 0.38 if in_bar_pair else 0.45

                same_car = (
                    (inter / float(min_area) >= 0.12)
                    or (gap_x <= max_gx and ov_y >= min_ovy)
                    or (gap_y <= max_gy and ov_x >= min_ovx)
                )
                if same_car:
                    _union(i, j)

        groups: Dict[int, List[Dict[str, Any]]] = {}
        for idx, d in enumerate(dets):
            groups.setdefault(_find(idx), []).append(d)

        merged: List[Dict[str, Any]] = []
        for grp in groups.values():
            if len(grp) == 1:
                merged.append(grp[0])
                continue
            all_pts = np.vstack([np.asarray(g["box_pts"], dtype=np.float32) for g in grp])
            rect = cv2.minAreaRect(all_pts)
            box_g = cv2.boxPoints(rect).astype(np.float32)
            gx1 = min(int(g["bbox"][0]) for g in grp)
            gy1 = min(int(g["bbox"][1]) for g in grp)
            gx2 = max(int(g["bbox"][2]) for g in grp)
            gy2 = max(int(g["bbox"][3]) for g in grp)
            ctr = (float(rect[0][0]), float(rect[0][1]))
            zone, s_dist = self.classify_box_zone(ctr, box_g, geom)
            if zone == "OUTSIDE":
                continue
            merged.append({
                "centroid": ctr,
                "bbox": (gx1, gy1, gx2, gy2),
                "box_pts": np.round(box_g).astype(int).tolist(),
                "zone": zone,
                "signed_dist": s_dist,
                "area": float(sum(float(g.get("area", 0.0)) for g in grp)),
                "skin_ratio": float(min(float(g.get("skin_ratio", 0.0)) for g in grp)),
                "confidence": round(max(float(g.get("confidence", 0.5)) for g in grp), 3),
            })
        return merged

    def _update_zone_sensors(
        self,
        detections: List[Dict[str, Any]],
        now: float,
        dt: float,
    ) -> Tuple[bool, bool, bool, List[Dict[str, Any]]]:
        """Cập nhật 3 vùng cảm biến ảo tại Barie (TRƯỚC / DƯỚI CẦN / SAU) bằng Kalman 1D — KHÔNG đánh số xe #1..#9."""
        best_by_zone: Dict[str, Optional[Dict[str, Any]]] = {
            "BEFORE_BARRIER": None,
            "UNDER_BARRIER": None,
            "AFTER_BARRIER": None,
        }
        for det in detections:
            z = det.get("zone")
            if z not in best_by_zone:
                continue
            cur = best_by_zone[z]
            if cur is None or (det.get("confidence", 0.0), det.get("area", 0.0)) > (cur.get("confidence", 0.0), cur.get("area", 0.0)):
                best_by_zone[z] = det

        primary_det = best_by_zone["UNDER_BARRIER"] or best_by_zone["BEFORE_BARRIER"] or best_by_zone["AFTER_BARRIER"]
        if primary_det is not None:
            if not self._car_kf_inited:
                self._car_kf = Kalman1DConstantVelocity(float(primary_det["signed_dist"]))
                self._car_kf_inited = True
            else:
                dt_kf = max(0.02, min(0.50, now - self._car_kf_last_ts)) if self._car_kf_last_ts > 0 else dt
                self._car_kf.update(float(primary_det["signed_dist"]), confidence=float(primary_det["confidence"]), dt=dt_kf)
            self._car_kf_last_ts = now
        elif self._car_kf_inited:
            dt_kf = max(0.02, min(0.35, now - self._car_kf_last_ts)) if self._car_kf_last_ts > 0 else dt
            self._car_kf.predict(dt_kf, missed=True)

        zone_active: Dict[str, bool] = {}
        active_dets: List[Dict[str, Any]] = []
        for zk in ("BEFORE_BARRIER", "UNDER_BARRIER", "AFTER_BARRIER"):
            det = best_by_zone[zk]
            if det is not None:
                self._zone_hits[zk] += 1
                self._zone_missed[zk] = 0
                self._zone_det[zk] = det
                self._zone_last_seen_ts[zk] = now
                self._zone_kf[zk].update(1.0, dt=dt)
            else:
                self._zone_missed[zk] += 1
                self._zone_kf[zk].update(0.0, dt=dt)
                if self._zone_missed[zk] > 4 or (now - self._zone_last_seen_ts[zk]) > 0.45:
                    self._zone_hits[zk] = 0
                    self._zone_det[zk] = None

            req_hits = 1 if (zk == "UNDER_BARRIER" and self.gate_state == "OPEN") else self.confirm_frames
            if (zk == "AFTER_BARRIER" and self._fsm == "PASSING_ENTRY") or (zk == "BEFORE_BARRIER" and self._fsm == "PASSING_EXIT"):
                req_hits = 1

            is_confirmed = (
                self._zone_hits[zk] >= req_hits
                and self._zone_missed[zk] <= 4
                and (now - self._zone_last_seen_ts[zk]) <= 0.45
                and (det is not None or self._zone_kf[zk].x >= 0.36)
            )
            zone_active[zk] = is_confirmed
            if is_confirmed and self._zone_det[zk] is not None:
                active_dets.append(self._zone_det[zk])

        return (
            zone_active["BEFORE_BARRIER"],
            zone_active["UNDER_BARRIER"],
            zone_active["AFTER_BARRIER"],
            active_dets,
        )

    @staticmethod
    def _extract_arm_strip(
        frame: np.ndarray,
        p1: np.ndarray,
        p2: np.ndarray,
        *,
        n_len: int = 64,
        half_w: int = 10,
    ) -> Optional[np.ndarray]:
        """Cắt dải ảnh chuẩn hóa (64 x 21) chạy dọc đúng tâm thanh barie P1->P2 (tốn < 0.1ms/frame)."""
        h_f, w_f = frame.shape[:2]
        v = np.asarray(p2, dtype=np.float32) - np.asarray(p1, dtype=np.float32)
        seg_len = float(np.linalg.norm(v))
        if seg_len < 30.0:
            return None
        u = v / seg_len
        n = np.array([-u[1], u[0]], dtype=np.float32)
        a = np.asarray(p1, dtype=np.float32) + 0.14 * seg_len * u
        b = np.asarray(p1, dtype=np.float32) + 0.88 * seg_len * u
        corners = np.array([a - half_w * n, a + half_w * n, b - half_w * n, b + half_w * n], dtype=np.float32)

        x1 = max(0, int(math.floor(float(np.min(corners[:, 0])))) - 2)
        y1 = max(0, int(math.floor(float(np.min(corners[:, 1])))) - 2)
        x2 = min(w_f, int(math.ceil(float(np.max(corners[:, 0])))) + 3)
        y2 = min(h_f, int(math.ceil(float(np.max(corners[:, 1])))) + 3)
        if x2 - x1 < 8 or y2 - y1 < 8:
            return None

        roi = frame[y1:y2, x1:x2]
        roi_gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
        src = np.array(
            [
                corners[0] - np.array([x1, y1], dtype=np.float32),
                corners[1] - np.array([x1, y1], dtype=np.float32),
                corners[2] - np.array([x1, y1], dtype=np.float32),
            ],
            dtype=np.float32,
        )
        dst = np.array([[0.0, 0.0], [float(2 * half_w), 0.0], [0.0, float(n_len - 1)]], dtype=np.float32)
        m_aff = cv2.getAffineTransform(src, dst)
        patch = cv2.warpAffine(
            roi_gray,
            m_aff,
            (2 * half_w + 1, n_len),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        return patch.astype(np.float32)

    def _update_arm_visual_verifier(
        self,
        frame: np.ndarray,
        geom: Dict[str, Any],
        active_dets: List[Dict[str, Any]],
        *,
        has_before: bool,
        has_under: bool,
        has_after: bool,
        expected_gate: str,
        ts: float,
        dt: float,
    ) -> Tuple[str, bool, bool, float, str]:
        """Bám & đối chiếu trạng thái thanh barie vật lý trên Camera với trạng thái lệnh/ESP32."""
        p1 = np.asarray(geom["p1"], dtype=np.float32)
        p2 = np.asarray(geom["p2"], dtype=np.float32)
        g_key = (int(round(float(p1[0]))), int(round(float(p1[1]))), int(round(float(p2[0]))), int(round(float(p2[1]))))
        if self._arm_ref_geom_key != g_key:
            self._arm_closed_ref = None
            self._arm_ref_geom_key = g_key
            self._arm_closed_kf.reset(1.0, 0.4)
            self._arm_mismatch_since_ts = None

        exp_norm = "OPEN" if str(expected_gate).upper() == "OPEN" else "CLOSED"
        if exp_norm != self._arm_expected_gate:
            self._arm_expected_gate = exp_norm
            self._arm_expected_changed_ts = ts
            self._arm_mismatch_since_ts = None

        settle_elapsed = (ts - self._arm_expected_changed_ts) if self._arm_expected_changed_ts > -100.0 else 99.0

        is_occluded = bool(has_under)
        if not is_occluded and active_dets:
            ax1 = min(float(p1[0]), float(p2[0])) - 18.0
            ay1 = min(float(p1[1]), float(p2[1])) - 10.0
            ax2 = max(float(p1[0]), float(p2[0])) + 18.0
            ay2 = max(float(p1[1]), float(p2[1])) + 10.0
            for det in active_dets:
                bx1, by1, bx2, by2 = det.get("bbox", [0, 0, 0, 0])
                if not (bx2 < ax1 or bx1 > ax2 or by2 < ay1 or by1 > ay2):
                    is_occluded = True
                    break

        patch = self._extract_arm_strip(frame, p1, p2, n_len=64, half_w=14)
        if patch is None:
            self._arm_visual_state = "CALIBRATING"
            self._arm_verified = False
            self._arm_mismatch = False
            self._arm_status_text = "DANG HOC CAN"
            return (self._arm_visual_state, False, False, float(self._arm_closed_kf.x), self._arm_status_text)

        if self._arm_closed_ref is None or self._arm_closed_ref.shape != patch.shape:
            if exp_norm == "CLOSED" and not is_occluded and not has_before and not has_after and settle_elapsed >= 0.85:
                self._arm_closed_ref = patch.copy()
                self._arm_closed_kf.reset(1.0, 0.2)
                self._arm_visual_state = "CLOSED"
                self._arm_verified = True
                self._arm_mismatch = False
                self._arm_status_text = "KHOP"
                return ("CLOSED", True, False, 1.0, "KHOP")
            self._arm_visual_state = "OCCLUDED" if is_occluded else "CALIBRATING"
            self._arm_verified = False
            self._arm_mismatch = False
            self._arm_status_text = "BI CHE (XE/TAY)" if is_occluded else "DANG HOC CAN"
            return (self._arm_visual_state, False, False, float(self._arm_closed_kf.x), self._arm_status_text)

        if is_occluded:
            self._arm_mismatch_since_ts = None
            self._arm_visual_state = "OCCLUDED"
            self._arm_verified = False
            self._arm_mismatch = False
            self._arm_status_text = "BI CHE (XE/TAY)"
            return ("OCCLUDED", False, False, float(self._arm_closed_kf.x), self._arm_status_text)

        ref = self._arm_closed_ref
        w_p = patch.shape[1]
        c_mid = w_p // 2
        core_ref = ref[:, c_mid - 4:c_mid + 5]
        core_ref_zm = core_ref - float(np.mean(core_ref))
        ref_std = float(np.std(core_ref))
        core_ref_norm = float(np.linalg.norm(core_ref_zm)) + 1e-6

        best_mad = 1e9
        best_ncc = -1.0
        ref_mean = float(np.mean(core_ref))
        for dx in (-6, -4, -2, 0, 2, 4, 6):
            c1 = c_mid - 4 + dx
            c2 = c_mid + 5 + dx
            if c1 < 0 or c2 > w_p:
                continue
            cand = patch[:, c1:c2]
            bright_shift = float(np.clip(float(np.mean(cand)) - ref_mean, -22.0, 22.0))
            mad_d = float(np.mean(np.abs((cand - bright_shift) - core_ref)))
            if mad_d < best_mad:
                best_mad = mad_d
            cand_zm = cand - float(np.mean(cand))
            ncc_d = float(np.sum(core_ref_zm * cand_zm) / (core_ref_norm * (float(np.linalg.norm(cand_zm)) + 1e-6)))
            if ncc_d > best_ncc:
                best_ncc = ncc_d

        mad_score = float(np.clip(1.0 - (best_mad - 12.0) / 18.0, 0.0, 1.0))
        if ref_std >= 3.5:
            ncc_score = float(np.clip((best_ncc - 0.25) / 0.50, 0.0, 1.0))
            raw_closed = 0.55 * mad_score + 0.45 * ncc_score
        else:
            raw_closed = mad_score

        prob_closed = float(np.clip(self._arm_closed_kf.update(raw_closed, dt=dt), 0.0, 1.0))

        if exp_norm == "CLOSED" and not has_before and not has_after and best_mad < 13.0 and prob_closed > 0.80:
            self._arm_closed_ref = 0.95 * self._arm_closed_ref + 0.05 * patch

        if prob_closed >= 0.62:
            vis_state = "CLOSED"
        elif prob_closed <= 0.38:
            vis_state = "OPEN"
        else:
            vis_state = "MOVING"

        if vis_state == exp_norm:
            verified = True
            mismatch = False
            self._arm_mismatch_since_ts = None
            status_txt = "KHOP"
        elif settle_elapsed < 0.75:
            vis_state = "MOVING"
            verified = False
            mismatch = False
            self._arm_mismatch_since_ts = None
            status_txt = "DANG XOAY"
        else:
            if self._arm_mismatch_since_ts is None:
                self._arm_mismatch_since_ts = ts
            if (ts - self._arm_mismatch_since_ts) >= 1.60:
                verified = False
                mismatch = True
                status_txt = "CANH BAO: KET DONG!" if exp_norm == "OPEN" else "CANH BAO: CHUA HA!"
            else:
                verified = False
                mismatch = False
                status_txt = "KIEM TRA CAN..."

        self._arm_visual_state = vis_state
        self._arm_verified = verified
        self._arm_mismatch = mismatch
        self._arm_status_text = status_txt
        return (vis_state, verified, mismatch, prob_closed, status_txt)

    def _filter_slot_maneuver_after_dets(
        self,
        frame: np.ndarray,
        detections: List[Dict[str, Any]],
        geom: Dict[str, Any],
        slots_pts: Optional[Dict[str, List[List[int]]]],
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """Loại xe đang lùi/xoay vào ô đỗ sát vùng SAU (RA) (như Ô 1) để tránh mở nhầm Barie."""
        if not detections or not slots_pts or self._fsm in ("PASSING_EXIT", "PASSING_ENTRY"):
            return detections, None

        a_arr = geom.get("after_arr")
        if a_arr is None or len(a_arr) != 4:
            return detections, None

        a_f = a_arr.astype(np.float32)
        a_ctr = np.mean(a_f, axis=0)
        near_slot_arr = None
        near_slot_ctr = None
        near_slot_id = "1"
        best_sd = 1e9
        for skey, pts in slots_pts.items():
            if len(pts) != 4:
                continue
            sp = np.asarray(pts, dtype=np.float32)
            sc = np.mean(sp, axis=0)
            sd = float(np.linalg.norm(sc - a_ctr))
            if sd < best_sd:
                best_sd = sd
                near_slot_arr = np.round(sp).astype(np.int32)
                near_slot_ctr = sc
                digits = "".join(ch for ch in str(skey) if ch.isdigit())
                near_slot_id = str(int(digits)) if digits else str(skey)

        if near_slot_arr is None or near_slot_ctr is None:
            return detections, None

        p1 = geom["p1"]
        n_t = geom.get("n_t", geom["n_in"])
        denom_d = float(geom.get("denom_d", 1.0))
        drive_dir = np.asarray(geom.get("drive_dir", geom.get("n_in", [1.0, 0.0])), dtype=np.float32)
        dn = float(np.linalg.norm(drive_dir))
        u_drive = (drive_dir / dn) if dn > 1e-5 else np.array([1.0, 0.0], dtype=np.float32)
        s_vec = near_slot_ctr - a_ctr
        sn = float(np.linalg.norm(s_vec))
        u_slot = (s_vec / sn) if sn > 1e-5 else np.array([0.0, 1.0], dtype=np.float32)

        a_ds = ((a_f - p1[None, :]) @ n_t) / denom_d
        d_a_near, d_a_far = float(a_ds.min()), float(a_ds.max())
        w_after = max(1.0, d_a_far - d_a_near)

        h_f, w_f = frame.shape[:2]
        b_arr = geom.get("before_arr")
        u_arr = geom.get("under_arr")
        kept: List[Dict[str, Any]] = []
        suppressed_slot: Optional[str] = None

        for d in detections:
            if d.get("zone") != "AFTER_BARRIER":
                kept.append(d)
                continue

            bf = np.asarray(d["box_pts"], dtype=np.float32).reshape(-1, 2)
            ds = ((bf - p1[None, :]) @ n_t) / denom_d
            d_min = float(ds.min())
            d_ctr = float(d.get("signed_dist", float(np.mean(ds))))
            rel_near = (d_min - d_a_near) / w_after
            rel_ctr = (d_ctr - d_a_near) / w_after
            s_dist = min(
                abs(float(cv2.pointPolygonTest(near_slot_arr, (float(pt[0]), float(pt[1])), True)))
                for pt in bf
            )

            # Xe nằm cao tách biệt khỏi Ô 1 hoặc đã tiến sát cần barie -> xe ra cổng thật
            if s_dist > 52.0 or (rel_near < 0.08 and s_dist > 28.0):
                kept.append(d)
                continue

            gx1, gy1, gx2, gy2 = d["bbox"]
            probe_pts = np.vstack([
                bf,
                bf + u_drive[None, :] * 175.0,
                bf + u_slot[None, :] * 145.0,
                bf + u_drive[None, :] * 130.0 + u_slot[None, :] * 110.0,
            ])
            ex1 = max(0, min(gx1 - 15, int(np.floor(probe_pts[:, 0].min())) - 10))
            ey1 = max(0, min(gy1 - 15, int(np.floor(probe_pts[:, 1].min())) - 10))
            ex2 = min(w_f, max(gx2 + 15, int(np.ceil(probe_pts[:, 0].max())) + 10))
            ey2 = min(h_f, max(gy2 + 15, int(np.ceil(probe_pts[:, 1].max())) + 10))
            if ex2 <= ex1 + 12 or ey2 <= ey1 + 12:
                kept.append(d)
                continue

            sub = frame[ey1:ey2, ex1:ex2]
            g_sub = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
            hsv_sub = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
            lab_sub = cv2.cvtColor(sub, cv2.COLOR_BGR2LAB)
            bg_p72, bg_g = [float(v) for v in np.percentile(g_sub, (72, 80))]
            bg_m = g_sub >= bg_p72
            if int(np.count_nonzero(bg_m)) >= 30:
                bg_a = int(np.median(lab_sub[:, :, 1][bg_m]))
                bg_b = int(np.median(lab_sub[:, :, 2][bg_m]))
            else:
                bg_a, bg_b = 128, 128
            ch = cv2.add(cv2.absdiff(lab_sub[:, :, 1], bg_a), cv2.absdiff(lab_sub[:, :, 2], bg_b))
            fg_e = (
                (g_sub < min(150.0, bg_g - 24.0))
                | (ch > 14)
                | ((hsv_sub[:, :, 1] > 70) & (hsv_sub[:, :, 2] > 35))
            ).astype(np.uint8) * 255
            fg_e = cv2.morphologyEx(fg_e, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
            fg_e = cv2.morphologyEx(fg_e, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))

            m_det = np.zeros_like(fg_e)
            cv2.fillPoly(m_det, [np.round(bf - [ex1, ey1]).astype(np.int32)], 255)
            fg_seed = cv2.bitwise_or(fg_e, m_det)
            _, lbl = cv2.connectedComponents(fg_seed, connectivity=8)
            d_lbls = set(np.unique(lbl[m_det > 0])) - {0}
            comp = np.isin(lbl, list(d_lbls)) & (fg_e > 0)

            m_corr = np.zeros_like(fg_e)
            cv2.fillPoly(m_corr, [np.round(a_f - [ex1, ey1]).astype(np.int32)], 255)
            if u_arr is not None and len(u_arr) >= 4:
                cv2.fillPoly(m_corr, [np.round(u_arr.astype(np.float32) - [ex1, ey1]).astype(np.int32)], 255)
            if b_arr is not None and len(b_arr) == 4:
                cv2.fillPoly(m_corr, [np.round(b_arr.astype(np.float32) - [ex1, ey1]).astype(np.int32)], 255)

            m_slot = np.zeros_like(fg_e)
            cv2.fillPoly(m_slot, [near_slot_arr - [ex1, ey1]], 255)

            in_corr_px = int(np.count_nonzero(comp & (m_corr > 0)))
            out_corr_px = int(np.count_nonzero(comp & (m_corr == 0)))
            in_slot_px = int(np.count_nonzero(comp & (m_slot > 0)))
            out_ratio = out_corr_px / float(max(1, in_corr_px + out_corr_px))

            is_backing_into_slot = (in_slot_px >= 750)
            is_corner_maneuver = (
                s_dist <= 45.0
                and rel_near >= 0.14
                and rel_ctr >= 0.50
                and out_ratio >= 0.32
            )
            if is_backing_into_slot or is_corner_maneuver:
                suppressed_slot = near_slot_id
                continue
            kept.append(d)

        return kept, suppressed_slot

    def update(
        self,
        frame: np.ndarray,
        slots_pts: Optional[Dict[str, List[List[int]]]] = None,
        ev_pts: Optional[Dict[str, List[List[int]]]] = None,
        *,
        occupied_slots_count: int = 0,
        locked_slots_count: int = 0,
        pccc_alarm: bool = False,
        cable_mask: Optional[np.ndarray] = None,
        now: Optional[float] = None,
        force_full: bool = False,
        esp_gate_state: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Xử lý 1 khung hình theo 3 vùng Barie (TRƯỚC / DƯỚI CẦN / SAU) + Kalman 1D."""
        ts = time.monotonic() if now is None else float(now)
        dt_gate = max(0.015, min(1.5, ts - self._last_update_ts)) if self._last_update_ts > 0 else 0.05
        self._last_update_ts = ts
        h_f, w_f = frame.shape[:2]

        geom = self.get_geometry(w_f, h_f, slots_pts=slots_pts, ev_pts=ev_pts)
        enabled = bool(self.config.get("enabled", True))
        if not enabled or geom is None:
            out = self._build_idle_result()
            out["enabled"] = enabled
            if geom is not None:
                out["beforePoly"] = geom["before_poly"]
                out["underPoly"] = geom["under_poly"]
                out["afterPoly"] = geom["after_poly"]
                out["corridorPoly"] = geom["corridor_poly"]
            self._last_output = out
            return out

        detections, skipped_diff = self._detect_free_space_cars(
            frame, geom, cable_mask, ts, force_full=force_full
        )
        detections, slot_maneuver_id = self._filter_slot_maneuver_after_dets(
            frame, detections, geom, slots_pts
        )
        slot_maneuver_hold = slot_maneuver_id is not None
        has_before, has_under, has_after, active_dets = self._update_zone_sensors(detections, ts, dt_gate)

        max_slots = int(self.config.get("max_slots", 4))
        # O TRONG bi KHOA (ESP32: loi nhiet, hoac HC-SR04 + Camera cung loi) tinh nhu o da day -> khong mo cho xe VAO o do; 4/4 loi -> khoa ca bai.
        locked_cnt = max(0, min(max_slots, int(locked_slots_count or 0)))
        is_lot_full = (int(occupied_slots_count) + locked_cnt >= max_slots)
        lot_locked_by_fault = is_lot_full and locked_cnt > 0
        close_delay = float(self.config.get("close_delay_sec", 0.35))
        empty_close_delay = float(self.config.get("empty_close_delay_sec", 1.50))
        cfg_min_hold = float(self.config.get("min_open_hold_sec", 0.60))
        min_open_hold = min(cfg_min_hold, max(0.45, close_delay * 1.15)) if close_delay < 0.75 else cfg_min_hold
        reopen_cooldown = float(self.config.get("reopen_cooldown_sec", 0.40))
        hand_grace = float(self.config.get("hand_occlusion_grace_sec", 4.5))
        entry_obs_clear_sec = float(self.config.get("entry_observe_clear_sec", 1.0))
        exit_obs_clear_sec = float(self.config.get("exit_observe_clear_sec", 0.9))
        front_car_clear_sec = float(self.config.get("front_car_clear_sec", 0.65))
        dual_wait_clear_sec = float(self.config.get("dual_wait_clear_sec", 0.45))

        if self._recent_closed_dir != "NONE" and (ts - self._recent_closed_ts) > hand_grace:
            self._recent_closed_dir = "NONE"

        if self._fsm == "HOLD_AFTER_ENTRY":
            if not has_after and not has_under:
                if int(occupied_slots_count) > self._obs_entry_base_slots:
                    self._fsm = "IDLE"
                    self._passage_done = False
                    self._obs_empty_since = None
                    self._recent_closed_dir = "NONE"
                else:
                    need_clear = front_car_clear_sec if has_before else entry_obs_clear_sec
                    if self._obs_empty_since is None:
                        self._obs_empty_since = ts
                    elif (ts - self._obs_empty_since) >= need_clear:
                        self._fsm = "IDLE"
                        self._passage_done = False
                        self._obs_empty_since = None
                        self._recent_closed_dir = "NONE"
            else:
                self._obs_empty_since = None

        elif self._fsm == "HOLD_AFTER_EXIT":
            if not has_before and not has_under:
                need_clear = front_car_clear_sec if has_after else exit_obs_clear_sec
                if self._obs_empty_since is None:
                    self._obs_empty_since = ts
                elif (ts - self._obs_empty_since) >= need_clear:
                    self._fsm = "IDLE"
                    self._passage_done = False
                    self._obs_empty_since = None
                    self._recent_closed_dir = "NONE"
            else:
                self._obs_empty_since = None

        self.lot_full_denied = False
        both_zones_occupied = bool(has_before and has_after)
        in_reopen_cooldown = (
            self.gate_state == "CLOSED"
            and self._closed_at_ts > 0.0
            and (ts - self._closed_at_ts) < reopen_cooldown
        )

        if self._fsm == "IDLE":
            if both_zones_occupied:
                self._dual_wait_active = True
                self._dual_wait_clear_since = None
            elif self._dual_wait_active:
                if not has_before and not has_after and not has_under:
                    self._dual_wait_active = False
                    self._dual_wait_clear_since = None
                else:
                    if self._dual_wait_clear_since is None:
                        self._dual_wait_clear_since = ts
                    elif (ts - self._dual_wait_clear_since) >= dual_wait_clear_sec:
                        self._dual_wait_active = False
                        self._dual_wait_clear_since = None
        else:
            self._dual_wait_active = False
            self._dual_wait_clear_since = None

        raw_open_demand = 0.0

        if pccc_alarm:
            self.gate_state = "OPEN"
            self.status_code = "EMERGENCY_OPEN"
            self.status_text = "P0 PCCC - MO THOAT HIEM"
            self.active_direction = "EMERGENCY"
            self._clear_since_ts = None
            raw_open_demand = 1.0
            self._gate_demand_kf.x = 1.0

        elif has_under and not (
            self.gate_state == "CLOSED"
            and (both_zones_occupied or self._fsm in ("HOLD_AFTER_ENTRY", "HOLD_AFTER_EXIT"))
        ):
            if self.gate_state != "OPEN":
                self._opened_at_ts = ts
            self.gate_state = "OPEN"
            self.status_code = "HOLD_UNDER_BARRIER"
            self.status_text = "XE DUOI CAN BARIE - GIU MO AN TOAN"
            if self._fsm == "IDLE":
                if self._zone_last_seen_ts["AFTER_BARRIER"] > self._zone_last_seen_ts["BEFORE_BARRIER"]:
                    self._fsm = "PASSING_EXIT"
                    self.active_direction = "EXIT"
                else:
                    self._fsm = "PASSING_ENTRY"
                    self.active_direction = "ENTRY"
            elif self._fsm == "PASSING_ENTRY":
                self.active_direction = "ENTRY"
            elif self._fsm == "PASSING_EXIT":
                self.active_direction = "EXIT"
            self._passage_done = False
            self._clear_since_ts = None
            raw_open_demand = 1.0

        elif self._fsm == "PASSING_ENTRY":
            if has_after:
                self._passage_done = True
            if self._passage_done:
                raw_open_demand = 0.0
                if self._clear_since_ts is None:
                    self._clear_since_ts = ts
                clear_elapsed = ts - self._clear_since_ts
                open_elapsed = ts - self._opened_at_ts
                kf_demand = self._gate_demand_kf.update(0.0, dt=dt_gate)
                kalman_settled = (kf_demand <= 0.52) or (clear_elapsed >= close_delay + 0.12)
                if clear_elapsed >= close_delay and open_elapsed >= min_open_hold and kalman_settled:
                    self.gate_state = "CLOSED"
                    self._closed_at_ts = ts
                    self._fsm = "HOLD_AFTER_ENTRY"
                    self._obs_entry_base_slots = int(occupied_slots_count)
                    self._obs_started_ts = ts
                    self._obs_empty_since = None
                    self._recent_closed_dir = "ENTRY"
                    self._recent_closed_ts = ts
                    self.status_code = "AUTO_CLOSED_PASSED"
                    self.status_text = "XE DA VAO - DONG BARIE (QUAN SAT VAO O SAC)"
                    self.active_direction = "NONE"
                    self._clear_since_ts = None
                else:
                    self.status_code = "CLOSING_SOON"
                    rem = max(0.0, max(close_delay - clear_elapsed, min_open_hold - open_elapsed))
                    self.status_text = f"XE DA VAO - DONG SAU {rem:.1f}s"
            elif has_before:
                raw_open_demand = 1.0
                self.gate_state = "OPEN"
                self.status_code = "OPEN_ENTRY"
                self.status_text = "XE TRUOC BARIE (VAO) - TU DONG MO"
                self.active_direction = "ENTRY"
                self._clear_since_ts = None
            else:
                raw_open_demand = 0.0
                if self._clear_since_ts is None:
                    self._clear_since_ts = ts
                clear_elapsed = ts - self._clear_since_ts
                open_elapsed = ts - self._opened_at_ts
                if clear_elapsed >= empty_close_delay and open_elapsed >= min_open_hold:
                    self.gate_state = "CLOSED"
                    self._closed_at_ts = ts
                    self._fsm = "IDLE"
                    self._recent_closed_dir = "ENTRY"
                    self._recent_closed_ts = ts
                    self.status_code = "IDLE_CLOSED"
                    self.status_text = "BARIE DONG - CHO XE"
                    self.active_direction = "NONE"
                    self._clear_since_ts = None
                else:
                    self.status_code = "CLOSING_SOON"
                    rem = max(0.0, max(empty_close_delay - clear_elapsed, min_open_hold - open_elapsed))
                    self.status_text = f"CHO XE QUA BARIE - DONG SAU {rem:.1f}s"

        elif self._fsm == "PASSING_EXIT":
            if has_before:
                self._passage_done = True
            if self._passage_done:
                raw_open_demand = 0.0
                if self._clear_since_ts is None:
                    self._clear_since_ts = ts
                clear_elapsed = ts - self._clear_since_ts
                open_elapsed = ts - self._opened_at_ts
                kf_demand = self._gate_demand_kf.update(0.0, dt=dt_gate)
                kalman_settled = (kf_demand <= 0.52) or (clear_elapsed >= close_delay + 0.12)
                if clear_elapsed >= close_delay and open_elapsed >= min_open_hold and kalman_settled:
                    self.gate_state = "CLOSED"
                    self._closed_at_ts = ts
                    self._fsm = "HOLD_AFTER_EXIT"
                    self._obs_started_ts = ts
                    self._obs_empty_since = None
                    self._recent_closed_dir = "EXIT"
                    self._recent_closed_ts = ts
                    self.status_code = "AUTO_CLOSED_PASSED"
                    self.status_text = "XE DA RA - TU DONG DONG BARIE"
                    self.active_direction = "NONE"
                    self._clear_since_ts = None
                else:
                    self.status_code = "CLOSING_SOON"
                    rem = max(0.0, max(close_delay - clear_elapsed, min_open_hold - open_elapsed))
                    self.status_text = f"XE DA RA - DONG SAU {rem:.1f}s"
            elif has_after:
                raw_open_demand = 1.0
                self.gate_state = "OPEN"
                self.status_code = "OPEN_EXIT"
                self.status_text = "XE SAU BARIE (RA) - TU DONG MO"
                self.active_direction = "EXIT"
                self._clear_since_ts = None
            else:
                raw_open_demand = 0.0
                if self._clear_since_ts is None:
                    self._clear_since_ts = ts
                clear_elapsed = ts - self._clear_since_ts
                open_elapsed = ts - self._opened_at_ts
                if clear_elapsed >= empty_close_delay and open_elapsed >= min_open_hold:
                    self.gate_state = "CLOSED"
                    self._closed_at_ts = ts
                    self._fsm = "IDLE"
                    self._recent_closed_dir = "EXIT"
                    self._recent_closed_ts = ts
                    self.status_code = "IDLE_CLOSED"
                    self.status_text = "BARIE DONG - CHO XE"
                    self.active_direction = "NONE"
                    self._clear_since_ts = None
                else:
                    self.status_code = "CLOSING_SOON"
                    rem = max(0.0, max(empty_close_delay - clear_elapsed, min_open_hold - open_elapsed))
                    self.status_text = f"CHO XE QUA BARIE - DONG SAU {rem:.1f}s"

        elif self._fsm == "HOLD_AFTER_ENTRY":
            self.gate_state = "CLOSED"
            if has_before:
                self.status_code = "WAIT_FRONT_CAR_CLEAR"
                self.status_text = "CO XE CA 2 O - CHO XE PHIA TRUOC ROI O SAU"
            else:
                self.status_code = "AUTO_CLOSED_PASSED"
                self.status_text = "XE DA VAO - BARIE DONG (CHO VAO O SAC)"
            self.active_direction = "NONE"
            self._clear_since_ts = None

        elif self._fsm == "HOLD_AFTER_EXIT":
            self.gate_state = "CLOSED"
            if has_after:
                self.status_code = "WAIT_FRONT_CAR_CLEAR"
                self.status_text = "CO XE CA 2 O - CHO XE PHIA TRUOC ROI O TRUOC"
            else:
                self.status_code = "AUTO_CLOSED_PASSED"
                self.status_text = "XE DA RA - BARIE DONG"
            self.active_direction = "NONE"
            self._clear_since_ts = None

        else:
            if has_after and self._recent_closed_dir == "ENTRY":
                self._fsm = "HOLD_AFTER_ENTRY"
                self._passage_done = True
                self._obs_entry_base_slots = int(occupied_slots_count)
                self._obs_started_ts = ts
                self._obs_empty_since = None
                self.gate_state = "CLOSED"
                if has_before:
                    self.status_code = "WAIT_FRONT_CAR_CLEAR"
                    self.status_text = "CO XE CA 2 O - CHO XE PHIA TRUOC ROI O SAU"
                else:
                    self.status_code = "AUTO_CLOSED_PASSED"
                    self.status_text = "XE DA VAO - BARIE DONG (CHO VAO O SAC)"
                self.active_direction = "NONE"
            elif has_before and self._recent_closed_dir == "EXIT":
                self._fsm = "HOLD_AFTER_EXIT"
                self._passage_done = True
                self._obs_started_ts = ts
                self._obs_empty_since = None
                self.gate_state = "CLOSED"
                if has_after:
                    self.status_code = "WAIT_FRONT_CAR_CLEAR"
                    self.status_text = "CO XE CA 2 O - CHO XE PHIA TRUOC ROI O TRUOC"
                else:
                    self.status_code = "AUTO_CLOSED_PASSED"
                    self.status_text = "XE DA RA - BARIE DONG"
                self.active_direction = "NONE"
            elif both_zones_occupied or self._dual_wait_active:
                self.gate_state = "CLOSED"
                self.status_code = "WAIT_FRONT_CAR_CLEAR"
                self.status_text = "CO XE CA 2 O - CHO XE PHIA TRUOC ROI O"
                self.active_direction = "NONE"
                self._clear_since_ts = None
            elif has_after and not in_reopen_cooldown:
                self._fsm = "PASSING_EXIT"
                self._passage_done = False
                self._recent_closed_dir = "NONE"
                self._opened_at_ts = ts
                self.gate_state = "OPEN"
                self.status_code = "OPEN_EXIT"
                self.status_text = "XE SAU BARIE (RA) - TU DONG MO"
                self.active_direction = "EXIT"
                self._clear_since_ts = None
                raw_open_demand = 1.0
            elif has_before and slot_maneuver_hold:
                self.gate_state = "CLOSED"
                self.status_code = "SLOT_MANEUVER_HOLD"
                self.status_text = f"XE DANG LUI VAO O {slot_maneuver_id} - CHO THOAT HANH LANG"
                self.active_direction = "NONE"
                self._clear_since_ts = None
            elif has_before and not in_reopen_cooldown:
                if is_lot_full:
                    self.lot_full_denied = True
                    self.gate_state = "CLOSED"
                    self.status_code = "LOT_FULL_DENIED"
                    if locked_cnt >= max_slots:
                        self.status_text = f"KHOA {locked_cnt}/{max_slots} O (LOI CAM BIEN) - CHAN XE VAO BAI"
                    elif lot_locked_by_fault:
                        self.status_text = (f"HET O DUNG DUOC ({occupied_slots_count} co xe + {locked_cnt} O KHOA LOI CAM BIEN"
                                            f"/{max_slots}) - KHONG MO XE VAO")
                    else:
                        self.status_text = f"BAI DAY ({occupied_slots_count}/{max_slots}) - KHONG MO XE VAO"
                    self.active_direction = "ENTRY"
                    self._clear_since_ts = None
                else:
                    self._fsm = "PASSING_ENTRY"
                    self._passage_done = False
                    self._recent_closed_dir = "NONE"
                    self._opened_at_ts = ts
                    self.gate_state = "OPEN"
                    self.status_code = "OPEN_ENTRY"
                    self.status_text = "XE TRUOC BARIE (VAO) - TU DONG MO"
                    self.active_direction = "ENTRY"
                    self._clear_since_ts = None
                    raw_open_demand = 1.0
            else:
                self.gate_state = "CLOSED"
                if slot_maneuver_hold:
                    self.status_code = "SLOT_MANEUVER_HOLD"
                    self.status_text = f"XE DANG LUI VAO O {slot_maneuver_id} - GIU DONG BARIE"
                else:
                    self.status_code = "IDLE_CLOSED"
                    self.status_text = "BARIE DONG - CHO XE"
                self.active_direction = "NONE"
                self._clear_since_ts = None

        if not (self._fsm in ("PASSING_ENTRY", "PASSING_EXIT") and self._passage_done):
            kf_demand = self._gate_demand_kf.update(raw_open_demand, dt=dt_gate)
        else:
            kf_demand = self._gate_demand_kf.x

        if has_under:
            car_zone = "UNDER_BARRIER"
        elif has_before and not has_after:
            car_zone = "BEFORE_BARRIER"
        elif has_after and not has_before:
            car_zone = "AFTER_BARRIER"
        elif self._fsm in ("PASSING_ENTRY", "HOLD_AFTER_ENTRY") and has_after:
            car_zone = "AFTER_BARRIER"
        elif self._fsm in ("PASSING_EXIT", "HOLD_AFTER_EXIT") and has_before:
            car_zone = "BEFORE_BARRIER"
        elif has_after:
            car_zone = "AFTER_BARRIER"
        elif has_before:
            car_zone = "BEFORE_BARRIER"
        else:
            car_zone = "NONE"

        is_passed_now = bool(self._passage_done or self._fsm in ("HOLD_AFTER_ENTRY", "HOLD_AFTER_EXIT"))
        origin_now = (
            "BEFORE_BARRIER" if self._fsm in ("PASSING_ENTRY", "HOLD_AFTER_ENTRY")
            else ("AFTER_BARRIER" if self._fsm in ("PASSING_EXIT", "HOLD_AFTER_EXIT") else car_zone)
        )

        cars_payload = [
            {
                "id": 1,
                "zone": d["zone"],
                "originZone": origin_now,
                "passed": is_passed_now,
                "centroid": [int(round(d["centroid"][0])), int(round(d["centroid"][1]))],
                "bbox": list(d["bbox"]),
                "boxPts": d["box_pts"],
                "confidence": d["confidence"],
                "kfSignedDist": round(float(self._car_kf.s if self._car_kf_inited else d["signed_dist"]), 1),
                "kfVelocity": round(float(self._car_kf.v if self._car_kf_inited else 0.0), 1),
            }
            for d in active_dets
        ]

        expected_gate_for_arm = (
            str(esp_gate_state).upper()
            if str(esp_gate_state or "").upper() in ("OPEN", "CLOSED")
            else self.gate_state
        )
        arm_vis_state, arm_verified, arm_mismatch, arm_closed_prob, arm_status_txt = (
            self._update_arm_visual_verifier(
                frame,
                geom,
                active_dets,
                has_before=has_before,
                has_under=has_under,
                has_after=has_after,
                expected_gate=expected_gate_for_arm,
                ts=ts,
                dt=dt_gate,
            )
        )

        out = {
            "enabled": True,
            "locked": self.is_locked(),
            "p1": [int(round(float(geom["p1"][0]))), int(round(float(geom["p1"][1])))],
            "p2": [int(round(float(geom["p2"][0]))), int(round(float(geom["p2"][1])))],
            "flip_side": bool(self.config.get("flip_side", False)),
            "gateCommand": self.gate_state,
            "statusCode": self.status_code,
            "statusText": self.status_text,
            "direction": self.active_direction,
            "carZone": car_zone,
            "lotFullDenied": bool(self.lot_full_denied),
            "beforeCount": 1 if has_before else 0,
            "underCount": 1 if has_under else 0,
            "afterCount": 1 if has_after else 0,
            "frontLaneCount": 0,
            "cars": cars_payload,
            "beforePoly": geom["before_poly"],
            "underPoly": geom["under_poly"],
            "afterPoly": geom["after_poly"],
            "corridorPoly": geom["corridor_poly"],
            "frontLanePoly": [],
            "skippedByDiffGate": skipped_diff,
            "kalmanEnabled": True,
            "kalmanDemand": round(float(kf_demand), 3),
            "armVisualState": arm_vis_state,
            "armVerified": bool(arm_verified),
            "armMismatch": bool(arm_mismatch),
            "armClosedProb": round(float(arm_closed_prob), 3),
            "armStatusText": arm_status_txt,
        }
        self._last_output = out
        return out
