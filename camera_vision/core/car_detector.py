"""Module nhận diện xe điện đỗ trong ô (EV Car Occupancy & Alignment Detector) - Phiên bản Tối ưu Tốc độ Cao."""

import os
import site
import threading
import cv2
import numpy as np
from typing import Dict, List, Optional, Set, Tuple, Any

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_PATH = os.path.join(_BASE_DIR, "models", "ev_car_classifier.onnx")


def canonicalize_slot_quad(
    pts: List[List[float]],
    row_vec: Optional[np.ndarray] = None
) -> np.ndarray:
    """Chuẩn hóa thứ tự 4 đỉnh ô đỗ về dạng [Front-Left (TL), Rear-Left (BL), Rear-Right (BR), Front-Right (TR)]."""
    arr = np.asarray(pts, dtype=np.float32).reshape(-1, 2)
    if len(arr) != 4:
        return arr

    if row_vec is not None and float(np.linalg.norm(row_vec)) > 1e-4:
        r_vec = np.asarray(row_vec, dtype=np.float32)
        r_vec = r_vec / (float(np.linalg.norm(r_vec)) + 1e-6)
        u_vec = np.array([r_vec[1], -r_vec[0]], dtype=np.float32)
        if u_vec[1] > 0:
            u_vec = -u_vec
            r_vec = -r_vec
    else:
        r_vec = np.array([1.0, 0.0], dtype=np.float32)
        u_vec = np.array([0.0, -1.0], dtype=np.float32)

    center = np.mean(arr, axis=0)
    rel = arr - center
    proj_r = rel @ r_vec
    proj_u = rel @ u_vec

    idx_r = np.argsort(proj_r)
    left_idxs = idx_r[:2]
    right_idxs = idx_r[2:]

    fl, rl = (left_idxs[0], left_idxs[1]) if proj_u[left_idxs[0]] >= proj_u[left_idxs[1]] else (left_idxs[1], left_idxs[0])
    fr, rr = (right_idxs[0], right_idxs[1]) if proj_u[right_idxs[0]] >= proj_u[right_idxs[1]] else (right_idxs[1], right_idxs[0])

    return np.array([arr[fl], arr[rl], arr[rr], arr[fr]], dtype=np.float32)


BG_LOWSAT_PCT = 45        # nen o: chi lay diem co do bao hoa <= phan vi 45 trong o (+ BG_LOWSAT_PAD)
BG_LOWSAT_PAD = 6


def bg_lowsat_mask(hsv, mask):
    """22/12/2026: diem 'san' de uoc luong nen. Truoc: lay diem SANG nhat -> xe vang anh kim sang hon san
    -> mau nen = mau xe -> ca o thanh tien canh (86% > 85%) -> bao EMPTY du xe dang do."""
    m = mask.astype(bool)
    sat = hsv[:, :, 1]
    if int(np.count_nonzero(m)) == 0:
        return m
    cut = float(np.percentile(sat[m], BG_LOWSAT_PCT)) + BG_LOWSAT_PAD
    return m & (sat <= cut)


FULL_CONTOUR_MAX_RATIO = 1.5  # vien day du > 1.5 x than xe -> bat thuong (bao ca o)
THIN_ATTACH_FRAC = 0.35   # phan dinh vao vien xe mong hon 35% be ngang xe = EVGun / day, khong phai than xe


