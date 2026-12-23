"""Bộ lọc ổn định trạng thái theo thời gian (Temporal State Stabilizer) chống nhảy trạng thái (flicker/chattering)."""

from collections import Counter, deque
import time
from typing import Any, Deque, Dict, List, Optional, Tuple


class _SlotChannelMemory:
    """Bộ nhớ trạng thái ổn định cho 1 ô đỗ riêng biệt."""

    def __init__(self, occ_win: int, align_win: int, cable_win: int):
        self.initialized: bool = False

        self.occupied: bool = False
        self.alignment: str = "NONE"
        self.cable_state: str = "NONE"
        self.cable_charger: Optional[str] = None
        self.cable_confidence: float = 0.0
        self.last_committed_entry: Dict[str, Any] = {}

        self.occ_changed_at: float = 0.0
        self.align_changed_at: float = 0.0
        self.cable_changed_at: float = 0.0

        self.occ_window: Deque[bool] = deque(maxlen=occ_win)
        self.occ_pending_val: Optional[bool] = None
        self.occ_pending_streak: int = 0

        self.align_window: Deque[str] = deque(maxlen=align_win)
        self.align_pending_val: Optional[str] = None
        self.align_pending_streak: int = 0

        self.cable_window: Deque[str] = deque(maxlen=cable_win)
        self.cable_pending_val: Optional[str] = None
        self.cable_pending_streak: int = 0

        self.ang_ema: Optional[float] = None
        self.dist_ema: Optional[float] = None
        self.cable_prob_ema: Optional[float] = None

        self.in_motion: bool = False
        self.motion_started_at: float = 0.0
        self.settle_until: float = 0.0

        self.last_plug_point: Optional[Tuple[float, float]] = None
        self.plug_still_streak: int = 0
        self.plug_still_since: Optional[float] = None
        self.plug_jitter_misses: int = 0
        self.connected_plug_point: Optional[Tuple[float, float]] = None
        self.aligned_centroid: Optional[Tuple[float, float]] = None
        self.encroached_by: Optional[str] = None

    def reset_pending_windows(self) -> None:
        """Xóa các bộ đệm tích lũy tạm thời sau chuyển động để tránh nhiễu lúc xe đang chạy."""
        self.occ_window.clear()
        self.occ_pending_val = None
        self.occ_pending_streak = 0

        self.align_window.clear()
        self.align_pending_val = None
        self.align_pending_streak = 0

        self.cable_window.clear()
        self.cable_pending_val = None
        self.cable_pending_streak = 0


class SlotStateStabilizer:
    """Bộ lọc chống nhảy trạng thái đa tầng cho toàn bộ các ô đỗ và lớp vẽ OSD dây sạc."""

    def __init__(
        self,
        occ_window_size: int = 6,
        align_window_size: int = 7,
        cable_window_size: int = 6,
        occ_enter_streak: int = 3,
        occ_exit_streak: int = 4,
        align_change_streak: int = 4,
        align_degrade_streak: Optional[int] = None,
        cable_connect_streak: int = 3,
        cable_disconnect_streak: int = 5,
        cable_other_streak: int = 3,
        occ_enter_dwell: float = 0.25,
        occ_exit_dwell: float = 0.45,
        align_dwell: float = 0.45,
        align_degrade_dwell: Optional[float] = None,
        cable_connect_dwell: float = 0.25,
        cable_disconnect_dwell: float = 0.55,
        cable_other_dwell: float = 0.30,
        tilted_enter_deg: float = 22.0,
        tilted_exit_deg: float = 16.5,
        misaligned_exit_dist_px: float = 2.5,
        misaligned_exit_deg: float = 44.0,
        cable_hold_prob: float = 0.48,
        motion_enter_ratio: float = 0.055,
        motion_exit_ratio: float = 0.030,
        post_motion_settle_sec: float = 0.35,
        max_motion_freeze_sec: float = 2.5,
        osd_marker_grace_sec: float = 0.35,
        wire_fixed_streak: int = 3,
        wire_fixed_dur: float = 0.22,
    ):
        self.occ_window_size = occ_window_size
        self.align_window_size = align_window_size
        self.cable_window_size = cable_window_size

        self.occ_enter_streak = occ_enter_streak
        self.occ_exit_streak = occ_exit_streak
        self.align_change_streak = align_change_streak
        self.align_degrade_streak = align_change_streak if align_degrade_streak is None else int(align_degrade_streak)
        self.cable_connect_streak = cable_connect_streak
        self.cable_disconnect_streak = cable_disconnect_streak
        self.cable_other_streak = cable_other_streak

        self.occ_enter_dwell = occ_enter_dwell
        self.occ_exit_dwell = occ_exit_dwell
        self.align_dwell = align_dwell
        self.align_degrade_dwell = align_dwell if align_degrade_dwell is None else float(align_degrade_dwell)
        self.cable_connect_dwell = cable_connect_dwell
        self.cable_disconnect_dwell = cable_disconnect_dwell
        self.cable_other_dwell = cable_other_dwell

        self.tilted_enter_deg = tilted_enter_deg
        self.tilted_exit_deg = tilted_exit_deg
        self.misaligned_exit_dist_px = misaligned_exit_dist_px
        self.misaligned_exit_deg = misaligned_exit_deg
        self.cable_hold_prob = cable_hold_prob

        self.motion_enter_ratio = motion_enter_ratio
        self.motion_exit_ratio = motion_exit_ratio
        self.post_motion_settle_sec = post_motion_settle_sec
        self.max_motion_freeze_sec = max_motion_freeze_sec
        self.osd_marker_grace_sec = osd_marker_grace_sec
        self.wire_fixed_streak = int(wire_fixed_streak)
        self.wire_fixed_dur = float(wire_fixed_dur)

        self._slots: Dict[str, _SlotChannelMemory] = {}
        self._last_port_markers: Dict[str, Tuple[Dict[str, Any], float]] = {}
        self._last_plug_markers: Dict[str, Tuple[Dict[str, Any], float]] = {}

    @classmethod
    def create_low_latency(cls) -> "SlotStateStabilizer":
        """Cấu hình giảm độ trễ truyền Camera -> Web/ESP32 nhưng vẫn chặn 100% nhiễu 1-frame, A-B-A-B và tay vẫy."""
        return cls(
            occ_window_size=4,
            align_window_size=7,
            cable_window_size=6,
            occ_enter_streak=2,
            occ_exit_streak=4,
            align_change_streak=4,
            align_degrade_streak=10,
            cable_connect_streak=2,
            cable_disconnect_streak=10,
            cable_other_streak=2,
            occ_enter_dwell=0.10,
            occ_exit_dwell=0.35,
            align_dwell=0.35,
            align_degrade_dwell=1.60,
            cable_connect_dwell=0.12,
            cable_disconnect_dwell=1.40,
            cable_other_dwell=0.15,
            post_motion_settle_sec=0.25,
            wire_fixed_streak=2,
            wire_fixed_dur=0.12,
        )

    def is_slot_settled(self, slot_name: str, now: Optional[float] = None) -> bool:
        """Trả về True nếu ô đã chốt ổn định (không chuyển động, hết cooldown, không có ứng viên chờ)."""
        ts = time.monotonic() if now is None else float(now)
        mem = self._slots.get(slot_name)
        if mem is None or not mem.initialized:
            return False
        if mem.in_motion or ts < mem.settle_until:
            return False
        if mem.occ_pending_streak > 0 or mem.align_pending_streak > 0 or mem.cable_pending_streak > 0:
            return False
        return True

    def reset(self) -> None:
        """Xóa toàn bộ bộ nhớ lịch sử (gọi khi mở khóa căn chỉnh hoặc ngắt camera)."""
        self._slots.clear()
        self._last_port_markers.clear()
        self._last_plug_markers.clear()

    def _get_slot(self, slot_name: str) -> _SlotChannelMemory:
        mem = self._slots.get(slot_name)
        if mem is None:
            mem = _SlotChannelMemory(
                self.occ_window_size,
                self.align_window_size,
                self.cable_window_size,
            )
            self._slots[slot_name] = mem
        return mem

    @staticmethod
    def _ema(prev: Optional[float], val: float, alpha: float) -> float:
        if prev is None:
            return float(val)
        return (1.0 - alpha) * prev + alpha * float(val)

    def _apply_alignment_hysteresis(self, mem: _SlotChannelMemory, raw_align: str) -> str:
        """Áp dụng vùng trễ (deadband) quanh ngưỡng góc và biên để chống nháy ALIGNED/TILTED/MISALIGNED."""
        cur = mem.alignment
        if cur == "NONE" or raw_align == cur:
            return raw_align

        if cur == "ALIGNED" and raw_align == "TILTED":
            if mem.ang_ema is not None and mem.ang_ema < self.tilted_enter_deg:
                return "ALIGNED"
        elif cur == "TILTED" and raw_align == "ALIGNED":
            if mem.ang_ema is not None and mem.ang_ema > self.tilted_exit_deg:
                return "TILTED"
        elif cur == "MISALIGNED" and raw_align in ("ALIGNED", "TILTED"):
            still_near_border = (mem.dist_ema is not None and mem.dist_ema < self.misaligned_exit_dist_px)
            still_steep_angle = (mem.ang_ema is not None and mem.ang_ema > self.misaligned_exit_deg)
            if still_near_border or still_steep_angle:
                return "MISALIGNED"
        return raw_align

    def _apply_cable_hysteresis(
        self,
        mem: _SlotChannelMemory,
        raw_c_state: str,
        occupied: bool,
        in_slot: bool,
        touches_car: bool,
    ) -> str:
        """Áp dụng vùng trễ quanh ngưỡng AI cắm sạc (0.62 vào / 0.48 giữ) chống nháy CHARGING <-> STANDBY."""
        if not occupied and raw_c_state == "CONNECTED":
            return "IN_SLOT_UNPLUGGED" if in_slot else "NONE"

        if (
            mem.cable_state == "CONNECTED"
            and occupied
            and raw_c_state == "IN_SLOT_UNPLUGGED"
            and in_slot
            and touches_car
            and mem.cable_prob_ema is not None
            and mem.cable_prob_ema >= self.cable_hold_prob
        ):
            return "CONNECTED"
        return raw_c_state

    def update(
        self,
        raw_res: Dict[str, Dict[str, Any]],
        motion_ratios: Optional[Dict[str, float]] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Cập nhật 1 khung hình mới cho tất cả các ô và trả về trạng thái đã ổn định."""
        ts = time.monotonic() if now is None else float(now)
        motion_map = motion_ratios or {}
        committed_res: Dict[str, Dict[str, Any]] = {}

        for slot_name, r in raw_res.items():
            mem = self._get_slot(slot_name)
            m_ratio = float(motion_map.get(slot_name, 0.0))

            if not mem.in_motion:
                if m_ratio > self.motion_enter_ratio:
                    mem.in_motion = True
                    mem.motion_started_at = ts
            else:
                if m_ratio < self.motion_exit_ratio:
                    mem.in_motion = False
                    mem.settle_until = ts + self.post_motion_settle_sec
                    mem.reset_pending_windows()

            is_motion_frozen = False
            if mem.initialized:
                if mem.in_motion:
                    if (ts - mem.motion_started_at) < self.max_motion_freeze_sec:
                        is_motion_frozen = True
                elif ts < mem.settle_until:
                    is_motion_frozen = True

            if is_motion_frozen:
                mem.reset_pending_windows()
                mem.ang_ema = None
                mem.dist_ema = None
                frozen_entry = dict(mem.last_committed_entry)
                frozen_entry["settling"] = False
                committed_res[slot_name] = frozen_entry
                continue

            raw_occ = bool(r.get("occupied", False))
            raw_align = r.get("alignment", "ALIGNED" if raw_occ else "NONE") if raw_occ else "NONE"
            raw_c_state = r.get("cable_state", "NONE")
            if not raw_occ and raw_c_state == "CONNECTED":
                raw_c_state = "IN_SLOT_UNPLUGGED"
            raw_in_slot = bool(r.get("cable_in_slot", raw_c_state in ("IN_SLOT_UNPLUGGED", "CONNECTED")))
            raw_touches_car = bool(r.get("cable_touches_car", raw_c_state == "CONNECTED"))

            if raw_occ:
                if "ang_dev" in r and r["ang_dev"] is not None:
                    mem.ang_ema = self._ema(mem.ang_ema, float(r["ang_dev"]), alpha=0.35)
                if "min_tol_margin" in r and r["min_tol_margin"] is not None:
                    mem.dist_ema = self._ema(mem.dist_ema, float(r["min_tol_margin"]), alpha=0.45)
                elif "min_boundary_dist" in r and r["min_boundary_dist"] is not None:
                    mem.dist_ema = self._ema(mem.dist_ema, float(r["min_boundary_dist"]), alpha=0.35)
            else:
                mem.ang_ema = None
                mem.dist_ema = None

            if "cable_ai_prob" in r and r["cable_ai_prob"] is not None:
                mem.cable_prob_ema = self._ema(mem.cable_prob_ema, float(r["cable_ai_prob"]), alpha=0.40)
            elif raw_c_state == "NONE":
                mem.cable_prob_ema = self._ema(mem.cable_prob_ema, 0.0, alpha=0.40)

            if not mem.initialized:
                mem.initialized = True
                mem.occupied = raw_occ
                mem.alignment = raw_align if raw_occ else "NONE"
                init_ctr = r.get("centroid")
                mem.aligned_centroid = (
                    (float(init_ctr[0]), float(init_ctr[1]))
                    if (mem.occupied and mem.alignment == "ALIGNED" and init_ctr is not None and len(init_ctr) >= 2)
                    else None
                )
                init_aligned = mem.occupied and mem.alignment == "ALIGNED"
                mem.cable_state = raw_c_state if init_aligned else "NONE"
                mem.cable_charger = r.get("cable_charger") if (init_aligned and mem.cable_state == "CONNECTED") else None
                mem.cable_confidence = float(r.get("cable_confidence", 0.0)) if (init_aligned and mem.cable_state == "CONNECTED") else 0.0
                mem.encroached_by = None if mem.occupied else r.get("encroached_by")
                mem.occ_changed_at = ts
                mem.align_changed_at = ts
                mem.cable_changed_at = ts

                entry = self._build_committed_entry(r, mem)
                mem.last_committed_entry = entry
                committed_res[slot_name] = entry
                continue

            prev_occ = mem.occupied
            mem.occ_window.append(raw_occ)
            if raw_occ == mem.occupied:
                mem.occ_pending_val = None
                mem.occ_pending_streak = 0
            else:
                if mem.occ_pending_val == raw_occ:
                    mem.occ_pending_streak += 1
                else:
                    mem.occ_pending_val = raw_occ
                    mem.occ_pending_streak = 1

                need_streak = self.occ_enter_streak if raw_occ else self.occ_exit_streak
                need_dwell = self.occ_enter_dwell if raw_occ else self.occ_exit_dwell
                min_votes = (
                    max(need_streak, int(round(0.67 * self.occ_window_size)))
                    if raw_occ
                    else max(need_streak, int(round(0.80 * self.occ_window_size)))
                )
                votes = sum(1 for v in mem.occ_window if v == raw_occ)
                dwell_ok = (ts - mem.occ_changed_at) >= need_dwell

                if dwell_ok and (
                    mem.occ_pending_streak >= need_streak
                    or (len(mem.occ_window) >= self.occ_window_size and votes >= min_votes)
                ):
                    mem.occupied = raw_occ
                    mem.occ_changed_at = ts
                    mem.occ_pending_val = None
                    mem.occ_pending_streak = 0
                    mem.occ_window.clear()

            if not mem.occupied:
                mem.alignment = "NONE"
                mem.aligned_centroid = None
                mem.align_pending_val = None
                mem.align_pending_streak = 0
                if raw_occ and raw_align != "NONE":
                    mem.align_window.append(raw_align)
                else:
                    mem.align_window.clear()
            else:
                if not prev_occ:
                    if raw_occ and raw_align != "NONE":
                        mem.align_window.append(raw_align)
                    valid_aligns = [a for a in mem.align_window if a != "NONE"]
                    if valid_aligns:
                        mem.alignment = Counter(valid_aligns).most_common(1)[0][0]
                    else:
                        mem.alignment = raw_align if raw_align != "NONE" else "ALIGNED"
                    ent_ctr = r.get("centroid")
                    mem.aligned_centroid = (
                        (float(ent_ctr[0]), float(ent_ctr[1]))
                        if (mem.alignment == "ALIGNED" and ent_ctr is not None and len(ent_ctr) >= 2)
                        else None
                    )
                    mem.align_changed_at = ts
                    mem.align_window.clear()
                    mem.align_pending_val = None
                    mem.align_pending_streak = 0
                elif raw_occ and raw_align != "NONE":
                    eff_align = self._apply_alignment_hysteresis(mem, raw_align)
                    raw_ctr = r.get("centroid")
                    cur_ctr: Optional[Tuple[float, float]] = (
                        (float(raw_ctr[0]), float(raw_ctr[1]))
                        if (raw_ctr is not None and len(raw_ctr) >= 2)
                        else None
                    )
                    cable_present = (
                        mem.cable_state == "CONNECTED"
                        or raw_c_state == "CONNECTED"
                        or bool(r.get("cable_near_slot", False))
                    )
                    if mem.alignment == "ALIGNED" and raw_align == "ALIGNED" and cur_ctr is not None:
                        if mem.aligned_centroid is None:
                            mem.aligned_centroid = cur_ctr
                        else:
                            mem.aligned_centroid = (
                                0.85 * mem.aligned_centroid[0] + 0.15 * cur_ctr[0],
                                0.85 * mem.aligned_centroid[1] + 0.15 * cur_ctr[1],
                            )
                    elif (
                        mem.alignment == "ALIGNED"
                        and eff_align in ("MISALIGNED", "TILTED")
                        and cable_present
                        and m_ratio <= 0.045
                        and cur_ctr is not None
                        and mem.aligned_centroid is not None
                    ):
                        # Hold ALIGNED while a plugged-in car stays stationary
                        # shifts the contour slightly without actually moving the vehicle).
                        shift_c = float(((cur_ctr[0] - mem.aligned_centroid[0]) ** 2 + (cur_ctr[1] - mem.aligned_centroid[1]) ** 2) ** 0.5)
                        if shift_c <= 24.0:
                            eff_align = "ALIGNED"

                    mem.align_window.append(eff_align)

                    if eff_align == mem.alignment:
                        mem.align_pending_val = None
                        mem.align_pending_streak = 0
                    else:
                        if mem.align_pending_val == eff_align:
                            mem.align_pending_streak += 1
                        else:
                            mem.align_pending_val = eff_align
                            mem.align_pending_streak = 1

                        is_degrade = (mem.alignment == "ALIGNED" and eff_align in ("MISALIGNED", "TILTED"))
                        if is_degrade:
                            need_streak = self.align_degrade_streak
                            need_dwell = self.align_degrade_dwell
                            if cable_present and self.align_degrade_streak > self.align_change_streak:
                                need_streak = max(16, int(round(need_streak * 1.6)))
                                need_dwell = max(2.6, need_dwell * 1.6)
                        else:
                            need_streak = self.align_change_streak
                            need_dwell = self.align_dwell

                        dwell_ok = (ts - mem.align_changed_at) >= need_dwell
                        votes = sum(1 for v in mem.align_window if v == eff_align)
                        min_votes = max(need_streak, int(round(0.70 * self.align_window_size)))

                        if dwell_ok and (
                            mem.align_pending_streak >= need_streak
                            or (not is_degrade and len(mem.align_window) >= self.align_window_size and votes >= min_votes)
                        ):
                            mem.alignment = eff_align
                            if eff_align == "ALIGNED":
                                mem.aligned_centroid = cur_ctr
                            else:
                                mem.aligned_centroid = None
                            mem.align_changed_at = ts
                            mem.align_pending_val = None
                            mem.align_pending_streak = 0
                            mem.align_window.clear()

            is_aligned_car = mem.occupied and (mem.alignment == "ALIGNED")
            if not is_aligned_car:
                if mem.cable_state != "NONE":
                    mem.cable_state = "NONE"
                    mem.cable_charger = None
                    mem.cable_confidence = 0.0
                    mem.cable_changed_at = ts
                mem.cable_window.clear()
                mem.cable_pending_val = None
                mem.cable_pending_streak = 0
                mem.cable_prob_ema = None
                mem.last_plug_point = None
                mem.plug_still_streak = 0
                mem.plug_still_since = None
                mem.plug_jitter_misses = 0
                mem.connected_plug_point = None
            else:
                raw_plug_pt = r.get("cable_plug_point")
                has_plug_track = (raw_plug_pt is not None and len(raw_plug_pt) >= 2)
                cur_pt: Optional[Tuple[float, float]] = None
                if has_plug_track:
                    cur_pt = (float(raw_plug_pt[0]), float(raw_plug_pt[1]))
                    if mem.last_plug_point is not None:
                        shift_px = float(((cur_pt[0] - mem.last_plug_point[0]) ** 2 + (cur_pt[1] - mem.last_plug_point[1]) ** 2) ** 0.5)
                    else:
                        shift_px = 0.0
                    mem.last_plug_point = cur_pt
                    if shift_px <= 12.0 and m_ratio <= 0.045:
                        mem.plug_still_streak += 1
                        mem.plug_jitter_misses = 0
                        if mem.plug_still_since is None:
                            mem.plug_still_since = ts
                    else:
                        if shift_px <= 22.0 and m_ratio <= 0.045 and mem.plug_still_streak > 0 and mem.plug_jitter_misses < 1:
                            mem.plug_jitter_misses += 1
                        else:
                            mem.plug_still_streak = 0
                            mem.plug_still_since = None
                            mem.plug_jitter_misses = 0
                else:
                    if raw_c_state == "NONE":
                        mem.last_plug_point = None
                        mem.plug_still_streak = 0
                        mem.plug_still_since = None
                        mem.plug_jitter_misses = 0

                if has_plug_track:
                    still_dur = (ts - mem.plug_still_since) if mem.plug_still_since is not None else 0.0
                    wire_fixed = (mem.plug_still_streak >= self.wire_fixed_streak and still_dur >= self.wire_fixed_dur)
                else:
                    wire_fixed = True

                raw_pin_visible = bool(r.get("cable_pin_visible", False))
                eff_cable = self._apply_cable_hysteresis(
                    mem, raw_c_state, True, raw_in_slot, raw_touches_car
                )

                is_stationary_mated_hold = False
                if (
                    mem.cable_state == "CONNECTED"
                    and raw_in_slot
                    and raw_touches_car
                    and m_ratio <= 0.045
                ):
                    if cur_pt is not None and mem.connected_plug_point is not None:
                        d_from_conn = float(
                            ((cur_pt[0] - mem.connected_plug_point[0]) ** 2 + (cur_pt[1] - mem.connected_plug_point[1]) ** 2) ** 0.5
                        )
                        if d_from_conn <= 42.0:
                            is_stationary_mated_hold = True
                    elif mem.connected_plug_point is None and cur_pt is not None:
                        mem.connected_plug_point = cur_pt
                        is_stationary_mated_hold = True

                if is_stationary_mated_hold:
                    eff_cable = "CONNECTED"
                else:
                    if eff_cable == "CONNECTED" and raw_pin_visible:
                        eff_cable = "IN_SLOT_UNPLUGGED"
                    if eff_cable == "CONNECTED" and mem.cable_state != "CONNECTED" and not wire_fixed:
                        eff_cable = "IN_SLOT_UNPLUGGED"

                mem.cable_window.append(eff_cable)
                if eff_cable == mem.cable_state:
                    mem.cable_pending_val = None
                    mem.cable_pending_streak = 0
                    if mem.cable_state == "CONNECTED":
                        if r.get("cable_charger"):
                            mem.cable_charger = r.get("cable_charger")
                        if float(r.get("cable_confidence", 0.0)) > 0.0:
                            mem.cable_confidence = float(r.get("cable_confidence", 0.0))
                        if raw_c_state == "CONNECTED" and cur_pt is not None:
                            if mem.connected_plug_point is None:
                                mem.connected_plug_point = cur_pt
                            else:
                                mem.connected_plug_point = (
                                    0.85 * mem.connected_plug_point[0] + 0.15 * cur_pt[0],
                                    0.85 * mem.connected_plug_point[1] + 0.15 * cur_pt[1],
                                )
                else:
                    if mem.cable_pending_val == eff_cable:
                        mem.cable_pending_streak += 1
                    else:
                        mem.cable_pending_val = eff_cable
                        mem.cable_pending_streak = 1

                    if eff_cable == "CONNECTED":
                        need_streak = self.cable_connect_streak
                        need_dwell = self.cable_connect_dwell
                        min_votes = max(need_streak, int(round(0.67 * self.cable_window_size)))
                    elif mem.cable_state == "CONNECTED":
                        need_streak = self.cable_disconnect_streak
                        need_dwell = self.cable_disconnect_dwell
                        min_votes = max(need_streak, int(round(0.80 * self.cable_window_size)))
                    else:
                        need_streak = self.cable_other_streak
                        need_dwell = self.cable_other_dwell
                        min_votes = max(need_streak, int(round(0.67 * self.cable_window_size)))

                    dwell_ok = (ts - mem.cable_changed_at) >= need_dwell
                    votes = sum(1 for v in mem.cable_window if v == eff_cable)

                    if dwell_ok and (
                        mem.cable_pending_streak >= need_streak
                        or (len(mem.cable_window) >= self.cable_window_size and votes >= min_votes)
                    ):
                        mem.cable_state = eff_cable
                        mem.cable_changed_at = ts
                        mem.cable_pending_val = None
                        mem.cable_pending_streak = 0
                        mem.cable_window.clear()
                        if eff_cable == "CONNECTED":
                            mem.cable_charger = r.get("cable_charger") or mem.cable_charger
                            mem.cable_confidence = float(r.get("cable_confidence", 0.0)) or mem.cable_confidence
                            mem.connected_plug_point = cur_pt
                        else:
                            mem.cable_charger = None
                            mem.cable_confidence = 0.0
                            mem.connected_plug_point = None

            mem.encroached_by = None if mem.occupied else r.get("encroached_by")
            entry = self._build_committed_entry(r, mem)
            mem.last_committed_entry = entry
            committed_res[slot_name] = entry

        for s_name, entry in committed_res.items():
            enc_owner = entry.get("encroached_by")
            if entry.get("occupied", False):
                entry["encroached_by"] = None
            elif enc_owner:
                owner_entry = committed_res.get(enc_owner)
                if not (owner_entry and owner_entry.get("occupied", False) and owner_entry.get("alignment") == "MISALIGNED"):
                    entry["encroached_by"] = None
                    if s_name in self._slots:
                        self._slots[s_name].encroached_by = None

        return committed_res

    @staticmethod
    def _build_committed_entry(raw_entry: Dict[str, Any], mem: _SlotChannelMemory) -> Dict[str, Any]:
        """Ghép dữ liệu đã chốt với thông tin phụ trợ của frame hiện tại (không bị mất charger/conf khi giữ trạng thái)."""
        entry = dict(raw_entry)
        entry["occupied"] = mem.occupied
        entry["alignment"] = mem.alignment if mem.occupied else "NONE"
        is_aligned = mem.occupied and (mem.alignment == "ALIGNED")
        eff_c_state = mem.cable_state if is_aligned else "NONE"
        is_conn = is_aligned and (eff_c_state == "CONNECTED")
        entry["cable_state"] = eff_c_state
        entry["cable_connected"] = is_conn
        entry["cable_charger"] = mem.cable_charger if is_conn else None
        entry["cable_confidence"] = mem.cable_confidence if is_conn else 0.0
        entry["encroached_by"] = None if mem.occupied else mem.encroached_by
        entry["settling"] = False
        return entry

    def stabilize_cable_osd(
        self,
        cable_res: Optional[Dict[str, Any]],
        committed_res: Dict[str, Dict[str, Any]],
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Đồng bộ hóa dữ liệu vẽ OSD (dây sạc, súng sạc, cổng sạc) với trạng thái đã chốt,"""
        ts = time.monotonic() if now is None else float(now)
        aligned_slots = {
            s_name for s_name, info in committed_res.items()
            if info.get("occupied", False) and info.get("alignment") == "ALIGNED"
        }
        if cable_res is None or not aligned_slots:
            self._last_port_markers.clear()
            self._last_plug_markers.clear()
            return {
                "connected": [],
                "in_slot_unplugged": [],
                "outside_unplugged": [],
                "plug_markers": [],
                "port_markers": [],
                "plug_labels": [],
            }

        stable_ports: List[Dict[str, Any]] = []
        seen_port_slots = set()
        for pm in cable_res.get("port_markers", []):
            s_name = pm.get("slot")
            if not s_name or s_name not in aligned_slots:
                continue
            seen_port_slots.add(s_name)
            c_info = committed_res.get(s_name, {})
            pm_copy = dict(pm)
            pm_copy["state"] = "CONNECTED" if c_info.get("cable_connected", False) else "READY"
            stable_ports.append(pm_copy)
            self._last_port_markers[s_name] = (pm_copy, ts)

        for s_name, (cached_pm, last_ts) in list(self._last_port_markers.items()):
            if s_name not in aligned_slots or (ts - last_ts) > self.osd_marker_grace_sec:
                if s_name not in seen_port_slots:
                    self._last_port_markers.pop(s_name, None)
                continue
            if s_name not in seen_port_slots:
                c_info = committed_res.get(s_name, {})
                pm_copy = dict(cached_pm)
                pm_copy["state"] = "CONNECTED" if c_info.get("cable_connected", False) else "READY"
                stable_ports.append(pm_copy)

        best_plug_by_slot: Dict[str, Dict[str, Any]] = {}
        for mk in cable_res.get("plug_markers", []):
            mk_copy = dict(mk)
            s_name = mk_copy.get("slot")
            if s_name is None or s_name not in aligned_slots:
                continue
            c_state = committed_res[s_name].get("cable_state", "NONE")
            if c_state == "CONNECTED":
                mk_copy["state"] = "CONNECTED"
                mk_copy["pin_visible"] = False
                if committed_res[s_name].get("cable_charger"):
                    mk_copy["charger"] = committed_res[s_name]["cable_charger"]
            elif c_state == "IN_SLOT_UNPLUGGED":
                mk_copy["state"] = "IN_SLOT_UNPLUGGED"
            else:
                mk_copy["state"] = "IN_SLOT_UNPLUGGED"

            prev_mk = best_plug_by_slot.get(s_name)
            if prev_mk is None:
                best_plug_by_slot[s_name] = mk_copy
            else:
                cand_r = (
                    1 if mk_copy.get("state") == "CONNECTED" else 0,
                    1 if mk_copy.get("charger") is not None else 0,
                    1 if mk_copy.get("has_black_gun", False) else 0,
                    float(mk_copy.get("ai_prob", 0.0)),
                )
                prev_r = (
                    1 if prev_mk.get("state") == "CONNECTED" else 0,
                    1 if prev_mk.get("charger") is not None else 0,
                    1 if prev_mk.get("has_black_gun", False) else 0,
                    float(prev_mk.get("ai_prob", 0.0)),
                )
                if cand_r > prev_r:
                    best_plug_by_slot[s_name] = mk_copy

        stable_plugs: List[Dict[str, Any]] = []
        seen_plug_slots = set()
        for s_name, mk_copy in best_plug_by_slot.items():
            seen_plug_slots.add(s_name)
            self._last_plug_markers[s_name] = (mk_copy, ts)
            stable_plugs.append(mk_copy)

        for s_name, (cached_mk, last_ts) in list(self._last_plug_markers.items()):
            c_state = committed_res.get(s_name, {}).get("cable_state", "NONE")
            if s_name not in aligned_slots or c_state == "NONE" or (ts - last_ts) > self.osd_marker_grace_sec:
                if s_name not in seen_plug_slots:
                    self._last_plug_markers.pop(s_name, None)
                continue
            if s_name not in seen_plug_slots:
                mk_copy = dict(cached_mk)
                mk_copy["state"] = "CONNECTED" if c_state == "CONNECTED" else "IN_SLOT_UNPLUGGED"
                if c_state == "CONNECTED" and committed_res[s_name].get("cable_charger"):
                    mk_copy["charger"] = committed_res[s_name]["cable_charger"]
                stable_plugs.append(mk_copy)

        comps = cable_res.get("_components_meta")
        if comps is not None:
            conn_pls: List[Any] = []
            in_slot_pls: List[Any] = []
            outside_pls: List[Any] = []
            for comp in comps:
                pls = comp.get("polylines", [])
                if not pls:
                    continue
                target_slot = comp.get("target_slot")
                if target_slot is None or target_slot not in aligned_slots:
                    continue
                c_state = committed_res[target_slot].get("cable_state", "NONE")
                if c_state == "CONNECTED":
                    conn_pls.extend(pls)
                elif c_state == "IN_SLOT_UNPLUGGED":
                    in_slot_pls.extend(pls)
        else:
            conn_pls = list(cable_res.get("connected_polylines", []))
            in_slot_pls = list(cable_res.get("in_slot_unplugged_polylines", []))
            outside_pls = []

        plug_labels = []
        slot_cables_map = cable_res.get("slot_cables", {})
        for s_name in aligned_slots:
            c_info = committed_res[s_name]
            if c_info.get("cable_connected", False):
                cb = slot_cables_map.get(s_name, {})
                pt = cb.get("plug_point")
                if pt is None and s_name in self._last_plug_markers:
                    pt = self._last_plug_markers[s_name][0].get("plug_point")
                if pt is not None:
                    plug_labels.append((s_name, c_info.get("cable_charger"), pt))

        return {
            "connected": conn_pls,
            "in_slot_unplugged": in_slot_pls,
            "outside_unplugged": outside_pls,
            "plug_markers": stable_plugs,
            "port_markers": stable_ports,
            "plug_labels": plug_labels,
        }