def strip_thin_attachments(contour: np.ndarray) -> np.ndarray:
    """22/12/2026: mo hinh thai voi kernel ~35% be ngang xe -> bo EVGun / day dinh vao vien xe, giu than xe."""
    if contour is None or len(contour) < 5:
        return contour
    pts = contour.reshape(-1, 2).astype(np.int32)
    short = float(min(cv2.minAreaRect(pts.astype(np.float32))[1]))
    k = int(max(5, THIN_ATTACH_FRAC * short))
    if k % 2 == 0:
        k += 1
    x, y, w, h = cv2.boundingRect(pts)
    pad = k + 2
    m = np.zeros((h + 2 * pad, w + 2 * pad), np.uint8)
    cv2.drawContours(m, [(pts - [x - pad, y - pad]).reshape(-1, 1, 2)], -1, 255, -1)
    mo = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    cs, _ = cv2.findContours(mo, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return contour
    big = max(cs, key=cv2.contourArea)
    a0 = float(cv2.contourArea(pts.reshape(-1, 1, 2)))
    if cv2.contourArea(big) < 0.6 * a0 or cv2.contourArea(big) > 0.97 * a0:
        return contour   # khong co gi dinh vao (hoac got qua nhieu) -> giu nguyen
    return (big + [x - pad, y - pad]).astype(contour.dtype)


class EVCarDetector:
    PCT_TOL_FRONT_STRAIGHT = 0.095
    PCT_TOL_FRONT_SLANTED  = 0.075
    PCT_TOL_REAR           = 0.060
    PCT_TOL_SIDE           = 0.060
    PCT_TOL_OFFSET         = 0.780
    COVER_MIN_RATIO        = 0.85   # >= 85% than xe nam trong o -> cham vach nho khong tinh do lech
    TILT_MIN_DEG           = 30.0   # Goc chieu dai xe vs chieu dai o >= 30 do moi tinh do cheo

    def __init__(self, model_path: str = MODEL_PATH):
        self.model_path = model_path
        self.session = None
        self.input_name = "input"
        self.net_cv = None
        self.device = "CPU"
        self._slot_geom_cache: Dict[str, Dict[str, Any]] = {}
        self._last_straddle_owners: Dict[Tuple[str, str], str] = {}

        self._k_close_inner = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._k_open_outer = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._k_blue_car = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
        self._k_bev_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        self._k_bev_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))
        self._net_cv_lock = threading.Lock()

        try:
            site_dirs = list(site.getsitepackages()) if hasattr(site, "getsitepackages") else []
            fallback_sp = os.path.join(os.path.dirname(os.__file__), "site-packages")
            if fallback_sp not in site_dirs:
                site_dirs.append(fallback_sp)
            for site_pkg in site_dirs:
                nvidia_dir = os.path.join(site_pkg, "nvidia")
                if os.path.isdir(nvidia_dir):
                    for root, _, files in os.walk(nvidia_dir):
                        if any(f.endswith(".dll") for f in files):
                            try:
                                os.add_dll_directory(root)
                            except Exception:
                                pass
                            os.environ["PATH"] = root + os.pathsep + os.environ.get("PATH", "")
        except Exception:
            pass

        try:
            import onnxruntime as ort
            providers = ort.get_available_providers()
            if "CUDAExecutionProvider" in providers:
                self.session = ort.InferenceSession(
                    model_path, providers=["CUDAExecutionProvider", "CPUExecutionProvider"]
                )
                active = self.session.get_providers()
                self.device = "GPU" if (active and active[0] == "CUDAExecutionProvider") else "CPU"
            else:
                self.session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
                self.device = "CPU"
            if self.session is not None and self.session.get_inputs():
                self.input_name = self.session.get_inputs()[0].name
        except Exception:
            pass

        if self.session is None and os.path.exists(model_path):
            try:
                self.net_cv = cv2.dnn.readNetFromONNX(model_path)
                self.device = "CPU"
            except Exception:
                pass

    def predict_slot_patch(self, patch_bgr: np.ndarray) -> Tuple[bool, float]:
        """Dự đoán 1 mảnh ảnh ô đỗ (BGR) có xe hay không."""
        if patch_bgr is None or patch_bgr.size == 0:
            return False, 0.0

        resized = cv2.resize(patch_bgr, (32, 32), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        inp = (rgb.transpose(2, 0, 1).astype(np.float32) * (1.0 / 255.0))[None, :, :, :]

        if self.session is not None:
            try:
                probs = self.session.run(None, {self.input_name: inp})[0][0]
            except Exception:
                probs = None
        else:
            probs = None

        if probs is None and self.net_cv is not None:
            try:
                with self._net_cv_lock:
                    self.net_cv.setInput(inp)
                    probs = self.net_cv.forward()[0]
            except Exception:
                probs = None

        if probs is None:
            return False, 0.0

        p_empty = float(probs[0])
        p_car = float(probs[1])
        has_car = p_car > 0.50
        return has_car, (p_car if has_car else p_empty)

    def predict_slot_patches_batch(self, patches_bgr: List[Optional[np.ndarray]]) -> List[Tuple[bool, float]]:
        """Suy luận theo lô (Batch Inference) cho đồng thời nhiều ô đỗ trong 1 lần gọi ONNX duy nhất."""
        n = len(patches_bgr)
        if n == 0:
            return []

        valid_indices = []
        batch_list = []
        for idx, patch in enumerate(patches_bgr):
            if patch is not None and patch.size > 0:
                resized = cv2.resize(patch, (32, 32), interpolation=cv2.INTER_AREA)
                rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                batch_list.append(rgb.transpose(2, 0, 1))
                valid_indices.append(idx)

        results: List[Tuple[bool, float]] = [(False, 0.0)] * n
        if not batch_list:
            return results

        inp = np.stack(batch_list, axis=0).astype(np.float32) * (1.0 / 255.0)

        if self.session is not None:
            try:
                out = self.session.run(None, {self.input_name: inp})[0]
                for out_i, orig_idx in enumerate(valid_indices):
                    p_empty = float(out[out_i, 0])
                    p_car = float(out[out_i, 1])
                    has_car = p_car > 0.50
                    results[orig_idx] = (has_car, p_car if has_car else p_empty)
                return results
            except Exception:
                pass

        for orig_idx in valid_indices:
            results[orig_idx] = self.predict_slot_patch(patches_bgr[orig_idx])
        return results

    @staticmethod
    def _compute_row_direction(slots_pts: Dict[str, List[List[int]]]) -> Optional[np.ndarray]:
        """Tính vector trục hàng đi qua tâm các ô đỗ (hỗ trợ cả bố cục nằm ngang lẫn xoay góc)."""
        centers = []
        for pts in slots_pts.values():
            if len(pts) == 4:
                centers.append(np.mean(np.asarray(pts, dtype=np.float32), axis=0))
        if len(centers) < 2:
            return None
        c_arr = np.array(centers, dtype=np.float32)
        if len(centers) == 2:
            v = c_arr[1] - c_arr[0]
        else:
            line = cv2.fitLine(c_arr, cv2.DIST_L2, 0, 0.01, 0.01)
            v = np.array([float(line[0][0]), float(line[1][0])], dtype=np.float32)
        norm = float(np.linalg.norm(v))
        if norm < 1e-4:
            return None
        v /= norm
        if abs(v[0]) >= abs(v[1]) and v[0] < 0:
            v = -v
        elif abs(v[1]) > abs(v[0]) and v[1] < 0:
            v = -v
        return v

    def _get_or_build_slot_geom(
        self,
        slot_name: str,
        pts: List[List[int]],
        h_frame: int,
        w_frame: int,
        row_vec: Optional[np.ndarray]
    ) -> Dict[str, Any]:
        """Xây dựng và lưu cache toàn bộ hình học + mặt nạ ROI cục bộ cho từng ô đỗ."""
        row_key = (round(float(row_vec[0]), 3), round(float(row_vec[1]), 3)) if row_vec is not None else None
        cache_key = (tuple(tuple(float(c) for c in pt) for pt in pts), h_frame, w_frame, row_key)
        geom = self._slot_geom_cache.get(slot_name)
        if geom is not None and geom.get("key") == cache_key:
            return geom

        np_pts = canonicalize_slot_quad(pts, row_vec=row_vec)

        mid_top = (np_pts[0] + np_pts[3]) * 0.5
        mid_bottom = (np_pts[1] + np_pts[2]) * 0.5
        slot_length = float(np.linalg.norm(mid_bottom - mid_top))
        slot_width = float((np.linalg.norm(np_pts[3] - np_pts[0]) + np.linalg.norm(np_pts[2] - np_pts[1])) * 0.5)

        front_edge_idx, rear_edge_idx = (3, 1) if mid_top[1] <= mid_bottom[1] else (1, 3)

        line_vec = mid_bottom - mid_top
        line_len = float(np.linalg.norm(line_vec))
        line_dir = line_vec / (line_len + 1e-6)
        perp_dir = np.array([-line_dir[1], line_dir[0]], dtype=np.float32)
        angle_slot = float(np.degrees(np.arctan2(line_dir[1], line_dir[0])))

        slot_poly = np.round(np_pts).astype(np.int32)
        slot_area = float(cv2.contourArea(slot_poly))
        slot_scale = float(np.sqrt(max(1.0, slot_area)))

        erode_px = max(5, int(round(0.036 * slot_scale)))
        exp_dist = max(15, int(0.35 * slot_scale))
        open_sz = max(5, min(9, int(round(0.030 * slot_scale)) | 1))
        k_open_inner = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (open_sz, open_sz))

        bx, by, bw, bh = cv2.boundingRect(slot_poly)
        rx1 = max(0, bx - exp_dist - 4)
        ry1 = max(0, by - exp_dist - 4)
        rx2 = min(w_frame, bx + bw + exp_dist + 4)
        ry2 = min(h_frame, by + bh + exp_dist + 4)
        roi_w = max(1, rx2 - rx1)
        roi_h = max(1, ry2 - ry1)

        offset = np.array([rx1, ry1], dtype=np.float32)
        np_pts_roi = np_pts - offset
        slot_poly_roi = np.round(np_pts_roi).astype(np.int32)

        mask_roi = np.zeros((roi_h, roi_w), dtype=np.uint8)
        cv2.fillPoly(mask_roi, [slot_poly_roi], 255)
        k_erode = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * erode_px + 1, 2 * erode_px + 1))
        mask_inner_roi = cv2.erode(mask_roi, k_erode)
        ys_in, xs_in = np.where(mask_inner_roi == 255)
        if xs_in.size > 0:
            in_x1 = max(0, int(xs_in.min()) - 1)
            in_y1 = max(0, int(ys_in.min()) - 1)
            in_x2 = min(roi_w, int(xs_in.max()) + 2)
            in_y2 = min(roi_h, int(ys_in.max()) + 2)
        else:
            in_x1, in_y1, in_x2, in_y2 = 0, 0, roi_w, roi_h

        k_exp = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * exp_dist + 1, 2 * exp_dist + 1))
        mask_exp_roi = cv2.dilate(mask_roi, k_exp)
        mask_outer_roi = cv2.subtract(mask_exp_roi, mask_roi)

        slot_center_roi = np.mean(np_pts_roi, axis=0)
        v1_arr = np.zeros((4, 2), dtype=np.float32)
        v_arr = np.zeros((4, 2), dtype=np.float32)
        v_len_sq = np.zeros(4, dtype=np.float32)
        n_arr = np.zeros((4, 2), dtype=np.float32)
        for e_idx in range(4):
            v1 = np_pts_roi[e_idx]
            v2 = np_pts_roi[(e_idx + 1) % 4]
            v = v2 - v1
            v_len = float(np.linalg.norm(v)) + 1e-6
            n = np.array([-v[1], v[0]], dtype=np.float32) / v_len
            mid_e = (v1 + v2) * 0.5
            if float(np.dot(n, mid_e - slot_center_roi)) < 0.0:
                n = -n
            v1_arr[e_idx] = v1
            v_arr[e_idx] = v
            v_len_sq[e_idx] = v_len * v_len
            n_arr[e_idx] = n

        bridge_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * erode_px + 7, 2 * erode_px + 7))

        front_v = v_arr[front_edge_idx]
        front_v_unit = front_v / (float(np.linalg.norm(front_v)) + 1e-6)
        front_slant_sin = float(abs(np.dot(line_dir, front_v_unit)))

        bev_w_s, bev_h_s = 160.0, 214.0
        bev_pad_l, bev_pad_r, bev_pad_t, bev_pad_b = 24.0, 24.0, 58.0, 28.0
        bev_w = int(bev_w_s + bev_pad_l + bev_pad_r)
        bev_h = int(bev_h_s + bev_pad_t + bev_pad_b)
        dst_bev_slot = np.array([
            [bev_pad_l, bev_pad_t],
            [bev_pad_l, bev_pad_t + bev_h_s],
            [bev_pad_l + bev_w_s, bev_pad_t + bev_h_s],
            [bev_pad_l + bev_w_s, bev_pad_t],
        ], dtype=np.float32)
        try:
            H_bev_roi = cv2.getPerspectiveTransform(np_pts_roi.astype(np.float32), dst_bev_slot)
            H_bev_roi_inv = np.linalg.inv(H_bev_roi).astype(np.float32)
        except (cv2.error, np.linalg.LinAlgError):
            return None

        geom = {
            "key": cache_key,
            "np_pts": np_pts,
            "np_pts_roi": np_pts_roi,
            "slot_poly": slot_poly,
            "slot_poly_roi": slot_poly_roi,
            "slot_bbox": (max(0, bx), max(0, by), min(w_frame, bx + bw), min(h_frame, by + bh)),
            "roi_box": (rx1, ry1, rx2, ry2),
            "slot_length": slot_length,
            "slot_width": slot_width,
            "mid_top_roi": mid_top - offset,
            "mid_bottom_roi": mid_bottom - offset,
            "slot_center_roi": slot_center_roi,
            "perp_dir": perp_dir,
            "angle_slot": angle_slot,
            "slot_area": slot_area,
            "slot_scale": slot_scale,
            "erode_px": erode_px,
            "mask_inner_roi": mask_inner_roi,
            "inner_box": (in_x1, in_y1, in_x2, in_y2),
            "mask_inner_crop": (mask_inner_roi[in_y1:in_y2, in_x1:in_x2] == 255),
            "mask_slot_bool": (mask_roi == 255),
            "mask_inner_bool": (mask_inner_roi == 255),
            "mask_outer_bool": (mask_outer_roi == 255),
            "front_edge_idx": front_edge_idx,
            "rear_edge_idx": rear_edge_idx,
            "front_slant_sin": front_slant_sin,
            "v1_arr": v1_arr,
            "v_arr": v_arr,
            "v_len_sq": v_len_sq,
            "n_arr": n_arr,
            "bridge_k": bridge_k,
            "k_open_inner": k_open_inner,
            "H_bev_roi": H_bev_roi,
            "H_bev_roi_inv": H_bev_roi_inv,
            "bev_dims": (bev_w, bev_h, int(bev_pad_l), int(bev_pad_t), int(bev_w_s), int(bev_h_s)),
        }
        self._slot_geom_cache[slot_name] = geom
        return geom

    @staticmethod
    def _eval_points_margin_vec(
        pts_roi: np.ndarray,
        v1_arr: np.ndarray,
        v_arr: np.ndarray,
        v_len_sq: np.ndarray,
        n_arr: np.ndarray,
        tol_vec: np.ndarray
    ) -> Tuple[float, bool, float]:
        """Đánh giá khoảng cách biên có dấu, vi phạm lấn vạch và độ dư dung sai (min_tol_margin) bằng Vector hóa NumPy."""
        if pts_roi.size == 0:
            return 999999.0, False, 999999.0

        p = pts_roi.astype(np.float32)
        diff = p[:, None, :] - v1_arr[None, :, :]
        d_out = np.sum(diff * n_arr[None, :, :], axis=2)

        is_inside = np.all(d_out <= 0.0, axis=1)
        min_signed = 999999.0
        min_tol_margin = 999999.0
        has_viol = False

        if np.any(is_inside):
            in_d_out = d_out[is_inside]
            in_dists = np.min(-in_d_out, axis=1)
            min_signed = min(min_signed, float(np.min(in_dists)))
            in_margins = tol_vec[None, :] - in_d_out
            min_tol_margin = min(min_tol_margin, float(np.min(in_margins)))

        if not np.all(is_inside):
            out_mask = ~is_inside
            diff_out = diff[out_mask]
            d_out_sub = d_out[out_mask]

            t = np.sum(diff_out * v_arr[None, :, :], axis=2) / v_len_sq[None, :]
            t = np.clip(t, 0.0, 1.0)
            proj_diff = diff_out - t[:, :, None] * v_arr[None, :, :]
            d_seg = np.sqrt(np.sum(proj_diff * proj_diff, axis=2))

            min_e_dist = np.min(d_seg, axis=1)
            min_signed = min(min_signed, float(-np.max(min_e_dist)))

            eff_out = np.minimum(d_out_sub, d_seg)
            pos_out = (d_out_sub > 0.0)
            if np.any(pos_out):
                margin_mat = tol_vec[None, :] - eff_out
                min_tol_margin = min(min_tol_margin, float(np.min(margin_mat[pos_out])))

            viol_mat = (d_out_sub > tol_vec[None, :]) & (d_seg > tol_vec[None, :])
            if np.any(viol_mat):
                has_viol = True

        return min_signed, has_viol, min_tol_margin

    def detect_slots_occupancy(
        self,
        frame: np.ndarray,
        slots_pts: Dict[str, List[List[int]]],
        cable_mask: Optional[np.ndarray] = None,
        active_slots: Optional[Set[str]] = None,
        deduplicate: bool = True,
    ) -> Dict[str, Dict[str, Any]]:
        results: Dict[str, Dict[str, Any]] = {}
        h_frame, w_frame = frame.shape[:2]

        row_vec = self._compute_row_direction(slots_pts)
        valid_slots: List[Tuple[str, Dict[str, Any]]] = []
        ux1, uy1, ux2, uy2 = w_frame, h_frame, 0, 0

        for slot_name, pts in slots_pts.items():
            if active_slots is not None and slot_name not in active_slots:
                continue
            if len(pts) != 4:
                results[slot_name] = {
                    "occupied": False, "alignment": "NONE", "confidence": 0.0, "status": "STANDBY"
                }
                continue
            geom = self._get_or_build_slot_geom(slot_name, pts, h_frame, w_frame, row_vec)
            if geom is None:
                results[slot_name] = {
                    "occupied": False, "alignment": "NONE", "confidence": 0.0, "status": "STANDBY"
                }
                continue
            valid_slots.append((slot_name, geom))
            rx1, ry1, rx2, ry2 = geom["roi_box"]
            if rx1 < ux1: ux1 = rx1
            if ry1 < uy1: uy1 = ry1
            if rx2 > ux2: ux2 = rx2
            if ry2 > uy2: uy2 = ry2

        if not valid_slots or ux2 <= ux1 or uy2 <= uy1:
            return results

        union_bgr = frame[uy1:uy2, ux1:ux2]
        union_gray = cv2.GaussianBlur(cv2.cvtColor(union_bgr, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        union_hsv = cv2.cvtColor(union_bgr, cv2.COLOR_BGR2HSV)
        union_lab = cv2.cvtColor(union_bgr, cv2.COLOR_BGR2LAB)

        union_p84 = float(np.percentile(union_gray[::4, ::4], 84)) if union_gray.size else 150.0
        onnx_gain = float(np.clip(145.0 / max(union_p84, 35.0), 1.0, 2.2)) if union_p84 < 118.0 else 1.0
        slot_crops = []
        for _, geom in valid_slots:
            sbx1, sby1, sbx2, sby2 = geom["slot_bbox"]
            crop = frame[sby1:sby2, sbx1:sbx2]
            if onnx_gain > 1.05:
                crop = np.clip(crop.astype(np.float32) * onnx_gain, 0, 255).astype(np.uint8)
            slot_crops.append(crop)
        ai_preds = self.predict_slot_patches_batch(slot_crops)

        for (slot_name, geom), (is_ai_car, ai_conf) in zip(valid_slots, ai_preds):
            rx1, ry1, rx2, ry2 = geom["roi_box"]
            ox, oy = rx1 - ux1, ry1 - uy1
            rh, rw = ry2 - ry1, rx2 - rx1

            gray_roi = union_gray[oy:oy + rh, ox:ox + rw]
            hsv_roi = union_hsv[oy:oy + rh, ox:ox + rw]
            lab_roi = union_lab[oy:oy + rh, ox:ox + rw]

            mask_inner_bool = geom["mask_inner_bool"]
            mask_outer_bool = geom["mask_outer_bool"]
            slot_length = geom["slot_length"]
            slot_width = geom["slot_width"]
            mid_top_roi = geom["mid_top_roi"]
            mid_bottom_roi = geom["mid_bottom_roi"]
            slot_center_roi = geom["slot_center_roi"]
            perp_dir = geom["perp_dir"]
            angle_slot = geom["angle_slot"]
            slot_area = geom["slot_area"]
            slot_scale = geom["slot_scale"]
            erode_px = geom["erode_px"]
            front_edge_idx = geom["front_edge_idx"]
            rear_edge_idx = geom["rear_edge_idx"]
            v1_arr = geom["v1_arr"]
            v_arr = geom["v_arr"]
            v_len_sq = geom["v_len_sq"]
            n_arr = geom["n_arr"]
            bridge_k = geom["bridge_k"]
            k_open_inner = geom["k_open_inner"]

            in_x1, in_y1, in_x2, in_y2 = geom["inner_box"]
            mask_in_c = geom["mask_inner_crop"]
            in_h, in_w = in_y2 - in_y1, in_x2 - in_x1
            gray_in = gray_roi[in_y1:in_y2, in_x1:in_x2]
            hsv_in = hsv_roi[in_y1:in_y2, in_x1:in_x2]
            lab_in = lab_roi[in_y1:in_y2, in_x1:in_x2]

            mask_in_sub = mask_in_c[::2, ::2]
            gray_in_sub = gray_in[::2, ::2]
            slot_pixels = gray_in_sub[mask_in_sub]
            if slot_pixels.size < 50:
                slot_pixels = gray_in[mask_in_c]
                if slot_pixels.size == 0:
                    results[slot_name] = {
                        "occupied": False, "alignment": "NONE", "confidence": 0.99, "status": "STANDBY"
                    }
                    continue
                _ls = bg_lowsat_mask(hsv_in, mask_in_c)   # 22/12: nen = san it mau (loai xe vang sang)
                bg_p75, bg_bright = [float(v) for v in np.percentile(gray_in[_ls] if _ls.sum() >= 50 else slot_pixels, (75, 82))]
                bg_mask = mask_in_c & (gray_in >= bg_p75) & _ls
                if int(np.count_nonzero(bg_mask)) >= 50:
                    bg_a = int(np.median(lab_in[:, :, 1][bg_mask]))
                    bg_b = int(np.median(lab_in[:, :, 2][bg_mask]))
                    bg_s = int(np.median(hsv_in[:, :, 1][bg_mask]))
                else:
                    bg_a = int(np.median(lab_in[:, :, 1][mask_in_c]))
                    bg_b = int(np.median(lab_in[:, :, 2][mask_in_c]))
                    bg_s = 50
            else:
                lab_in_sub = lab_in[::2, ::2]
                hsv_in_sub = hsv_in[::2, ::2]
                _ls = bg_lowsat_mask(hsv_in_sub, mask_in_sub)   # 22/12: nen = san it mau (loai xe vang sang)
                bg_p75, bg_bright = [float(v) for v in np.percentile(gray_in_sub[_ls] if _ls.sum() >= 25 else slot_pixels, (75, 82))]
                bg_mask_sub = mask_in_sub & (gray_in_sub >= bg_p75) & _ls
                if int(np.count_nonzero(bg_mask_sub)) >= 25:
                    bg_a = int(np.median(lab_in_sub[:, :, 1][bg_mask_sub]))
                    bg_b = int(np.median(lab_in_sub[:, :, 2][bg_mask_sub]))
                    bg_s = int(np.median(hsv_in_sub[:, :, 1][bg_mask_sub]))
                else:
                    bg_a = int(np.median(lab_in_sub[:, :, 1][mask_in_sub]))
                    bg_b = int(np.median(lab_in_sub[:, :, 2][mask_in_sub]))
                    bg_s = 50

            chroma_in = cv2.add(
                cv2.absdiff(lab_in[:, :, 1], bg_a),
                cv2.absdiff(lab_in[:, :, 2], bg_b),
            )
            grad_in = np.zeros((in_h, in_w), dtype=np.uint8)
            if in_h > 2 and in_w > 2:
                grad_in[1:-1, 1:-1] = cv2.add(
                    cv2.absdiff(gray_in[1:-1, 2:], gray_in[1:-1, :-2]),
                    cv2.absdiff(gray_in[2:, 1:-1], gray_in[:-2, 1:-1]),
                )

            lum_s = float(np.clip(bg_bright / 145.0, 0.45, 1.0))
            sh_drop = max(24.0, 44.0 * lum_s)
            ch_sh = max(6, int(round(10.0 * lum_s)))
            gr_thr = max(8, int(round(14.0 * lum_s)))
            is_soft_shadow_in = (
                (gray_in >= min(132.0, bg_bright - sh_drop)) &
                (chroma_in <= ch_sh) &
                (hsv_in[:, :, 1] < bg_s + 18) &
                (grad_in < gr_thr)
            )
            dark_thresh = min(155.0, bg_bright - max(14.0, 28.0 * lum_s))
            ch_thr = max(11, int(round(20.0 * lum_s)))
            sat_thr = max(50, int(round(85.0 * lum_s)))
            val_thr = max(24, int(round(50.0 * lum_s)))

            fg_inner = (
                (gray_in < dark_thresh) |
                ((hsv_in[:, :, 1] > sat_thr) & (hsv_in[:, :, 2] > val_thr)) |
                (chroma_in > ch_thr) |
                ((gray_in < min(162.0, bg_bright - max(8.0, 14.0 * lum_s))) & (grad_in > gr_thr))
            ) & (~is_soft_shadow_in) & mask_in_c

            bgr_roi = union_bgr[oy:oy + rh, ox:ox + rw]
            cable_roi_bool = None
            if cable_mask is not None and cable_mask.shape[:2] == (h_frame, w_frame):
                cable_roi_bool = (cable_mask[ry1:ry2, rx1:rx2] > 0)
                fg_inner = fg_inner & (~cable_roi_bool[in_y1:in_y2, in_x1:in_x2])

            fg_opened = cv2.morphologyEx(fg_inner.view(np.uint8), cv2.MORPH_OPEN, k_open_inner)
            fg_closed = cv2.morphologyEx(fg_opened, cv2.MORPH_CLOSE, self._k_close_inner)
            cnts_in, _ = cv2.findContours(fg_closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if in_x1 or in_y1:
                off_in = np.array([in_x1, in_y1], dtype=np.int32)
                cnts = [c + off_in for c in cnts_in]
            else:
                cnts = cnts_in

            min_car_area = max(200, int(0.007 * slot_area))
            car_cands = []
            for c in cnts:
                a = cv2.contourArea(c)
                if a < min_car_area or a > 0.85 * slot_area:
                    continue

                rect_c = cv2.minAreaRect(c)
                short_side = min(rect_c[1])
                long_side = max(rect_c[1])
                aspect = long_side / (short_side + 1e-5)
                solidity = a / (short_side * long_side + 1e-5)

                if short_side < 10.0 or aspect > 6.0 or solidity < 0.12:
                    continue

                cbx, cby, cbw, cbh = cv2.boundingRect(c)
                c_mask_loc = np.zeros((cbh, cbw), dtype=np.uint8)
                cv2.drawContours(c_mask_loc, [c - [cbx, cby]], -1, 255, -1)
                c_bool = (c_mask_loc == 255)

                c_hsv = hsv_roi[cby:cby + cbh, cbx:cbx + cbw][c_bool]
                is_blue_ink = (c_hsv[:, 0] >= 75) & (c_hsv[:, 0] <= 145) & (c_hsv[:, 1] >= 18)
                max_p_area = max(900, int(0.032 * slot_area))
                dist_to_center = float(np.hypot(rect_c[0][0] - slot_center_roi[0], rect_c[0][1] - slot_center_roi[1]))
                if a < max_p_area and float(np.mean(is_blue_ink)) >= 0.30 and dist_to_center < 0.36 * slot_scale:
                    continue
                if (not is_ai_car) and ai_conf >= 0.85 and a < max(1800, int(0.045 * slot_area)) and dist_to_center < 0.38 * slot_scale:
                    continue

                c_gray = gray_roi[cby:cby + cbh, cbx:cbx + cbw][c_bool]
                c_chroma = chroma_in[cby - in_y1:cby - in_y1 + cbh, cbx - in_x1:cbx - in_x1 + cbw][c_bool]
                if c_gray.size > 0:
                    mean_g = float(np.mean(c_gray))
                    std_g = float(np.std(c_gray))
                    mean_ch = float(np.mean(c_chroma))
                    # Xe màu bạc/trắng trên nền xám có ít màu
                    is_large_metallic_car = False
                    if (
                        not is_ai_car
                        and a >= max(4500, int(0.095 * slot_area))
                        and short_side >= max(42.0, 0.24 * slot_width)
                    ):
                        box_gray = gray_roi[cby:cby + cbh, cbx:cbx + cbw]
                        box_std_g = float(np.std(box_gray)) if box_gray.size > 0 else std_g
                        box_span_g = (
                            float(np.percentile(box_gray, 95) - np.percentile(box_gray, 5))
                            if box_gray.size >= 25 else 0.0
                        )
                        dark_core_px = int(np.sum(c_gray < min(95.0, bg_bright - 65.0)))
                        is_large_metallic_car = (
                            box_std_g >= 28.0
                            and box_span_g >= 95.0
                            and dark_core_px >= max(300, int(0.008 * slot_area))
                        )
                    if (not is_ai_car) and (not is_large_metallic_car) and ai_conf >= 0.85 and mean_ch < 12.0 and mean_g > 65.0 and std_g < 24.0:
                        continue
                    if (not is_ai_car) and (not is_large_metallic_car) and mean_g > (bg_bright - 16.0) and mean_ch < 12.0:
                        continue
                    if mean_g > 155.0 and mean_ch < 10.0:
                        continue

                pts_c = c.reshape(-1, 2)
                zero_tol = np.zeros(4, dtype=np.float32)
                min_d, _, _ = self._eval_points_margin_vec(pts_c[::2], v1_arr, v_arr, v_len_sq, n_arr, zero_tol)
                cand_center = np.array(rect_c[0], dtype=np.float32)
                d_perp_cand = float(abs(np.dot(cand_center - mid_top_roi, perp_dir)))
                if (not is_ai_car) and a < 0.025 * slot_area and (min_d < 15.0 or d_perp_cand > 0.65 * (slot_width * 0.5)):
                    continue

                score = a * (solidity ** 2)
                car_cands.append((c, a, rect_c, min_d, aspect, score))

            if not car_cands:
                results[slot_name] = {
                    "occupied": False,
                    "alignment": "NONE",
                    "confidence": float(ai_conf) if not is_ai_car else 0.99,
                    "status": "STANDBY"
                }
                continue

            best_car = max(car_cands, key=lambda x: x[5])
            main_c, a, rect, min_dist_to_edge, aspect, _ = best_car
            # 22/12/2026: danh gia lech/thang CHI tren than xe - got EVGun / day cam dinh vao vien xe
            body_c = strip_thin_attachments(main_c)
            if body_c is not main_c:
                main_c = body_c
                rect = cv2.minAreaRect(main_c)
                a = float(cv2.contourArea(main_c))
                rw0, rh0 = rect[1]
                aspect = float(max(rw0, rh0) / max(1.0, min(rw0, rh0)))
                # khoang cach toi vach do lai tren THAN XE (bo on dinh giu MISALIGNED toi khi xa vach)
                min_dist_to_edge, _, _ = self._eval_points_margin_vec(
                    main_c.reshape(-1, 2)[::2], v1_arr, v_arr, v_len_sq, n_arr, np.zeros(4, dtype=np.float32))
            (cx_r, cy_r), (rw_c, rh_c), _ = rect
            short_side = min(rw_c, rh_c)

            box = cv2.boxPoints(rect)
            d01 = float(np.linalg.norm(box[1] - box[0]))
            d12 = float(np.linalg.norm(box[2] - box[1]))
            v_car = (box[1] - box[0]) if d01 > d12 else (box[2] - box[1])
            v_car = v_car / (float(np.linalg.norm(v_car)) + 1e-6)
            angle_rect = float(np.degrees(np.arctan2(v_car[1], v_car[0])))

            M = cv2.moments(main_c)
            angle_car = angle_rect
            if M["m00"] > 1e-3:
                mu20, mu02, mu11 = M["mu20"], M["mu02"], M["mu11"]
                common = float(np.hypot(mu20 - mu02, 2.0 * mu11))
                lam1 = 0.5 * (mu20 + mu02 + common)
                lam2 = 0.5 * (mu20 + mu02 - common)
                if lam1 > 1.25 * max(lam2, 1e-6):
                    angle_car = float(0.5 * np.degrees(np.arctan2(2.0 * mu11, mu20 - mu02)))
                    pca_aspect = float(np.sqrt(lam1 / max(lam2, 1e-6)))
                    aspect = max(aspect, pca_aspect)

            ang_diff = abs(angle_car - angle_slot) % 180.0
            if ang_diff > 90.0:
                ang_diff = 180.0 - ang_diff

            d_perp = float(abs(np.dot(np.array([cx_r, cy_r], dtype=np.float32) - mid_top_roi, perp_dir)))

            is_straight_forward = (ang_diff <= 38.0 or aspect < 1.40)
            front_slant_comp = (0.38 * short_side * geom["front_slant_sin"]) if is_straight_forward else 0.0
            eff_tol_front = (
                (self.PCT_TOL_FRONT_STRAIGHT if is_straight_forward else self.PCT_TOL_FRONT_SLANTED) * slot_length
                + front_slant_comp
            )
            eff_tol_rear = self.PCT_TOL_REAR * slot_length
            tol_side = self.PCT_TOL_SIDE * slot_width

            tol_vec = np.full(4, tol_side, dtype=np.float32)
            tol_vec[front_edge_idx] = eff_tol_front
            tol_vec[rear_edge_idx] = eff_tol_rear

            main_d, is_boundary_violation, min_tol_margin = self._eval_points_margin_vec(
                main_c.reshape(-1, 2)[::2], v1_arr, v_arr, v_len_sq, n_arr, tol_vec
            )
            if main_d < min_dist_to_edge:
                min_dist_to_edge = main_d

            mbx, mby, mbw, mbh = cv2.boundingRect(main_c)
            pad_bridge = erode_px + 4
            bx1 = max(0, mbx - pad_bridge)
            by1 = max(0, mby - pad_bridge)
            bx2 = min(rw, mbx + mbw + pad_bridge)
            by2 = min(rh, mby + mbh + pad_bridge)
            c_bridged_sub = None

            pad_x = max(10, int(0.35 * short_side))
            pad_y = max(15, int(0.35 * slot_length))
            cx1 = max(0, bx1 - pad_x)
            cy1 = max(0, by1 - pad_y)
            cx2 = min(rw, bx2 + pad_x)
            cy2 = min(rh, by2 + pad_y)

            g_corr = gray_roi[cy1:cy2, cx1:cx2]
            h_corr = hsv_roi[cy1:cy2, cx1:cx2]
            lab_corr = lab_roi[cy1:cy2, cx1:cx2]
            ch_corr = cv2.add(cv2.absdiff(lab_corr[:, :, 1], bg_a), cv2.absdiff(lab_corr[:, :, 2], bg_b))
            mo_corr = mask_outer_bool[cy1:cy2, cx1:cx2]

            is_wood_outer = (
                ((h_corr[:, :, 0] <= 10) | (h_corr[:, :, 0] >= 165)) &
                (h_corr[:, :, 1] >= 45) &
                (h_corr[:, :, 2] < 145)
            )
            dark_thresh_outer = min(122.0, dark_thresh - 14.0)
            fg_outer_corr = (
                (g_corr < dark_thresh_outer) |
                ((h_corr[:, :, 1] > 90) & (h_corr[:, :, 2] > 55)) |
                (ch_corr > 25)
            ) & (~is_wood_outer) & mo_corr

            thin_blue_wire_roi = None
            blue_hsv_u8 = cv2.inRange(hsv_roi, (102, 125, 42), (132, 255, 255))
            if cv2.countNonZero(blue_hsv_u8) > 0:
                b_r = bgr_roi[:, :, 0].astype(np.int16)
                blue_raw_roi = (
                    (blue_hsv_u8 > 0) &
                    ((b_r - bgr_roi[:, :, 2].astype(np.int16)) >= 65) &
                    ((b_r - bgr_roi[:, :, 1].astype(np.int16)) >= 32)
                ).astype(np.uint8) * 255
                if cv2.countNonZero(blue_raw_roi) > 0:
                    thick_blue_car = cv2.morphologyEx(blue_raw_roi, cv2.MORPH_OPEN, self._k_blue_car)
                    thin_only = cv2.subtract(blue_raw_roi, cv2.dilate(thick_blue_car, self._k_open_outer))
                    if cv2.countNonZero(thin_only) > 0:
                        thin_blue_wire_roi = (cv2.dilate(thin_only, self._k_close_inner) > 0)

            if cable_roi_bool is not None:
                cab_outer = cable_roi_bool[cy1:cy2, cx1:cx2]
                if np.any(cab_outer):
                    # Dilate slightly only in the outer border corridor so the plug body + shadow
                    # crossing the slot edge cannot trigger a false boundary violation.
                    cab_outer = cv2.dilate(cab_outer.astype(np.uint8) * 255, self._k_bev_open) > 0
                fg_outer_corr = fg_outer_corr & (~cab_outer)
            if thin_blue_wire_roi is not None:
                fg_outer_corr = fg_outer_corr & (~thin_blue_wire_roi[cy1:cy2, cx1:cx2])

            fg_outer_thick = cv2.morphologyEx(
                fg_outer_corr.view(np.uint8), cv2.MORPH_OPEN, self._k_open_outer
            )
            cnts_out, _ = cv2.findContours(fg_outer_thick, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            min_overlap = max(4, int(round(0.020 * slot_scale)))
            attached_out_cnts = []
            for cp in cnts_out:
                cp_a = cv2.contourArea(cp)
                if cp_a > 2.5 * a or cp_a > 0.45 * (slot_length * slot_width):
                    continue
                if len(cp) >= 3 and min(cv2.minAreaRect(cp)[1]) < THIN_ATTACH_FRAC * short_side:
                    continue   # 22/12: phan loi MANH (EVGun / day cam) ra ngoai o -> khong tinh la xe cham vach

                cp_roi = cp + np.array([cx1, cy1], dtype=cp.dtype)
                cbx, cby, cbw, cbh = cv2.boundingRect(cp_roi)
                if cbx > bx2 + 5 or cbx + cbw < bx1 - 5 or cby > by2 + 5 or cby + cbh < by1 - 5:
                    continue

                ix1, iy1 = max(bx1, cbx), max(by1, cby)
                ix2, iy2 = min(bx2, cbx + cbw), min(by2, cby + cbh)
                if ix2 > ix1 and iy2 > iy1:
                    if c_bridged_sub is None:
                        c_mask_sub = np.zeros((by2 - by1, bx2 - bx1), dtype=np.uint8)
                        cv2.drawContours(c_mask_sub, [main_c - [bx1, by1]], -1, 255, -1)
                        c_bridged_sub = cv2.dilate(c_mask_sub, bridge_k)
                    roi_bridge = c_bridged_sub[iy1 - by1:iy2 - by1, ix1 - bx1:ix2 - bx1]
                    cp_inter = np.zeros((iy2 - iy1, ix2 - ix1), dtype=np.uint8)
                    cv2.drawContours(cp_inter, [cp_roi - [ix1, iy1]], -1, 255, -1)
                    overlap = int(np.sum((cp_inter == 255) & (roi_bridge == 255)))

                    if overlap >= min_overlap:
                        attached_out_cnts.append(cp_roi)
                        out_d, out_viol, out_margin = self._eval_points_margin_vec(
                            cp_roi.reshape(-1, 2)[::2], v1_arr, v_arr, v_len_sq, n_arr, tol_vec
                        )
                        if out_d < min_dist_to_edge:
                            min_dist_to_edge = out_d
                        if out_margin < min_tol_margin:
                            min_tol_margin = out_margin
                        if out_viol:
                            is_boundary_violation = True

            H_bev_roi = geom["H_bev_roi"]
            H_bev_roi_inv = geom["H_bev_roi_inv"]
            bev_w, bev_h, b_pl, b_pt, b_ws, b_hs = geom["bev_dims"]

            bev_bgr = cv2.GaussianBlur(
                cv2.warpPerspective(bgr_roi, H_bev_roi, (bev_w, bev_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE),
                (3, 3),
                0,
            )
            bev_gray = cv2.cvtColor(bev_bgr, cv2.COLOR_BGR2GRAY)
            bev_hsv = cv2.cvtColor(bev_bgr, cv2.COLOR_BGR2HSV)
            bev_lab = cv2.cvtColor(bev_bgr, cv2.COLOR_BGR2LAB)

            by_s1, by_s2 = b_pt + 12, b_pt + b_hs - 12
            bx_s1, bx_s2 = b_pl + 12, b_pl + b_ws - 12
            sp_bev = bev_gray[by_s1:by_s2:2, bx_s1:bx_s2:2].ravel()
            if sp_bev.size:
                bg_p75_b, bg_br_b = [float(v) for v in np.percentile(sp_bev, (75, 82))]
            else:
                bg_p75_b, bg_br_b = bg_p75, bg_bright
            bg_m_b = sp_bev >= bg_p75_b
            if int(np.count_nonzero(bg_m_b)) >= 12:
                lab_sub_b = bev_lab[by_s1:by_s2:2, bx_s1:bx_s2:2].reshape(-1, 3)
                hsv_sub_b = bev_hsv[by_s1:by_s2:2, bx_s1:bx_s2:2].reshape(-1, 3)
                bg_a_b = int(np.median(lab_sub_b[bg_m_b, 1]))
                bg_b_b = int(np.median(lab_sub_b[bg_m_b, 2]))
                bg_s_b = int(np.median(hsv_sub_b[bg_m_b, 1]))
            else:
                bg_a_b, bg_b_b, bg_s_b = bg_a, bg_b, bg_s
            chroma_b = cv2.add(
                cv2.absdiff(bev_lab[:, :, 1], bg_a_b),
                cv2.absdiff(bev_lab[:, :, 2], bg_b_b),
            )
            grad_b = np.zeros((bev_h, bev_w), dtype=np.uint8)
            grad_b[1:-1, 1:-1] = cv2.add(
                cv2.absdiff(bev_gray[1:-1, 2:], bev_gray[1:-1, :-2]),
                cv2.absdiff(bev_gray[2:, 1:-1], bev_gray[:-2, 1:-1]),
            )

            lum_b = float(np.clip(bg_br_b / 145.0, 0.45, 1.0))
            gr_b_thr = max(8, int(round(14.0 * lum_b)))
            is_wood_b = ((bev_hsv[:, :, 0] <= 7) | (bev_hsv[:, :, 0] >= 172)) & (bev_hsv[:, :, 1] >= 55) & (bev_hsv[:, :, 2] < 135)
            is_soft_sh_b = (
                (bev_gray >= min(132.0, bg_br_b - max(24.0, 44.0 * lum_b)))
                & (chroma_b <= max(6, int(round(9.0 * lum_b))))
                & (bev_hsv[:, :, 1] < bg_s_b + 18)
                & (grad_b < gr_b_thr)
            )
            fg_bev = (
                (bev_gray < min(148.0, bg_br_b - max(13.0, 24.0 * lum_b))) |
                (chroma_b > max(8, int(round(12.0 * lum_b)))) |
                ((bev_hsv[:, :, 1] > max(int(round(78 * lum_b)), bg_s_b + max(20, int(round(32 * lum_b))))) & (bev_hsv[:, :, 2] > max(22, int(round(45 * lum_b))))) |
                ((bev_gray < min(162.0, bg_br_b - max(8.0, 14.0 * lum_b))) & (grad_b > gr_b_thr))
            ) & (~is_wood_b) & (~is_soft_sh_b)

            if cable_roi_bool is not None:
                cab_bev = cv2.warpPerspective(cable_roi_bool.astype(np.uint8) * 255, H_bev_roi, (bev_w, bev_h), flags=cv2.INTER_NEAREST)
                fg_bev = fg_bev & (cab_bev == 0)
            if thin_blue_wire_roi is not None:
                tw_outer = thin_blue_wire_roi & (~mask_inner_bool)
                if np.any(tw_outer):
                    tw_bev = cv2.warpPerspective(tw_outer.astype(np.uint8) * 255, H_bev_roi, (bev_w, bev_h), flags=cv2.INTER_NEAREST)
                    fg_bev = fg_bev & (tw_bev == 0)

            mc_bev = np.round(cv2.perspectiveTransform(main_c.reshape(-1, 1, 2).astype(np.float32), H_bev_roi)).astype(np.int32)
            mc_bev_m = np.zeros((bev_h, bev_w), dtype=np.uint8)
            cv2.drawContours(mc_bev_m, [mc_bev], -1, 255, -1)

            fg_bev_u8 = np.zeros((bev_h, bev_w), dtype=np.uint8)
            y_corr_1 = max(0, b_pt - 46)
            y_corr_2 = min(bev_h, b_pt + b_hs + 14)
            x_corr_1 = max(0, b_pl + 4)
            x_corr_2 = min(bev_w, b_pl + b_ws - 4)
            fg_bev_u8[y_corr_1:y_corr_2, x_corr_1:x_corr_2] = fg_bev[y_corr_1:y_corr_2, x_corr_1:x_corr_2].view(np.uint8)
            fg_bev_u8[:, :b_pl + 5] = 0
            fg_bev_u8[:, b_pl + b_ws - 5:] = 0
            fg_bev_u8[b_pt + b_hs - 2:, :] = 0
            mc_xs = np.where(np.any(mc_bev_m > 0, axis=0))[0]
            if mc_xs.size >= 2:
                car_x1_b = max(b_pl + 5, int(mc_xs[0]) - 6)
                car_x2_b = min(b_pl + b_ws - 5, int(mc_xs[-1]) + 7)
                fg_bev_u8[:b_pt + 10, :car_x1_b] = 0
                fg_bev_u8[:b_pt + 10, car_x2_b:] = 0
                fg_bev_u8[b_pt + b_hs - 10:, :car_x1_b] = 0
                fg_bev_u8[b_pt + b_hs - 10:, car_x2_b:] = 0

            solid_bev = cv2.morphologyEx(fg_bev_u8, cv2.MORPH_OPEN, self._k_bev_open)
            solid_bev = cv2.morphologyEx(solid_bev, cv2.MORPH_CLOSE, self._k_bev_close)

            cnts_bev, _ = cv2.findContours(solid_bev, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            best_bev_c, best_bev_ov = None, 0
            matched_bev = []
            for bc in cnts_bev:
                bx_b, by_b, bw_b, bh_b = cv2.boundingRect(bc)
                bm_loc = np.zeros((bh_b, bw_b), dtype=np.uint8)
                cv2.drawContours(bm_loc, [bc - [bx_b, by_b]], -1, 255, -1)
                ov_b = cv2.countNonZero(cv2.bitwise_and(bm_loc, mc_bev_m[by_b:by_b + bh_b, bx_b:bx_b + bw_b]))
                if ov_b > best_bev_ov:
                    best_bev_ov = ov_b
                    best_bev_c = bc
                bc_area = max(1, cv2.countNonZero(bm_loc))
                if ov_b >= max(120, int(0.25 * bc_area)):
                    matched_bev.append(bc)
            if len(matched_bev) >= 2:
                bm_merge = mc_bev_m.copy()
                for bc in matched_bev:
                    cv2.drawContours(bm_merge, [bc], -1, 255, -1)
                bm_merge = cv2.morphologyEx(bm_merge, cv2.MORPH_CLOSE, self._k_bev_close)
                m_cnts, _ = cv2.findContours(bm_merge, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                if m_cnts:
                    best_bev_c = max(m_cnts, key=cv2.contourArea)
            elif best_bev_c is None:
                best_bev_c = mc_bev

            bm_bev = np.zeros((bev_h, bev_w), dtype=np.uint8)
            cv2.drawContours(bm_bev, [best_bev_c], -1, 255, -1)

            vis_c_roi = np.round(
                cv2.perspectiveTransform(best_bev_c.reshape(-1, 1, 2).astype(np.float32), H_bev_roi_inv)
            ).astype(np.int32)
            vis_rect = cv2.minAreaRect(vis_c_roi)
            car_box_roi = cv2.boxPoints(vis_rect)
            c_center_out = np.array(vis_rect[0], dtype=np.float32)

            inter_px = cv2.countNonZero(bm_bev[b_pt:b_pt + b_hs, b_pl:b_pl + b_ws])
            car_px = cv2.countNonZero(bm_bev)
            union_px = car_px + (b_hs * b_ws) - inter_px
            car_slot_iou = float(inter_px / max(1, union_px))
            car_in_slot_ratio = float(inter_px / max(1, car_px))

            rect_bev = cv2.minAreaRect(best_bev_c)
            (_, _), (rb_w, rb_h), rb_ang = rect_bev
            car_ang_bev = abs(rb_ang) if rb_w < rb_h else abs(rb_ang + 90.0)
            if car_ang_bev > 45.0:
                car_ang_bev = 90.0 - car_ang_bev

            col_b = np.count_nonzero(bm_bev, axis=0)
            row_b = np.count_nonzero(bm_bev, axis=1)
            max_cb = int(np.max(col_b)) if col_b.size else 0
            max_rb = int(np.max(row_b)) if row_b.size else 0
            xs_b_t = np.where(col_b >= max(6, int(0.14 * max_cb)))[0]
            ys_b_t = np.where(row_b >= max(6, int(0.14 * max_rb)))[0]

            if car_ang_bev < 6.5 and xs_b_t.size >= 2 and ys_b_t.size >= 2:
                qx1, qx2 = float(xs_b_t[0]), float(xs_b_t[-1])
                qy1, qy2 = float(ys_b_t[0]), float(ys_b_t[-1])
                bev_quad = np.array([[qx1, qy1], [qx2, qy1], [qx2, qy2], [qx1, qy2]], dtype=np.float32).reshape(-1, 1, 2)
                bw_bev, bh_bev = max(1.0, qx2 - qx1 + 1.0), max(1.0, qy2 - qy1 + 1.0)
            else:
                box_b = cv2.boxPoints(rect_bev).astype(np.float32)
                s_ord = box_b.sum(axis=1)
                d_ord = np.diff(box_b, axis=1).ravel()
                bev_quad = np.array([
                    box_b[np.argmin(s_ord)],
                    box_b[np.argmin(d_ord)],
                    box_b[np.argmax(s_ord)],
                    box_b[np.argmax(d_ord)],
                ], dtype=np.float32).reshape(-1, 1, 2)
                bw_bev, bh_bev = max(1.0, min(rb_w, rb_h)), max(1.0, max(rb_w, rb_h))

            quad_roi = cv2.perspectiveTransform(bev_quad, H_bev_roi_inv).reshape(4, 2)
            car_quad_1080 = [
                [int(round(float(p[0]) + rx1)), int(round(float(p[1]) + ry1))]
                for p in quad_roi
            ]
            xs_q = [p[0] for p in car_quad_1080]
            ys_q = [p[1] for p in car_quad_1080]
            car_bbox_1080 = [int(min(xs_q)), int(min(ys_q)), int(max(xs_q)), int(max(ys_q))]

            area_bev_car = float(np.sum(bm_bev > 0))
            bev_fill_ratio = float(min(1.0, area_bev_car / max(1.0, bw_bev * bh_bev)))
            aspect_bev = float(max(bh_bev, bw_bev) / max(1.0, min(bh_bev, bw_bev)))
            aspect_q = float(max(0.50, 1.0 - abs(aspect_bev - 2.15) / 2.2))
            fill_q = float(min(1.0, bev_fill_ratio / 0.88))
            raw_ai_c = float(ai_conf) if is_ai_car else 0.86
            det_score = float(np.clip(
                0.42 * min(0.98, raw_ai_c) + 0.30 * fill_q + 0.16 * aspect_q + 0.12 * min(1.0, car_in_slot_ratio),
                0.50,
                0.97,
            ))

            car_box_1080 = [
                [int(round(float(p[0]) + rx1)), int(round(float(p[1]) + ry1))]
                for p in car_box_roi
            ]
            full_contour_1080 = vis_c_roi + np.array([rx1, ry1], dtype=vis_c_roi.dtype)
            # 22/12/2026: khung xe CHI bao than xe - vien day du phinh bat thuong (bao ca o / bong / phia tren o)
            # -> dung vien than xe cho full_contour, car_box, car_quad, car_bbox (do thuc: 225x381 thay vi 139x292)
            body_1080 = main_c + np.array([rx1, ry1], dtype=main_c.dtype)
            a_full = abs(float(cv2.contourArea(full_contour_1080.reshape(-1, 1, 2).astype(np.float32))))
            a_body = abs(float(cv2.contourArea(body_1080.reshape(-1, 1, 2).astype(np.float32))))
            if a_body > 0:   # 22/12: LUON theo than xe (da got EVGun/day) -> khung xe khong nhay khi cam/rut sac
                full_contour_1080 = body_1080
                rb = cv2.minAreaRect(body_1080.reshape(-1, 2).astype(np.float32))
                bp = cv2.boxPoints(rb)
                car_box_1080 = [[int(round(float(x))), int(round(float(y)))] for x, y in bp]
                car_quad_1080 = [list(p) for p in car_box_1080]
                xb, yb, wb, hb = cv2.boundingRect(body_1080.reshape(-1, 1, 2).astype(np.int32))
                car_bbox_1080 = [int(xb), int(yb), int(xb + wb), int(yb + hb)]

            dist_to_end = min(
                float(np.linalg.norm(np.array([cx_r, cy_r], dtype=np.float32) - mid_top_roi)),
                float(np.linalg.norm(np.array([cx_r, cy_r], dtype=np.float32) - mid_bottom_roi))
            )
            is_curb_plug = (
                dist_to_end < 0.28 * slot_scale and
                a < 0.04 * slot_area and
                d_perp < 0.45 * (slot_width * 0.5)
            )
            eff_ang = min(ang_diff, abs(90.0 - ang_diff)) if is_curb_plug else ang_diff

            is_offset_violation = (d_perp > self.PCT_TOL_OFFSET * (slot_width * 0.5))
            # Uu tien DO BAO: xe nam trong o >= COVER_MIN_RATIO thi cham vach nho (goc xe khi nghieng nhe) khong tinh lech.
            # Lech goc chi tinh khi goc giua chieu dai xe va chieu dai o >= TILT_MIN_DEG (duoi do = ky nang lai, van DO DUNG).
            cover_ok = car_in_slot_ratio >= self.COVER_MIN_RATIO
            is_misaligned = is_offset_violation or (is_boundary_violation and not cover_ok)

            if is_misaligned:
                align = "MISALIGNED"
            elif eff_ang >= self.TILT_MIN_DEG and aspect >= 1.30:
                align = "TILTED"
            else:
                align = "ALIGNED"

            results[slot_name] = {
                "occupied": True,
                "alignment": align,
                "confidence": float(ai_conf) if is_ai_car else 0.98,
                "det_score": det_score,
                "bev_fill_ratio": bev_fill_ratio,
                "status": "STANDBY",
                "ang_dev": float(ang_diff),
                "edge_touch": bool(is_boundary_violation),   # cham vach (dung de khu trung xe vat ngang 2 o)
                "d_perp": float(d_perp),
                "min_boundary_dist": float(min_dist_to_edge),
                "min_tol_margin": float(min_tol_margin),
                "centroid": [float(c_center_out[0] + rx1), float(c_center_out[1] + ry1)],
                "area": float(a),
                "slot_area": float(slot_area),
                "car_box": car_box_1080,
                "car_quad": car_quad_1080,
                "car_bbox": car_bbox_1080,
                "car_slot_iou": car_slot_iou,
                "car_in_slot_ratio": car_in_slot_ratio,
                "contour": (main_c + np.array([rx1, ry1], dtype=main_c.dtype)),
                "full_contour": full_contour_1080,
                "encroached_by": None,
            }

        if deduplicate and len(results) >= 2:
            self.resolve_cross_slot_duplicates(frame, slots_pts, results)

        return results

    @staticmethod
    def _segment_cross_slot_fg(
        frame: np.ndarray,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        polys: List[np.ndarray],
        exclude_contours: List[np.ndarray],
    ) -> np.ndarray:
        """Phân đoạn vật thể dày trong vùng giao giữa 2 ô, loại vạch kẻ mỏng."""
        roi = frame[y1:y2, x1:x2]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        lab = cv2.cvtColor(roi, cv2.COLOR_BGR2LAB)
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        rh, rw = gray.shape

        mask_slots = np.zeros((rh, rw), dtype=np.uint8)
        for pl in polys:
            cv2.fillPoly(mask_slots, [np.round(pl - [x1, y1]).astype(np.int32)], 255)
        mask_excl = np.zeros((rh, rw), dtype=np.uint8)
        for ct in exclude_contours:
            cv2.drawContours(mask_excl, [np.round(ct - [x1, y1]).astype(np.int32)], -1, 255, -1)

        bg_mask = (mask_slots > 0) & (mask_excl == 0)
        if np.count_nonzero(bg_mask) >= 40:
            bg_g = float(np.percentile(gray[bg_mask], 72))
            bg_a = int(np.median(lab[:, :, 1][bg_mask]))
            bg_b = int(np.median(lab[:, :, 2][bg_mask]))
            bg_s = float(np.percentile(hsv[:, :, 1][bg_mask], 50))
        else:
            bg_g, bg_a, bg_b, bg_s = float(np.percentile(gray, 80)), 128, 128, 15.0

        lum = max(0.45, min(1.15, bg_g / 205.0))
        chroma = cv2.add(cv2.absdiff(lab[:, :, 1], bg_a), cv2.absdiff(lab[:, :, 2], bg_b))
        fg = (
            (gray < min(155.0, bg_g - max(15.0, 26.0 * lum)))
            | (chroma > max(10, int(round(14.0 * lum))))
            | ((hsv[:, :, 1] > max(int(round(65 * lum)), bg_s + max(22, int(round(32 * lum))))) & (hsv[:, :, 2] > 30))
        ).astype(np.uint8) * 255

        k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        fg_thick = cv2.morphologyEx(fg, cv2.MORPH_OPEN, k_open)
        fg_thick = cv2.morphologyEx(fg_thick, cv2.MORPH_CLOSE, k_close)
        return fg_thick

    def resolve_cross_slot_duplicates(
        self,
        frame: np.ndarray,
        slots_pts: Dict[str, List[List[int]]],
        results: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Dict[str, Any]]:
        """Khử trùng lặp 1 xe vắt ngang 2 ô liền kề và đánh dấu ô phụ bị xe bên lấn ô."""
        if frame is None or len(results) < 2:
            for r in results.values():
                r.setdefault("encroached_by", None)
            return results

        h_f, w_f = frame.shape[:2]
        for r in results.values():
            r["encroached_by"] = None

        if not any(r.get("occupied", False) and (r.get("alignment") == "MISALIGNED" or r.get("edge_touch", False))
                   for r in results.values()):
            return results

        valid_names = [
            s for s in sorted(results.keys())
            if s in slots_pts and len(slots_pts[s]) == 4
        ]
        if len(valid_names) < 2:
            return results

        polys: Dict[str, np.ndarray] = {}
        centers: Dict[str, np.ndarray] = {}
        slot_areas: Dict[str, float] = {}
        for s in valid_names:
            pa = np.asarray(slots_pts[s], dtype=np.float32)
            polys[s] = pa
            centers[s] = np.mean(pa, axis=0)
            sa = float(results[s].get("slot_area") or 0.0)
            if sa <= 1.0:
                sa = float(cv2.contourArea(pa.astype(np.int32)))
            slot_areas[s] = max(1.0, sa)

        # Tìm các cặp ô liền kề thực sự dựa trên khoảng cách tâm
        adj_pairs: List[Tuple[str, str, float, float]] = []
        for i in range(len(valid_names)):
            for j in range(i + 1, len(valid_names)):
                sa_n, sb_n = valid_names[i], valid_names[j]
                pitch = float(np.linalg.norm(centers[sb_n] - centers[sa_n]))
                avg_sa = 0.5 * (slot_areas[sa_n] + slot_areas[sb_n])
                slot_scale = float(np.sqrt(avg_sa))
                if 20.0 <= pitch <= 1.75 * slot_scale:
                    adj_pairs.append((sa_n, sb_n, pitch, avg_sa))

        # Bước 1: Gộp 1 xe bị đếm trùng ở 2 ô liền kề (cả 2 cùng occupied=True)
        for sa_n, sb_n, pitch, avg_sa in adj_pairs:
            ra = results.get(sa_n, {})
            rb = results.get(sb_n, {})
            if not (ra.get("occupied", False) and rb.get("occupied", False)):
                continue
            if not (ra.get("alignment") == "MISALIGNED" or ra.get("edge_touch", False)
                    or rb.get("alignment") == "MISALIGNED" or rb.get("edge_touch", False)):
                continue

            cnt_a = ra.get("contour")
            cnt_b = rb.get("contour")
            if cnt_a is None or cnt_b is None:
                continue
            pts_a = np.asarray(cnt_a, dtype=np.float32).reshape(-1, 2)
            pts_b = np.asarray(cnt_b, dtype=np.float32).reshape(-1, 2)
            if len(pts_a) < 3 or len(pts_b) < 3:
                continue

            sa_sub = pts_a[::max(1, len(pts_a) // 60)]
            sb_sub = pts_b[::max(1, len(pts_b) // 60)]
            dmat = np.hypot(sa_sub[:, None, 0] - sb_sub[None, :, 0], sa_sub[:, None, 1] - sb_sub[None, :, 1])
            min_idx = np.unravel_index(int(np.argmin(dmat)), dmat.shape)
            min_cnt_dist = float(dmat[min_idx])
            p_near_a = sa_sub[min_idx[0]]
            p_near_b = sb_sub[min_idx[1]]

            cent_a = np.asarray(ra.get("centroid", centers[sa_n]), dtype=np.float32)
            cent_b = np.asarray(rb.get("centroid", centers[sb_n]), dtype=np.float32)
            c_dist = float(np.linalg.norm(cent_b - cent_a))
            area_a = float(ra.get("area", 0.0))
            area_b = float(rb.get("area", 0.0))
            sum_ratio = (area_a + area_b) / avg_sa
            min_ratio = min(area_a, area_b) / avg_sa

            if min_cnt_dist > max(78.0, 0.34 * pitch):
                continue
            if c_dist > 0.78 * pitch:
                continue
            if sum_ratio > 0.62 or min_ratio > 0.34:
                continue

            all_pts = np.vstack([pts_a, pts_b])
            x1 = max(0, int(np.floor(all_pts[:, 0].min())) - 12)
            y1 = max(0, int(np.floor(all_pts[:, 1].min())) - 12)
            x2 = min(w_f, int(np.ceil(all_pts[:, 0].max())) + 12)
            y2 = min(h_f, int(np.ceil(all_pts[:, 1].max())) + 12)
            if x2 <= x1 + 4 or y2 <= y1 + 4:
                continue

            fg_thick = self._segment_cross_slot_fg(
                frame, x1, y1, x2, y2, [polys[sa_n], polys[sb_n]], [pts_a, pts_b]
            )
            rh, rw = fg_thick.shape
            ma = np.zeros((rh, rw), dtype=np.uint8)
            mb = np.zeros((rh, rw), dtype=np.uint8)
            cv2.drawContours(ma, [np.round(pts_a - [x1, y1]).astype(np.int32)], -1, 255, -1)
            cv2.drawContours(mb, [np.round(pts_b - [x1, y1]).astype(np.int32)], -1, 255, -1)
            fg_union = cv2.bitwise_or(fg_thick, cv2.bitwise_or(ma, mb))
            _, lbl_map = cv2.connectedComponents(fg_union, connectivity=8)
            la = set(np.unique(lbl_map[ma > 0])) - {0}
            lb = set(np.unique(lbl_map[mb > 0])) - {0}
            if not (la & lb):
                continue

            dir_ab = p_near_b - p_near_a
            seg_len = float(np.linalg.norm(dir_ab)) + 1e-6
            u_ab = dir_ab / seg_len
            n_ab = np.array([-u_ab[1], u_ab[0]], dtype=np.float32)
            corr_pts = np.array([
                p_near_a - n_ab * 14.0,
                p_near_b - n_ab * 14.0,
                p_near_b + n_ab * 14.0,
                p_near_a + n_ab * 14.0,
            ], dtype=np.float32) - np.array([x1, y1], dtype=np.float32)
            m_corr = np.zeros((rh, rw), dtype=np.uint8)
            cv2.fillPoly(m_corr, [np.round(corr_pts).astype(np.int32)], 255)
            corr_area = max(1, cv2.countNonZero(m_corr))
            bridge_fill = float(cv2.countNonZero(cv2.bitwise_and(fg_thick, m_corr))) / float(corr_area)
            if bridge_fill < 0.45:
                continue

            pair_key = (sa_n, sb_n)
            prev_owner = self._last_straddle_owners.get(pair_key)
            if prev_owner in (sa_n, sb_n) and abs(area_a - area_b) < 0.14 * max(1.0, max(area_a, area_b)):
                owner = prev_owner
            else:
                owner = sa_n if area_a >= area_b else sb_n
            self._last_straddle_owners[pair_key] = owner
            minor = sb_n if owner == sa_n else sa_n

            results[owner]["alignment"] = "MISALIGNED"
            results[owner]["encroached_by"] = None
            results[minor] = {
                "occupied": False,
                "alignment": "NONE",
                "confidence": 0.0,
                "det_score": 0.0,
                "status": "STANDBY",
                "encroached_by": owner,
                "slot_area": slot_areas[minor],
            }

        # Bước 2: Xe đỗ lệch ở 1 ô có phần đầu/đuôi nhô sang ô trống liền kề -> gắn encroached_by
        for sa_n, sb_n, pitch, _ in adj_pairs:
            for owner_n, empty_n in ((sa_n, sb_n), (sb_n, sa_n)):
                ro = results.get(owner_n, {})
                re_ = results.get(empty_n, {})
                if not (ro.get("occupied", False) and ro.get("alignment") == "MISALIGNED"):
                    continue
                if re_.get("occupied", False) or re_.get("encroached_by"):
                    continue
                cnt_o = ro.get("contour")
                if cnt_o is None:
                    continue
                pts_o = np.asarray(cnt_o, dtype=np.float32).reshape(-1, 2)
                if len(pts_o) < 3:
                    continue

                pe = polys[empty_n]
                # Kiểm tra nhanh khoảng cách tối thiểu từ contour xe sang đa giác ô trống
                pe_int = pe.astype(np.int32)
                o_sub = pts_o[::max(1, len(pts_o) // 48)]
                min_edge_d = min(
                    abs(float(cv2.pointPolygonTest(pe_int, (float(pt[0]), float(pt[1])), True)))
                    for pt in o_sub
                )
                if min_edge_d > max(56.0, 0.24 * pitch):
                    continue

                all_pts = np.vstack([pts_o, pe])
                x1 = max(0, int(np.floor(all_pts[:, 0].min())) - 8)
                y1 = max(0, int(np.floor(all_pts[:, 1].min())) - 8)
                x2 = min(w_f, int(np.ceil(all_pts[:, 0].max())) + 8)
                y2 = min(h_f, int(np.ceil(all_pts[:, 1].max())) + 8)
                if x2 <= x1 + 4 or y2 <= y1 + 4:
                    continue

                fg_thick = self._segment_cross_slot_fg(
                    frame, x1, y1, x2, y2, [polys[owner_n], pe], [pts_o]
                )
                rh, rw = fg_thick.shape
                mo = np.zeros((rh, rw), dtype=np.uint8)
                cv2.drawContours(mo, [np.round(pts_o - [x1, y1]).astype(np.int32)], -1, 255, -1)
                fg_union = cv2.bitwise_or(fg_thick, mo)
                _, lbl_map = cv2.connectedComponents(fg_union, connectivity=8)
                owner_lbls = set(np.unique(lbl_map[mo > 0])) - {0}
                if not owner_lbls:
                    continue

                m_empty = np.zeros((rh, rw), dtype=np.uint8)
                cv2.fillPoly(m_empty, [np.round(pe - [x1, y1]).astype(np.int32)], 255)
                owner_comp = np.isin(lbl_map, list(owner_lbls)) & (fg_thick > 0)
                spill_px = int(np.count_nonzero(owner_comp & (m_empty > 0)))
                if spill_px >= max(1200, int(0.03 * slot_areas[empty_n])):
                    re_["encroached_by"] = owner_n

        return results

if __name__ == "__main__":
    detector = EVCarDetector()
    print(f"EVCarDetector initialized on: {detector.device}")
    dummy_patch = np.zeros((64, 64, 3), dtype=np.uint8)
    has_car, conf = detector.predict_slot_patch(dummy_patch)
    print(f"Dummy Test: Car={has_car}, Confidence={conf:.4f}")
