"""SMART EV PARKING - UNIVERSAL ULTRA-FAST AI DETECTOR & OPTIMIZER (1080P)"""

import itertools
import threading
from typing import Any, Dict, List, Optional, Tuple, Union
import cv2
import numpy as np

STD_WIDTH: int = 1920
STD_HEIGHT: int = 1080

WOOD_HUE_LOW_MAX: int = 19
WOOD_HUE_HIGH_MIN: int = 160
WOOD_SAT_MIN: int = 35
WOOD_WARM_HUE_MAX: int = 35
WOOD_WARM_SAT_MIN: int = 75

BLUE_HUE_MIN: int = 85
BLUE_HUE_MAX: int = 138
BLUE_SAT_MIN: int = 45
BLUE_VAL_MAX: int = 215

CAND_MIN_AREA: int = 20000
CAND_MAX_AREA: int = 150000
CAND_MIN_DIM: int = 120
CAND_MAX_DIM: int = 500
CAND_MAX_ASPECT: float = 2.5

ANTI_NEEDLE_MAX_DIST: float = 35.0
ANTI_NEEDLE_CLAMP_RADIUS: float = 25.0

CALIBRATED_1080P_SLOTS: Dict[str, List[List[int]]] = {
    "Slot 1": [[598, 580], [506, 835], [789, 835], [834, 568]],
    "Slot 2": [[867, 563], [828, 837], [1147, 835], [1122, 555]],
    "Slot 3": [[1160, 550], [1191, 825], [1503, 815], [1417, 540]],
    "Slot 4": [[1447, 535], [1546, 805], [1785, 780], [1674, 530]]
}

CALIBRATED_1080P_EV_CHARGERS: Dict[str, List[List[int]]] = {
    "Trụ sạc EV 1": [[663, 847], [666, 903], [858, 893], [855, 838]],
    "Trụ sạc EV 2": [[1378, 784], [1388, 842], [1562, 812], [1548, 759]]
}


def order_quad_corners(
    corners: Union[List[List[float]], List[List[int]], np.ndarray],
    right_vec: Optional[np.ndarray] = None,
    up_vec: Optional[np.ndarray] = None,
    as_int: bool = False
) -> List[List[Union[int, float]]]:
    """Chuẩn hóa thứ tự 4 đỉnh tứ giác về dạng [Front-Left (TL), Rear-Left (BL), Rear-Right (BR), Front-Right (TR)]."""
    pts = np.asarray(corners, dtype=np.float32).reshape(-1, 2)
    if len(pts) != 4:
        return [[int(round(p[0])), int(round(p[1]))] if as_int else [float(p[0]), float(p[1])] for p in pts]

    if right_vec is None or up_vec is None:
        r_vec = np.array([1.0, 0.0], dtype=np.float32)
        u_vec = np.array([0.0, -1.0], dtype=np.float32)
    else:
        r_vec = np.asarray(right_vec, dtype=np.float32)
        r_norm = float(np.linalg.norm(r_vec))
        r_vec = r_vec / (r_norm + 1e-6)
        u_vec = np.asarray(up_vec, dtype=np.float32)
        u_norm = float(np.linalg.norm(u_vec))
        u_vec = u_vec / (u_norm + 1e-6)

    center = np.mean(pts, axis=0)
    rel = pts - center
    proj_r = rel @ r_vec
    proj_u = rel @ u_vec

    idx_by_r = np.argsort(proj_r)
    left_idxs = idx_by_r[:2]
    right_idxs = idx_by_r[2:]

    if proj_u[left_idxs[0]] >= proj_u[left_idxs[1]]:
        fl_idx, rl_idx = left_idxs[0], left_idxs[1]
    else:
        fl_idx, rl_idx = left_idxs[1], left_idxs[0]

    if proj_u[right_idxs[0]] >= proj_u[right_idxs[1]]:
        fr_idx, rr_idx = right_idxs[0], right_idxs[1]
    else:
        fr_idx, rr_idx = right_idxs[1], right_idxs[0]

    ordered = [pts[fl_idx], pts[rl_idx], pts[rr_idx], pts[fr_idx]]
    if as_int:
        return [[int(round(p[0])), int(round(p[1]))] for p in ordered]
    return [[float(p[0]), float(p[1])] for p in ordered]


def _normalize_min_area_rect(rect: Tuple) -> Tuple[Tuple[float, float], Tuple[float, float], float]:
    """Chuẩn hóa cv2.minAreaRect sao cho w >= h và góc nằm trong [-90, 90) độ."""
    (cx, cy), (w, h), angle = rect
    w, h, angle = float(w), float(h), float(angle)
    if w < h:
        w, h = h, w
        angle += 90.0
    while angle >= 90.0:
        angle -= 180.0
    while angle < -90.0:
        angle += 180.0
    return (float(cx), float(cy)), (w, h), angle


def _angle_diff_180(a1: float, a2: float) -> float:
    """Độ lệch góc tối thiểu (độ) giữa 2 đường thẳng (modulo 180°)."""
    d = abs(a1 - a2) % 180.0
    return 180.0 - d if d > 90.0 else d


def line_intersection(
    line1: Union[List[float], Tuple[float, ...], np.ndarray],
    line2: Union[List[float], Tuple[float, ...], np.ndarray]
) -> Optional[List[float]]:
    """Tìm giao điểm giải tích giữa 2 đường thẳng vô hạn tham số hóa [vx, vy, x0, y0]."""
    vx1, vy1, x1, y1 = line1[:4]
    vx2, vy2, x2, y2 = line2[:4]
    a1, b1 = vy1, -vx1
    c1 = vy1 * x1 - vx1 * y1
    a2, b2 = vy2, -vx2
    c2 = vy2 * x2 - vx2 * y2
    det = a1 * b2 - a2 * b1
    if abs(det) < 0.03:
        return None
    x = (c1 * b2 - c2 * b1) / det
    y = (a1 * c2 - a2 * c1) / det
    return [float(x), float(y)]


def fit_4lines_quad(
    mask: np.ndarray,
    k_sz: int = 9,
    offset_xy: Tuple[int, int] = (0, 0)
) -> Tuple[Optional[List[List[float]]], Optional[List[List[float]]], Optional[List[List[int]]]]:
    """Phân đoạn chu vi contour thành 4 cạnh phẳng, khớp 4 đường thẳng L2 và giải giao điểm."""
    k_dil = cv2.getStructuringElement(cv2.MORPH_RECT, (k_sz, k_sz))
    dil = cv2.dilate(mask, k_dil)
    cnts, _ = cv2.findContours(dil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None, None, None
    c = max(cnts, key=cv2.contourArea)
    ox, oy = offset_xy
    pts = c.reshape(-1, 2)
    if ox != 0 or oy != 0:
        pts = pts + np.array([ox, oy], dtype=pts.dtype)
    N = len(pts)
    if N < 20:
        return None, None, None

    c_shifted = pts.reshape(-1, 1, 2)
    peri = cv2.arcLength(c_shifted, True)
    approx_4 = None
    for f in np.linspace(0.015, 0.08, 30):
        app = cv2.approxPolyDP(c_shifted, f * peri, True)
        if len(app) == 4:
            approx_4 = app.reshape(-1, 2)
            break
    if approx_4 is None:
        rect = cv2.minAreaRect(c_shifted)
        box = cv2.boxPoints(rect)
        approx_4 = np.array(box, dtype=np.int32)

    c_with_idx = []
    for corner in approx_4:
        dists = np.hypot(pts[:, 0] - corner[0], pts[:, 1] - corner[1])
        c_with_idx.append((int(np.argmin(dists)), [int(corner[0]), int(corner[1])]))
    c_with_idx.sort(key=lambda x: x[0])
    corner_indices = [x[0] for x in c_with_idx]
    sorted_approx = [x[1] for x in c_with_idx]

    lines = []
    line_errs = []
    for k in range(4):
        idx_start = corner_indices[k]
        idx_end = corner_indices[(k + 1) % 4]
        length = (idx_end - idx_start) % N
        if length < 3:
            p1 = sorted_approx[k]
            p2 = sorted_approx[(k + 1) % 4]
            dv = np.array([p2[0] - p1[0], p2[1] - p1[1]], dtype=np.float32)
            dn = float(np.linalg.norm(dv)) + 1e-6
            lines.append([float(dv[0] / dn), float(dv[1] / dn), float(p1[0]), float(p1[1])])
            line_errs.append(999.0)
            continue
        indices = (idx_start + np.arange(length)) % N
        seg = pts[indices]
        n_seg = len(seg)
        trim = max(2, int(n_seg * 0.15)) if n_seg >= 10 else 0
        seg_trimmed = seg[trim:-trim] if trim > 0 else seg
        line = cv2.fitLine(seg_trimmed.astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01)
        vx_l, vy_l, x0_l, y0_l = float(line[0][0]), float(line[1][0]), float(line[2][0]), float(line[3][0])
        lines.append([vx_l, vy_l, x0_l, y0_l])
        err = float(np.mean(np.abs((seg_trimmed[:, 0] - x0_l) * vy_l - (seg_trimmed[:, 1] - y0_l) * vx_l)))
        line_errs.append(err / (len(seg_trimmed) ** 0.25 + 1e-6))

    centroid = np.mean(pts, axis=0)
    for k in [0, 1]:
        opp_k = (k + 2) % 4
        vx1, vy1, x0_1, y0_1 = lines[k]
        vx2, vy2, x0_2, y0_2 = lines[opp_k]
        is_horiz_pair = (abs(vx1) > abs(vy1)) and (abs(vx2) > abs(vy2))
        dot = min(1.0, max(0.0, abs(vx1 * vx2 + vy1 * vy2)))
        angle_deg = float(np.degrees(np.arccos(dot)))
        if (is_horiz_pair and angle_deg > 7.5) or (not is_horiz_pair and angle_deg > 18.0):
            if line_errs[k] <= line_errs[opp_k]:
                ref_line, tgt_idx = lines[k], opp_k
            else:
                ref_line, tgt_idx = lines[opp_k], k
            ref_v = np.array([ref_line[0], ref_line[1]])
            ref_p0 = np.array([ref_line[2], ref_line[3]])
            n = np.array([-ref_v[1], ref_v[0]])
            if np.dot(centroid - ref_p0, n) < 0:
                n = -n
            projs = np.dot(pts - ref_p0, n)
            furthest_pt = pts[int(np.argmax(projs))]
            lines[tgt_idx] = [float(ref_v[0]), float(ref_v[1]), float(furthest_pt[0]), float(furthest_pt[1])]

    corners = []
    for k in range(4):
        l_prev = lines[(k - 1) % 4]
        l_curr = lines[k]
        pt = line_intersection(l_prev, l_curr)
        seed = sorted_approx[k]
        if pt is None:
            pt = [float(seed[0]), float(seed[1])]
        else:
            dist = np.hypot(pt[0] - seed[0], pt[1] - seed[1])
            if dist > ANTI_NEEDLE_MAX_DIST:
                scale = ANTI_NEEDLE_CLAMP_RADIUS / dist
                pt[0] = seed[0] + (pt[0] - seed[0]) * scale
                pt[1] = seed[1] + (pt[1] - seed[1]) * scale
        corners.append(pt)

    min_x, min_y = np.min(pts, axis=0) - 40
    max_x, max_y = np.max(pts, axis=0) + 40
    for p in corners:
        if p[0] < min_x or p[0] > max_x or p[1] < min_y or p[1] > max_y:
            return order_quad_corners(sorted_approx), None, sorted_approx

    return order_quad_corners(corners), lines, sorted_approx


def _pick_first_outward_peak(
    profile: np.ndarray,
    offsets: np.ndarray,
    min_peak_ratio: float = 0.68,
    min_abs_peak: float = 10.0,
    valley_ratio: float = 0.45,
) -> int:
    """Chọn đỉnh năng lượng nét vẽ ĐẦU TIÊN theo chiều đi từ lòng ô ra ngoài (tăng offset)."""
    n = int(profile.size)
    if n == 0:
        return 0
    g_max = float(np.max(profile))
    if g_max < min_abs_peak:
        return int(np.argmax(profile))

    peak_thresh = max(min_abs_peak, g_max * min_peak_ratio)
    best_idx = -1
    best_val = -1e9
    saw_peak = False
    valley_len = 0

    for i in range(n):
        v = float(profile[i])
        if not saw_peak:
            if v >= peak_thresh:
                saw_peak = True
                best_idx = i
                best_val = v
                valley_len = 0
        else:
            if v >= best_val:
                best_idx = i
                best_val = v
                valley_len = 0
            elif v < best_val * valley_ratio:
                valley_len += 1
                if valley_len >= 4:
                    break
            else:
                valley_len = 0

    return best_idx if best_idx >= 0 else int(np.argmax(profile))


def fast_vectorized_edge_optimizer(
    base_lines: List[List[float]],
    energy_map: np.ndarray,
    seed_corners: Optional[List[List[int]]] = None,
    h_img: int = STD_HEIGHT,
    w_img: int = STD_WIDTH,
    energy_offset: Tuple[int, int] = (0, 0),
    ink_map: Optional[np.ndarray] = None,
) -> List[List[float]]:
    """Tối ưu hóa 4 đường biên ôm khít tim nét vẽ đen (có xoay góc nhỏ + mở rộng ra ngoài tới +14px)."""
    base_corners = []
    for k in range(4):
        pt = line_intersection(base_lines[(k - 1) % 4], base_lines[k])
        if pt is None and seed_corners is not None:
            pt = [float(seed_corners[k][0]), float(seed_corners[k][1])]
        base_corners.append(pt)

    if any(p is None for p in base_corners):
        return order_quad_corners(seed_corners) if seed_corners is not None else []

    quad_center = np.mean(np.array(base_corners, dtype=np.float32), axis=0)
    ex0, ey0 = energy_offset
    eh, ew = energy_map.shape[:2]

    candidate_offsets = np.linspace(-4.0, 14.0, 37, dtype=np.float32)
    angles_deg = np.array([-2.5, -1.75, -1.0, -0.5, 0.0, 0.5, 1.0, 1.75, 2.5], dtype=np.float32)
    t_samples = np.linspace(0.08, 0.92, 29, dtype=np.float32)
    q25_idx = 7

    shifted_lines = []
    for k in range(4):
        p1 = np.array(base_corners[k], dtype=np.float32)
        p2 = np.array(base_corners[(k + 1) % 4], dtype=np.float32)
        mid = 0.5 * (p1 + p2)
        v = p2 - p1
        v_len = float(np.linalg.norm(v)) + 1e-6
        v_dir = v / v_len

        n_out = np.array([-v_dir[1], v_dir[0]], dtype=np.float32)
        if float(np.dot(mid - quad_center, n_out)) < 0.0:
            n_out = -n_out

        best_score = -1e9
        best_line = [float(v_dir[0]), float(v_dir[1]), float(mid[0]), float(mid[1])]
        s_vals = (t_samples - 0.5) * v_len

        for da in angles_deg:
            rad = float(np.deg2rad(da))
            ca, sa = float(np.cos(rad)), float(np.sin(rad))
            vr = np.array([v_dir[0] * ca - v_dir[1] * sa, v_dir[0] * sa + v_dir[1] * ca], dtype=np.float32)
            nr = np.array([n_out[0] * ca - n_out[1] * sa, n_out[0] * sa + n_out[1] * ca], dtype=np.float32)

            base_seg = mid[None, :] + s_vals[:, None] * vr[None, :]
            grid = base_seg[None, :, :] + candidate_offsets[:, None, None] * nr[None, None, :]
            xs = np.clip(np.round(grid[:, :, 0] - ex0).astype(np.int32), 0, ew - 1)
            ys = np.clip(np.round(grid[:, :, 1] - ey0).astype(np.int32), 0, eh - 1)

            E = energy_map[ys, xs]
            mean_e = np.mean(E, axis=1)
            q25_e = np.partition(E, q25_idx, axis=1)[:, q25_idx]
            profile = mean_e + 0.45 * q25_e - 0.08 * np.maximum(0.0, -candidate_offsets) - 0.02 * np.abs(candidate_offsets)

            if ink_map is not None:
                ink_prof = np.mean(ink_map[ys, xs], axis=1)
                idx_opt = _pick_first_outward_peak(ink_prof, candidate_offsets)
            else:
                idx_opt = _pick_first_outward_peak(profile, candidate_offsets)

            cand_score = float(profile[idx_opt]) - 0.12 * abs(float(da))
            if cand_score > best_score:
                best_score = cand_score
                d_opt = float(candidate_offsets[idx_opt])
                p0 = mid + d_opt * nr
                best_line = [float(vr[0]), float(vr[1]), float(p0[0]), float(p0[1])]

        shifted_lines.append(best_line)

    corners = []
    for k in range(4):
        l_prev = shifted_lines[(k - 1) % 4]
        l_curr = shifted_lines[k]
        pt = line_intersection(l_prev, l_curr)
        if seed_corners is not None and pt is not None:
            seed = seed_corners[k]
            dist = np.hypot(pt[0] - seed[0], pt[1] - seed[1])
            if dist > ANTI_NEEDLE_MAX_DIST:
                scale = ANTI_NEEDLE_CLAMP_RADIUS / dist
                pt = [seed[0] + (pt[0] - seed[0]) * scale, seed[1] + (pt[1] - seed[1]) * scale]
        elif pt is None:
            if seed_corners is not None:
                pt = [float(seed_corners[k][0]), float(seed_corners[k][1])]
            else:
                pt = [float(base_corners[k][0]), float(base_corners[k][1])]
        corners.append(pt)

    return order_quad_corners(corners)


def evaluate_slot_enclosure(
    quad_pts: List[List[float]],
    ink_map: np.ndarray,
    energy_offset: Tuple[int, int] = (0, 0),
) -> Tuple[bool, float, Dict[str, Any]]:
    """Kiểm định 1 ô đỗ có thực sự BÁM VẠCH & BAO TRỌN Ô hay không."""
    pts = np.asarray(quad_pts, dtype=np.float32).reshape(-1, 2)
    if len(pts) != 4:
        return False, -1e9, {"reason": "not_quad"}

    hull = cv2.convexHull(pts.astype(np.float32))
    area = float(cv2.contourArea(pts))
    hull_area = float(cv2.contourArea(hull))
    if area < 15000.0 or hull_area <= 1e-3 or (area / hull_area) < 0.94:
        return False, -1e9, {"reason": "non_convex_or_tiny", "area": area}

    sides = [float(np.linalg.norm(pts[(k + 1) % 4] - pts[k])) for k in range(4)]
    if min(sides) < 85.0 or (max(sides) / (min(sides) + 1e-5)) > 2.6:
        return False, -1e9, {"reason": "bad_sides", "sides": sides}

    ex0, ey0 = energy_offset
    eh, ew = ink_map.shape[:2]
    center = np.mean(pts, axis=0)
    t_vals = np.linspace(0.08, 0.92, 31, dtype=np.float32)[:, None]
    band_offs = np.array([-2.0, -1.0, 0.0, 1.0, 2.0], dtype=np.float32)
    outer_offs = np.arange(5.0, 14.0, 1.5, dtype=np.float32)

    edge_covs: List[float] = []
    edge_inks: List[float] = []
    unenclosed_edges: List[int] = []

    for k in range(4):
        p1, p2 = pts[k], pts[(k + 1) % 4]
        mid = 0.5 * (p1 + p2)
        v = p2 - p1
        v_dir = v / (float(np.linalg.norm(v)) + 1e-6)
        n_out = np.array([-v_dir[1], v_dir[0]], dtype=np.float32)
        if float(np.dot(mid - center, n_out)) < 0.0:
            n_out = -n_out

        seg = (1.0 - t_vals) * p1 + t_vals * p2

        b_grid = seg[None, :, :] + band_offs[:, None, None] * n_out[None, None, :]
        bxs = np.clip(np.round(b_grid[:, :, 0] - ex0).astype(np.int32), 0, ew - 1)
        bys = np.clip(np.round(b_grid[:, :, 1] - ey0).astype(np.int32), 0, eh - 1)
        band_max = np.max(ink_map[bys, bxs], axis=0)

        cov = float(np.mean(band_max >= 7.0))
        cov_head = float(np.mean(band_max[:10] >= 7.0))
        cov_mid = float(np.mean(band_max[10:21] >= 7.0))
        cov_tail = float(np.mean(band_max[21:] >= 7.0))
        min_seg_cov = min(cov_head, cov_mid, cov_tail)
        mean_ink = float(np.mean(band_max))
        edge_covs.append(cov)
        edge_inks.append(mean_ink)

        o_grid = seg[None, :, :] + outer_offs[:, None, None] * n_out[None, None, :]
        oxs = np.clip(np.round(o_grid[:, :, 0] - ex0).astype(np.int32), 0, ew - 1)
        oys = np.clip(np.round(o_grid[:, :, 1] - ey0).astype(np.int32), 0, eh - 1)
        outer_prof = np.mean(ink_map[oys, oxs], axis=1)
        outer_max = float(np.max(outer_prof)) if outer_prof.size else 0.0

        is_unenclosed = (
            cov < 0.60
            or min_seg_cov < 0.45
            or (mean_ink < 9.5 and outer_max >= 18.0)
            or (mean_ink < 0.45 * outer_max and outer_max >= 22.0 and cov < 0.80)
        )
        if is_unenclosed:
            unenclosed_edges.append(k)

    min_cov = min(edge_covs)
    avg_cov = float(np.mean(edge_covs))
    avg_ink = float(np.mean(edge_inks))
    is_valid = (len(unenclosed_edges) == 0) and (min_cov >= 0.60) and (avg_cov >= 0.72)
    quality = avg_cov * 100.0 + min_cov * 60.0 + avg_ink * 1.2 - len(unenclosed_edges) * 80.0
    return is_valid, quality, {
        "area": area,
        "sides": sides,
        "min_cov": min_cov,
        "avg_cov": avg_cov,
        "avg_ink": avg_ink,
        "unenclosed_edges": unenclosed_edges,
    }


def validate_slots_group_consistency(
    slot_quads: Dict[str, List[List[float]]],
    slot_metrics: Dict[str, Dict[str, Any]],
) -> bool:
    """Kiểm tra tính nhất quán giữa cả 4 ô đỗ để loại bỏ trường hợp 1 ô bị co hụt/lẹm so với các ô còn lại."""
    if len(slot_quads) != 4:
        return False
    areas = [float(slot_metrics[k]["area"]) for k in slot_quads if k in slot_metrics]
    if len(areas) != 4:
        return False
    med_area = float(np.median(areas))
    if med_area <= 1e-3:
        return False
    for a in areas:
        ratio = a / med_area
        if ratio < 0.50 or ratio > 1.55:
            return False

    heights = []
    for pts in slot_quads.values():
        p = np.asarray(pts, dtype=np.float32)
        h_l = float(np.linalg.norm(p[1] - p[0]))
        h_r = float(np.linalg.norm(p[2] - p[3]))
        heights.append(0.5 * (h_l + h_r))
    med_h = float(np.median(heights))
    if med_h <= 1e-3:
        return False
    for h in heights:
        if (h / med_h) < 0.72 or (h / med_h) > 1.32:
            return False

    return True


OUTER_EDGE_INNER_REL = 0.60        # net vien trong phia trong >= 60% do manh canh hien tai
OUTER_EDGE_PEAK_OVER_FLOOR = 2.5   # va noi bat >= 2,5 lan nen (chong nhieu)


def expand_slots_to_outer_border(
    slot_quads: Dict[str, List[List[float]]],
    gx_roi: np.ndarray,
    gy_roi: np.ndarray,
    ink_roi: np.ndarray,
    energy_offset: Tuple[int, int] = (0, 0),
    right_vec: Optional[np.ndarray] = None,
    up_vec: Optional[np.ndarray] = None,
) -> Dict[str, List[List[float]]]:
    """Mở rộng 4 ô từ mép trong sang ĐÚNG ĐƯỜNG BAO NGOÀI của thanh viền nổi (Formex/viền kép)."""
    names = ["Slot 1", "Slot 2", "Slot 3", "Slot 4"]
    if len(slot_quads) != 4 or any(n not in slot_quads for n in names):
        return slot_quads

    ex0, ey0 = energy_offset
    eh, ew = gx_roi.shape[:2]
    if eh < 20 or ew < 20:
        return slot_quads

    quads = {n: np.asarray(slot_quads[n], dtype=np.float32) for n in names}

    max_edge_d: Dict[str, List[float]] = {n: [24.0, 24.0, 24.0, 24.0] for n in names}
    for i in range(3):
        a, b = quads[names[i]], quads[names[i + 1]]
        gap = min(
            float(np.linalg.norm(b[0] - a[3])),
            float(np.linalg.norm(b[1] - a[2])),
        )
        cap = max(6.0, min(24.0, gap * 0.42))
        max_edge_d[names[i]][2] = cap
        max_edge_d[names[i + 1]][0] = cap

    offsets = np.linspace(0.0, 24.0, 49, dtype=np.float32)
    t_vals = np.linspace(0.14, 0.86, 29, dtype=np.float32)[:, None]
    q25_idx = 7

    detected_d: Dict[Tuple[str, int], Optional[float]] = {}
    edge_infos: Dict[Tuple[str, int], Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    inward_prof: Dict[Tuple[str, int], Tuple[np.ndarray, float]] = {}   # 22/12: (gn_mean phia TRONG theo offsets, gn tai canh)

    for n in names:
        p = quads[n]
        c = np.mean(p, axis=0)
        for k in range(4):
            p1, p2 = p[k], p[(k + 1) % 4]
            v = p2 - p1
            vd = v / (float(np.linalg.norm(v)) + 1e-6)
            n_out = np.array([-vd[1], vd[0]], dtype=np.float32)
            if float(np.dot(0.5 * (p1 + p2) - c, n_out)) < 0.0:
                n_out = -n_out

            cap_d = max_edge_d[n][k]
            offs = offsets[offsets <= cap_d]
            if offs.size < 18:
                detected_d[(n, k)] = None
                edge_infos[(n, k)] = (p1, p2, vd, n_out)
                continue

            seg = (1.0 - t_vals) * p1 + t_vals * p2
            grid = seg[None, :, :] + offs[:, None, None] * n_out[None, None, :]
            xs = np.clip(np.round(grid[:, :, 0] - ex0).astype(np.int32), 0, ew - 1)
            ys = np.clip(np.round(grid[:, :, 1] - ey0).astype(np.int32), 0, eh - 1)

            gn = np.abs(gx_roi[ys, xs] * n_out[0] + gy_roi[ys, xs] * n_out[1])
            gn_mean = np.mean(gn, axis=1)

            grid_in = seg[None, :, :] - offsets[:, None, None] * n_out[None, None, :]
            xs_in = np.clip(np.round(grid_in[:, :, 0] - ex0).astype(np.int32), 0, ew - 1)
            ys_in = np.clip(np.round(grid_in[:, :, 1] - ey0).astype(np.int32), 0, eh - 1)
            gn_in_mean = np.mean(np.abs(gx_roi[ys_in, xs_in] * n_out[0] + gy_roi[ys_in, xs_in] * n_out[1]), axis=1)
            inward_prof[(n, k)] = (gn_in_mean, float(np.max(gn_mean[offs <= 2.0])))
            gn_q25 = np.partition(gn, q25_idx, axis=1)[:, q25_idx]
            ink_mean = np.mean(ink_roi[ys, xs], axis=1)
            score_p = 0.65 * gn_mean + 0.35 * gn_q25 + 0.40 * ink_mean

            inner_mask = offs <= 4.0
            inner_gn_max = float(np.max(gn_mean[inner_mask])) if np.any(inner_mask) else 20.0

            outer_mask = (offs >= 8.5) & (offs <= min(cap_d, 22.0))
            best_d: Optional[float] = None
            if np.any(outer_mask):
                out_idxs = np.where(outer_mask)[0]
                idx_best = int(out_idxs[int(np.argmax(score_p[out_idxs]))])
                cand_d = float(offs[idx_best])
                cand_gn_mean = float(gn_mean[idx_best])
                cand_gn_q25 = float(gn_q25[idx_best])
                mid_mask = (offs >= 3.0) & (offs <= cand_d - 2.5)
                mid_min = float(np.min(gn_mean[mid_mask])) if np.any(mid_mask) else 0.0

                if (
                    cand_gn_mean >= max(10.0, 0.22 * inner_gn_max)
                    and cand_gn_q25 >= 5.0
                    and cand_gn_mean >= mid_min * 1.35 + 4.0
                ):
                    best_d = cand_d

            detected_d[(n, k)] = best_d
            edge_infos[(n, k)] = (p1, p2, vd, n_out)

    valid_ds = [d for d in detected_d.values() if d is not None]
    if len(valid_ds) < 8:
        return slot_quads

    v_ds = [detected_d[(n, k)] for n in names for k in (0, 2) if detected_d[(n, k)] is not None]
    h_ds = [detected_d[(n, k)] for n in names for k in (1, 3) if detected_d[(n, k)] is not None]
    med_all = float(np.median(valid_ds))
    med_v = float(np.median(v_ds)) if v_ds else med_all
    med_h = float(np.median(h_ds)) if h_ds else med_all

    expanded: Dict[str, List[List[float]]] = {}
    for n in names:
        lines = []
        for k in range(4):
            p1, p2, vd, n_out = edge_infos[(n, k)]
            ref_med = med_v if k in (0, 2) else med_h
            d = detected_d[(n, k)]
            if d is None or d < ref_med * 0.65 or d > ref_med * 1.45:
                d = ref_med
            # 22/12/2026: canh DA nam tren vien ngoai (phia trong cach ~ref_med co net vien trong) -> khong no them
            gn_in_mean, gn_here = inward_prof[(n, k)]
            in_mask = (offsets >= ref_med * 0.6) & (offsets <= ref_med * 1.5)
            # Do thuc: canh that o vien ngoai -> dinh phia trong 52,6 / nen 6,7 (7,8x), = 0,97 do manh canh;
            # nhieu sigma 5 -> dinh 12,5-15 / nen 9,4-10 (~1,4x) -> KHONG duoc coi la net vien trong.
            if np.any(in_mask) and gn_here >= 10.0:
                in_peak = float(np.max(gn_in_mean[in_mask]))
                in_floor = float(np.percentile(gn_in_mean, 30))
                if in_peak >= max(10.0, OUTER_EDGE_INNER_REL * gn_here) and in_peak >= OUTER_EDGE_PEAK_OVER_FLOOR * in_floor:
                    d = 0.0
            d = min(d, max_edge_d[n][k])
            mid = 0.5 * (p1 + p2) + d * n_out
            lines.append([float(vd[0]), float(vd[1]), float(mid[0]), float(mid[1])])

        corners = []
        for k in range(4):
            pt = line_intersection(lines[(k - 1) % 4], lines[k])
            if pt is None:
                pt = [float(quads[n][k][0]), float(quads[n][k][1])]
            corners.append(pt)
        expanded[n] = order_quad_corners(corners, right_vec=right_vec, up_vec=up_vec)

    return expanded


def evaluate_shifted_quad_energy(
    base_lines: List[List[float]],
    deltas: np.ndarray,
    energy_map: np.ndarray,
    h_img: int = STD_HEIGHT,
    w_img: int = STD_WIDTH,
    seed_corners: Optional[List[List[int]]] = None,
    M: int = 25,
    energy_offset: Tuple[int, int] = (0, 0)
) -> float:
    """Tính tích phân năng lượng nét vẽ dọc theo 4 cạnh sau khi dịch chuyển."""
    base_corners: List[List[float]] = []
    for k in range(4):
        bpt = line_intersection(base_lines[(k - 1) % 4], base_lines[k])
        base_corners.append(bpt if bpt is not None else [0.0, 0.0])

    shifted_lines = []
    for k in range(4):
        vx, vy, x0, y0 = base_lines[k]
        nx, ny = -vy, vx
        shifted_lines.append([vx, vy, x0 + float(deltas[k]) * nx, y0 + float(deltas[k]) * ny])

    corners = []
    for k in range(4):
        l_prev = shifted_lines[(k - 1) % 4]
        l_curr = shifted_lines[k]
        pt = line_intersection(l_prev, l_curr)
        if pt is None:
            return -1e6
        if seed_corners is not None:
            seed = seed_corners[k]
            dist = np.hypot(pt[0] - seed[0], pt[1] - seed[1])
            if dist > ANTI_NEEDLE_MAX_DIST:
                scale = ANTI_NEEDLE_CLAMP_RADIUS / dist
                pt = [seed[0] + (pt[0] - seed[0]) * scale, seed[1] + (pt[1] - seed[1]) * scale]
        if pt[0] < -50 or pt[0] > w_img + 50 or pt[1] < -50 or pt[1] > h_img + 50:
            return -1e6
        corners.append(pt)

    ex0, ey0 = energy_offset
    eh, ew = energy_map.shape[:2]
    total_energy = 0.0
    t_vals = np.linspace(0.12, 0.88, M)
    for k in range(4):
        p1 = corners[k]
        p2 = corners[(k + 1) % 4]
        xs = (1 - t_vals) * p1[0] + t_vals * p2[0] - ex0
        ys = (1 - t_vals) * p1[1] + t_vals * p2[1] - ey0
        xs = np.clip(np.round(xs).astype(np.int32), 0, ew - 1)
        ys = np.clip(np.round(ys).astype(np.int32), 0, eh - 1)
        total_energy += float(np.mean(energy_map[ys, xs]))
    return total_energy


def train_optimize_lines_1000_epochs(
    base_lines: List[List[float]],
    energy_map: np.ndarray,
    h_img: int = STD_HEIGHT,
    w_img: int = STD_WIDTH,
    seed_corners: Optional[List[List[int]]] = None,
    epochs: int = 80,
    energy_offset: Tuple[int, int] = (0, 0)
) -> List[List[float]]:
    """Tối ưu hóa các cạnh bằng lặp Gradient Ascent (Hỗ trợ tương thích ngược)."""
    deltas = np.zeros(4, dtype=np.float32)
    v = np.zeros(4, dtype=np.float32)
    beta = 0.9
    lr_base = 0.10
    eps = 0.2

    for ep in range(epochs):
        lr = lr_base * 0.5 * (1.0 + np.cos(np.pi * ep / epochs))
        base_e = evaluate_shifted_quad_energy(
            base_lines, deltas, energy_map, h_img, w_img, seed_corners, energy_offset=energy_offset
        )
        grad = np.zeros(4, dtype=np.float32)
        for k in range(4):
            d_plus = deltas.copy()
            d_plus[k] += eps
            e_plus = evaluate_shifted_quad_energy(
                base_lines, d_plus, energy_map, h_img, w_img, seed_corners, energy_offset=energy_offset
            )
            grad[k] = (e_plus - base_e) / eps

        v = beta * v + (1 - beta) * grad
        deltas = np.clip(deltas + lr * v, -5.0, 5.0)

    base_corners: List[List[float]] = []
    for k in range(4):
        bpt = line_intersection(base_lines[(k - 1) % 4], base_lines[k])
        base_corners.append(bpt if bpt is not None else [0.0, 0.0])

    shifted_lines = []
    for k in range(4):
        vx, vy, x0, y0 = base_lines[k]
        nx, ny = -vy, vx
        shifted_lines.append([vx, vy, x0 + float(deltas[k]) * nx, y0 + float(deltas[k]) * ny])
    corners = []
    for k in range(4):
        l_prev = shifted_lines[(k - 1) % 4]
        l_curr = shifted_lines[k]
        pt = line_intersection(l_prev, l_curr)
        if seed_corners is not None and pt is not None:
            seed = seed_corners[k]
            dist = np.hypot(pt[0] - seed[0], pt[1] - seed[1])
            if dist > ANTI_NEEDLE_MAX_DIST:
                scale = ANTI_NEEDLE_CLAMP_RADIUS / dist
                pt = [seed[0] + (pt[0] - seed[0]) * scale, seed[1] + (pt[1] - seed[1]) * scale]
        elif pt is None:
            if seed_corners is not None:
                pt = [float(seed_corners[k][0]), float(seed_corners[k][1])]
            else:
                pt = [float(base_corners[k][0]), float(base_corners[k][1])]
        corners.append(pt)

    return order_quad_corners(corners)


def compute_p_orientation_vector(
    f1080: np.ndarray,
    best_cands: List[Tuple],
    hsv_precomputed: Optional[np.ndarray] = None,
    gray_precomputed: Optional[np.ndarray] = None
) -> Tuple[np.ndarray, np.ndarray]:
    """Xác định vector hướng u_P (từ chân lên đầu chữ P) và vector bảo toàn V_(1->4)."""
    vecs = []
    h_img, w_img = f1080.shape[:2]
    gray = gray_precomputed if gray_precomputed is not None else cv2.cvtColor(f1080, cv2.COLOR_BGR2GRAY)

    for c in best_cands:
        stat = c[4]
        wb, hb = int(stat[cv2.CC_STAT_WIDTH]), int(stat[cv2.CC_STAT_HEIGHT])
        cx, cy = int(c[0]), int(c[1])

        cw = max(25, int(wb * 0.30))
        ch = max(25, int(hb * 0.30))
        x1 = max(0, cx - cw)
        y1 = max(0, cy - ch)
        x2 = min(w_img, cx + cw)
        y2 = min(h_img, cy + ch)

        if y2 - y1 < 10 or x2 - x1 < 10:
            continue

        crop_hsv = (
            hsv_precomputed[y1:y2, x1:x2]
            if hsv_precomputed is not None
            else cv2.cvtColor(f1080[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
        )
        if crop_hsv.size == 0 or crop_hsv.shape[0] < 10 or crop_hsv.shape[1] < 10:
            continue

        blue_mask = (
            (crop_hsv[:, :, 0] >= BLUE_HUE_MIN) &
            (crop_hsv[:, :, 0] <= BLUE_HUE_MAX) &
            (crop_hsv[:, :, 1] >= BLUE_SAT_MIN) &
            (crop_hsv[:, :, 2] <= BLUE_VAL_MAX)
        )
        pts_non_zero = cv2.findNonZero(blue_mask.astype(np.uint8))

        if pts_non_zero is not None and len(pts_non_zero) >= 20:
            xb_p, yb_p, wb_p, hb_p = cv2.boundingRect(pts_non_zero)
            pts_2d = pts_non_zero.reshape(-1, 2)
            vx = float(np.mean(pts_2d[:, 0])) - (xb_p + wb_p / 2.0)
            vy = float(np.mean(pts_2d[:, 1])) - (yb_p + hb_p / 2.0)
            vecs.append([vx, vy])
        else:
            c_gray = gray[y1:y2, x1:x2]
            bg_local = float(np.percentile(c_gray, 80))
            dark_mask = (c_gray < min(130.0, bg_local - 28.0)).astype(np.uint8)
            pts_dark = cv2.findNonZero(dark_mask)
            if pts_dark is not None and len(pts_dark) >= 20:
                xb_p, yb_p, wb_p, hb_p = cv2.boundingRect(pts_dark)
                pts_dark_2d = pts_dark.reshape(-1, 2)
                vx = float(np.mean(pts_dark_2d[:, 0])) - (xb_p + wb_p / 2.0)
                vy = float(np.mean(pts_dark_2d[:, 1])) - (yb_p + hb_p / 2.0)
                vecs.append([vx, vy])

    if vecs:
        med_vx = float(np.median([v[0] for v in vecs]))
        med_vy = float(np.median([v[1] for v in vecs]))
        norm = np.hypot(med_vx, med_vy) + 1e-6
        u_P = np.array([med_vx / norm, med_vy / norm], dtype=np.float32)
    else:
        u_P = np.array([0.0, -1.0], dtype=np.float32)

    v_1_to_4 = np.array([-u_P[1], u_P[0]], dtype=np.float32)
    return u_P, v_1_to_4


SLOT_RESCUE_MAX_WEAK_EDGES = 1
SLOT_RESCUE_MIN_COV = 0.55
SLOT_RESCUE_MIN_AVG_COV = 0.85
SLOT_RESCUE_AREA_RATIO = (0.80, 1.25)


def rescue_slot_by_group(metrics: Dict[str, Any], valid_metrics: List[Dict[str, Any]]) -> bool:
    """22/12/2026: chap nhan o thu 4 bi loai chi vi DUNG 1 canh 'chua bao kin' khi 3 o kia hop le:
    do phu cac canh van tot va dien tich tuong duong nhom. Kiem tra nhom (validate_slots_group_consistency) van chay sau do."""
    if not isinstance(metrics, dict) or len(valid_metrics) < 3:
        return False
    weak = metrics.get("unenclosed_edges") or []
    if len(weak) > SLOT_RESCUE_MAX_WEAK_EDGES:
        return False
    if float(metrics.get("min_cov", 0.0)) < SLOT_RESCUE_MIN_COV or float(metrics.get("avg_cov", 0.0)) < SLOT_RESCUE_MIN_AVG_COV:
        return False
    areas = [float(m.get("area", 0.0)) for m in valid_metrics if isinstance(m, dict) and m.get("area")]
    if len(areas) < 3 or not metrics.get("area"):
        return False
    ratio = float(metrics["area"]) / float(np.median(areas))
    return SLOT_RESCUE_AREA_RATIO[0] <= ratio <= SLOT_RESCUE_AREA_RATIO[1]


def train_and_detect_1000x(
    frame: np.ndarray,
    method: str = "fast",
    epochs: int = 80
) -> Dict[str, List[List[int]]]:
    """Thuật toán AI nhận diện vạn năng đa góc độ & Tối ưu hóa siêu tốc."""
    if frame is None:
        return {}

    h_orig, w_orig = frame.shape[:2]
    scale_x = w_orig / float(STD_WIDTH)
    scale_y = h_orig / float(STD_HEIGHT)

    if w_orig == STD_WIDTH and h_orig == STD_HEIGHT:
        f1080 = frame
    else:
        f1080 = cv2.resize(frame, (STD_WIDTH, STD_HEIGHT), interpolation=cv2.INTER_LINEAR)

    gray = cv2.cvtColor(f1080, cv2.COLOR_BGR2GRAY)
    blue_ch = f1080[:, :, 0]

    half_w, half_h = STD_WIDTH // 2, STD_HEIGHT // 2
    f_half = cv2.resize(f1080, (half_w, half_h), interpolation=cv2.INTER_LINEAR)
    hsv_h = cv2.cvtColor(f_half, cv2.COLOR_BGR2HSV)
    gray_h = cv2.cvtColor(f_half, cv2.COLOR_BGR2GRAY)

    h_ch, s_ch, v_ch = hsv_h[:, :, 0], hsv_h[:, :, 1], hsv_h[:, :, 2]
    is_wood_table_h = (
        (((h_ch <= WOOD_HUE_LOW_MAX) | (h_ch >= WOOD_HUE_HIGH_MIN)) & (s_ch >= WOOD_SAT_MIN)) |
        ((h_ch <= WOOD_WARM_HUE_MAX) & (s_ch >= WOOD_WARM_SAT_MIN))
    )
    mask_blue_h = (
        (h_ch >= BLUE_HUE_MIN) &
        (h_ch <= BLUE_HUE_MAX) &
        (s_ch >= BLUE_SAT_MIN) &
        (v_ch <= BLUE_VAL_MAX)
    )

    otsu_val, _ = cv2.threshold(gray_h, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    paper_thresh = max(42, min(150, int(otsu_val * 0.88)))
    paper_bin_h = (gray_h > paper_thresh).astype(np.uint8) * 255
    paper_bin_h[is_wood_table_h] = 0

    k_paper = cv2.getStructuringElement(cv2.MORPH_RECT, (13, 13))
    paper_closed_h = cv2.morphologyEx(paper_bin_h, cv2.MORPH_CLOSE, k_paper)
    n_p, l_p, s_p, _ = cv2.connectedComponentsWithStats(paper_closed_h)

    if n_p <= 1:
        return {}

    best_p = 1 + int(np.argmax(s_p[1:, cv2.CC_STAT_AREA]))
    paper_mask_h = (l_p == best_p).astype(np.uint8) * 255
    px_h, py_h, pw_h, ph_h = (
        int(s_p[best_p, cv2.CC_STAT_LEFT]),
        int(s_p[best_p, cv2.CC_STAT_TOP]),
        int(s_p[best_p, cv2.CC_STAT_WIDTH]),
        int(s_p[best_p, cv2.CC_STAT_HEIGHT]),
    )

    gray_paper = gray_h[py_h:py_h + ph_h, px_h:px_h + pw_h]
    blue_paper = f_half[py_h:py_h + ph_h, px_h:px_h + pw_h, 0]
    pmask_roi = paper_mask_h[py_h:py_h + ph_h, px_h:px_h + pw_h]
    wood_roi = is_wood_table_h[py_h:py_h + ph_h, px_h:px_h + pw_h]
    blue_roi = mask_blue_h[py_h:py_h + ph_h, px_h:px_h + pw_h]

    k_grad = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    grad_roi_raw = np.maximum(
        cv2.morphologyEx(gray_paper, cv2.MORPH_GRADIENT, k_grad),
        cv2.morphologyEx(blue_paper, cv2.MORPH_GRADIENT, k_grad),
    )
    pm_vals = gray_paper[pmask_roi > 0]
    paper_med = float(np.median(pm_vals)) if pm_vals.size >= 100 else 150.0
    lum_gain = float(np.clip(150.0 / max(paper_med, 38.0), 1.0, 2.4)) if paper_med < 140.0 else 1.0
    if lum_gain > 1.02:
        grad_roi = np.clip(grad_roi_raw.astype(np.float32) * lum_gain, 0.0, 255.0).astype(np.uint8)
    else:
        grad_roi = grad_roi_raw
    grad_roi[pmask_roi == 0] = 0

    best_cands = []
    best_score = -1e9
    best_p_cnt = 0
    best_res = 1e9
    best_spacing_var = 1e9
    best_ls_roi = None

    min_area_h, max_area_h = CAND_MIN_AREA // 4, CAND_MAX_AREA // 4
    min_dim_h, max_dim_h = CAND_MIN_DIM // 2, CAND_MAX_DIM // 2
    min_short_h = 37.5

    configs = [
        (12, 5), (10, 5), (12, 7), (10, 7), (8, 7), (6, 9), (14, 5), (16, 5)
    ]
    lines_mask_cache: Dict[int, np.ndarray] = {}

    for g_th, k_sz in configs:
        lines_mask = lines_mask_cache.get(g_th)
        if lines_mask is None:
            lines_mask = (grad_roi > g_th).astype(np.uint8) * 255
            lines_mask_cache[g_th] = lines_mask

        k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (k_sz, k_sz))
        lines_closed = cv2.morphologyEx(lines_mask, cv2.MORPH_CLOSE, k_close)

        interior_roi = np.zeros_like(gray_paper)
        interior_roi[(pmask_roi == 255) & (lines_closed == 0)] = 255
        n_s, l_s, s_s, cents_s = cv2.connectedComponentsWithStats(interior_roi)

        cands = []
        for i in range(1, n_s):
            area = int(s_s[i, cv2.CC_STAT_AREA])
            w = int(s_s[i, cv2.CC_STAT_WIDTH])
            h = int(s_s[i, cv2.CC_STAT_HEIGHT])
            if not (min_area_h < area < max_area_h and min_dim_h < w < max_dim_h and min_dim_h < h < max_dim_h):
                continue

            aspect = max(w, h) / (min(w, h) + 1e-5)
            if aspect >= CAND_MAX_ASPECT:
                continue

            xb, yb = int(s_s[i, cv2.CC_STAT_LEFT]), int(s_s[i, cv2.CC_STAT_TOP])
            if float(np.mean(wood_roi[yb:yb + h, xb:xb + w])) > 0.35:
                continue

            mask_i_local = (l_s[yb:yb + h, xb:xb + w] == i).astype(np.uint8) * 255
            cnts_i, _ = cv2.findContours(mask_i_local, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not cnts_i:
                continue
            c_i = max(cnts_i, key=cv2.contourArea)
            rect_i = cv2.minAreaRect(c_i)
            short_edge = min(rect_i[1])
            long_edge = max(rect_i[1])
            if short_edge < min_short_h or (long_edge / (short_edge + 1e-5)) > 3.8:
                continue
            hull_area = cv2.contourArea(cv2.convexHull(c_i))
            if (area / (hull_area + 1e-5)) < 0.55:
                continue

            mx = max(6, int(w * 0.18))
            my = max(6, int(h * 0.18))
            x1_c, y1_c = xb + mx, yb + my
            x2_c, y2_c = xb + w - mx, yb + h - my
            has_p = False
            p_ink_cnt = 0
            if (x2_c - x1_c) >= 12 and (y2_c - y1_c) >= 12:
                blue_cnt_h = int(np.count_nonzero(blue_roi[y1_c:y2_c, x1_c:x2_c]))
                if 15 <= blue_cnt_h <= 1800:
                    has_p = True
                    p_ink_cnt = blue_cnt_h * 4
                else:
                    core_g = gray_paper[y1_c:y2_c, x1_c:x2_c]
                    bg_core = float(np.percentile(core_g, 80))
                    if bg_core >= 35.0:
                        dark_m = (core_g < (bg_core - max(12.0, bg_core * 0.16))).astype(np.uint8)
                        dark_cnt_h = int(np.count_nonzero(dark_m))
                        p_ink_cnt = dark_cnt_h * 4
                        if 25 <= dark_cnt_h <= min(1800, int(core_g.size * 0.18)):
                            n_g, _, st_g, _ = cv2.connectedComponentsWithStats(dark_m)
                            if n_g > 1:
                                bg_idx = 1 + int(np.argmax(st_g[1:, cv2.CC_STAT_AREA]))
                                ga = int(st_g[bg_idx, cv2.CC_STAT_AREA])
                                gw = int(st_g[bg_idx, cv2.CC_STAT_WIDTH])
                                gh = int(st_g[bg_idx, cv2.CC_STAT_HEIGHT])
                                if ga >= 20 and max(gw, gh) >= 11:
                                    g_asp = min(gw, gh) / (max(gw, gh) + 1e-5)
                                    g_fill = ga / float(gw * gh + 1e-5)
                                    if g_asp >= 0.20 and g_fill <= 0.85:
                                        has_p = True

            cx_glob = float((cents_s[i][0] + px_h) * 2.0)
            cy_glob = float((cents_s[i][1] + py_h) * 2.0)
            stat_glob = s_s[i].copy()
            stat_glob[cv2.CC_STAT_LEFT] = (stat_glob[cv2.CC_STAT_LEFT] + px_h) * 2
            stat_glob[cv2.CC_STAT_TOP] = (stat_glob[cv2.CC_STAT_TOP] + py_h) * 2
            stat_glob[cv2.CC_STAT_WIDTH] *= 2
            stat_glob[cv2.CC_STAT_HEIGHT] *= 2
            stat_glob[cv2.CC_STAT_AREA] *= 4
            cands.append((cx_glob, cy_glob, i, area * 4, stat_glob, l_s, has_p, p_ink_cnt, (xb, yb, w, h)))

        if len(cands) >= 4:
            cands_eval = sorted(cands, key=lambda x: (x[6], x[3]), reverse=True)[:10] if len(cands) > 10 else cands
            for subset in itertools.combinations(cands_eval, 4):
                areas = [s[3] for s in subset]
                if max(areas) / (min(areas) + 1e-5) > 2.5:
                    continue
                pts_sub = np.array([[s[0], s[1]] for s in subset], dtype=np.float32)
                line = cv2.fitLine(pts_sub, cv2.DIST_L2, 0, 0.01, 0.01)
                vx, vy, x0, y0 = float(line[0][0]), float(line[1][0]), float(line[2][0]), float(line[3][0])
                res = float(sum(abs((s[0] - x0) * vy - (s[1] - y0) * vx) for s in subset))
                projs = sorted(float(s[0] * vx + s[1] * vy) for s in subset)
                diffs = np.diff(projs)
                spacing_var = float(np.std(diffs) / (np.mean(diffs) + 1e-5))
                p_cnt = sum(1 for s in subset if s[6])
                p_bonus = p_cnt * 100.0
                score = (1000.0 / (1.0 + res * 0.1 + spacing_var * 20.0)) + p_bonus
                if score > best_score:
                    best_score = score
                    best_p_cnt = p_cnt
                    best_res = res
                    best_spacing_var = spacing_var
                    best_cands = list(subset)
                    best_ls_roi = l_s

            if (
                best_res < 55.0
                and best_spacing_var < 0.16
                and ((best_p_cnt >= 4 and best_score >= 560.0) or (best_p_cnt >= 3 and best_score >= 520.0))
            ):
                break
        elif len(cands) > len(best_cands) and best_score < 0:
            best_cands = cands
            best_ls_roi = l_s

    if len(best_cands) < 2:
        return {}

    u_P = np.array([0.0, -1.0], dtype=np.float32)
    v_1_to_4 = np.array([1.0, 0.0], dtype=np.float32)
    if len(best_cands) == 4:
        pts_c4 = np.array([[c[0], c[1]] for c in best_cands], dtype=np.float32)
        row_line = cv2.fitLine(pts_c4, cv2.DIST_L2, 0, 0.01, 0.01)
        row_dir = np.array([float(row_line[0][0]), float(row_line[1][0])], dtype=np.float32)
        row_dir /= (float(np.linalg.norm(row_dir)) + 1e-6)
        n_cand = np.array([row_dir[1], -row_dir[0]], dtype=np.float32)
        if n_cand[1] > 0:
            n_cand = -n_cand
        raw_u_P, _ = compute_p_orientation_vector(f1080, best_cands, hsv_precomputed=None, gray_precomputed=gray)
        dot_p = float(np.dot(raw_u_P, n_cand))
        u_P = -n_cand if dot_p < -0.25 else n_cand
        v_1_to_4 = np.array([-u_P[1], u_P[0]], dtype=np.float32)
        sorted_cands = sorted(best_cands, key=lambda c: c[0] * v_1_to_4[0] + c[1] * v_1_to_4[1])
    else:
        xs = [c[0] for c in best_cands]
        ys = [c[1] for c in best_cands]
        dx = max(xs) - min(xs)
        dy = max(ys) - min(ys)
        if dy > 1.25 * dx:
            sorted_cands = sorted(best_cands, key=lambda c: c[1])
        elif dx > 1.25 * dy:
            sorted_cands = sorted(best_cands, key=lambda c: c[0])
        else:
            sorted_cands = sorted(best_cands, key=lambda c: c[0] + c[1])

    ex1 = max(0, min(int(c[4][cv2.CC_STAT_LEFT]) for c in sorted_cands[:4]) - 50)
    ey1 = max(0, min(int(c[4][cv2.CC_STAT_TOP]) for c in sorted_cands[:4]) - 50)
    ex2 = min(STD_WIDTH, max(int(c[4][cv2.CC_STAT_LEFT] + c[4][cv2.CC_STAT_WIDTH]) for c in sorted_cands[:4]) + 50)
    ey2 = min(STD_HEIGHT, max(int(c[4][cv2.CC_STAT_TOP] + c[4][cv2.CC_STAT_HEIGHT]) for c in sorted_cands[:4]) + 50)

    gray_e = gray[ey1:ey2, ex1:ex2]
    blue_e = blue_ch[ey1:ey2, ex1:ex2]
    pmask_e = cv2.resize(
        paper_mask_h[ey1 // 2:(ey2 + 1) // 2, ex1 // 2:(ex2 + 1) // 2],
        (ex2 - ex1, ey2 - ey1),
        interpolation=cv2.INTER_NEAREST,
    )
    gray_ef = gray_e.astype(np.float32)
    blue_ef = blue_e.astype(np.float32)
    ink_sharp = np.clip(cv2.GaussianBlur(gray_ef, (31, 31), 0) - gray_ef, 0.0, 255.0)
    ink_sharp[pmask_e == 0] = 0.0
    ink_wide = np.maximum(
        np.clip(cv2.boxFilter(gray_ef, -1, (55, 55)) - gray_ef, 0.0, 255.0),
        np.clip(cv2.boxFilter(blue_ef, -1, (55, 55)) - blue_ef, 0.0, 255.0),
    )
    if lum_gain > 1.02:
        ink_enclosure = np.clip(np.maximum(ink_sharp, ink_wide) * lum_gain, 0.0, 255.0)
    else:
        ink_enclosure = np.maximum(ink_sharp, ink_wide)
    ink_enclosure[pmask_e == 0] = 0.0
    ink_map = ink_sharp

    gx16 = cv2.Sobel(gray_e, cv2.CV_16S, 1, 0, ksize=3)
    gy16 = cv2.Sobel(gray_e, cv2.CV_16S, 0, 1, ksize=3)
    g_mag = cv2.addWeighted(cv2.convertScaleAbs(gx16), 0.5, cv2.convertScaleAbs(gy16), 0.5, 0).astype(np.float32)
    energy_map = cv2.GaussianBlur(0.78 * ink_sharp + 0.22 * g_mag, (3, 3), 0)
    energy_map[pmask_e == 0] = 0.0

    detected_1080: Dict[str, List[List[float]]] = {}
    slot_metrics: Dict[str, Dict[str, Any]] = {}
    rejected_slots: Dict[str, Tuple[List[List[float]], Dict[str, Any]]] = {}
    for idx, cand in enumerate(sorted_cands[:4]):
        name = f"Slot {idx + 1}"
        lbl = cand[2]
        l_s_curr = cand[5] if len(cand) > 5 else best_ls_roi
        xb_loc, yb_loc, w_loc, h_loc = cand[8]

        pad = 6
        lx1 = max(0, xb_loc - pad)
        ly1 = max(0, yb_loc - pad)
        lx2 = min(pw_h, xb_loc + w_loc + pad)
        ly2 = min(ph_h, yb_loc + h_loc + pad)
        mask_local_h = (l_s_curr[ly1:ly2, lx1:lx2] == lbl).astype(np.uint8) * 255
        mask_local = (
            cv2.resize(
                mask_local_h,
                ((lx2 - lx1) * 2, (ly2 - ly1) * 2),
                interpolation=cv2.INTER_LINEAR,
            ) >= 128
        ).astype(np.uint8) * 255

        init_quad, base_lines, seed_corners = fit_4lines_quad(
            mask_local, k_sz=9, offset_xy=((px_h + lx1) * 2, (py_h + ly1) * 2)
        )

        if base_lines is not None:
            if method == "fast":
                corners = fast_vectorized_edge_optimizer(
                    base_lines, energy_map, seed_corners=seed_corners,
                    h_img=STD_HEIGHT, w_img=STD_WIDTH, energy_offset=(ex1, ey1),
                    ink_map=ink_map,
                )
            else:
                corners = train_optimize_lines_1000_epochs(
                    base_lines, energy_map, STD_HEIGHT, STD_WIDTH,
                    seed_corners=seed_corners, epochs=epochs, energy_offset=(ex1, ey1)
                )
        elif init_quad is not None:
            corners = init_quad
        else:
            continue

        corners_ordered = order_quad_corners(corners, right_vec=v_1_to_4, up_vec=u_P)
        is_valid, _, metrics = evaluate_slot_enclosure(
            corners_ordered, ink_enclosure, energy_offset=(ex1, ey1)
        )

        if (not is_valid) and method == "fast" and len(corners_ordered) == 4:
            p_arr = np.asarray(corners_ordered, dtype=np.float32)
            pass2_lines = []
            for k in range(4):
                p1, p2 = p_arr[k], p_arr[(k + 1) % 4]
                dv = p2 - p1
                dn = float(np.linalg.norm(dv)) + 1e-6
                pass2_lines.append([float(dv[0] / dn), float(dv[1] / dn), float(p1[0]), float(p1[1])])
            corners2 = fast_vectorized_edge_optimizer(
                pass2_lines, energy_map, seed_corners=None,
                h_img=STD_HEIGHT, w_img=STD_WIDTH, energy_offset=(ex1, ey1),
                ink_map=ink_map,
            )
            if len(corners2) == 4:
                corners2_ordered = order_quad_corners(corners2, right_vec=v_1_to_4, up_vec=u_P)
                is_valid2, q2, metrics2 = evaluate_slot_enclosure(
                    corners2_ordered, ink_enclosure, energy_offset=(ex1, ey1)
                )
                if is_valid2 or q2 > _ :
                    corners_ordered = corners2_ordered
                    is_valid = is_valid2
                    metrics = metrics2

        if not is_valid:
            if isinstance(metrics, dict) and len(corners_ordered) == 4:
                rejected_slots[name] = (corners_ordered, metrics)
            continue

        detected_1080[name] = corners_ordered
        slot_metrics[name] = metrics

    # 22/12/2026: cuu o thu 4 bang bang chung ca nhom (anh sang lech lam 1 canh bam net TRONG mo hon net NGOAI)
    if len(detected_1080) == 3 and len(rejected_slots) == 1:
        r_name, (r_corners, r_metrics) = next(iter(rejected_slots.items()))
        if rescue_slot_by_group(r_metrics, list(slot_metrics.values())):
            detected_1080[r_name] = r_corners
            slot_metrics[r_name] = r_metrics
            detected_1080 = dict(sorted(detected_1080.items(), key=lambda kv: int(kv[0].split()[-1])))

    if len(detected_1080) == 4 and not validate_slots_group_consistency(detected_1080, slot_metrics):
        return {}

    if len(detected_1080) == 4:
        # 22/12/2026: anh toi -> gradient yeu di, nguong tuyet doi cua buoc no vien khong dat -> bu theo lum_gain
        g_gain = float(lum_gain) if lum_gain > 1.02 else 1.0
        detected_1080 = expand_slots_to_outer_border(
            detected_1080,
            gx16.astype(np.float32) * g_gain,
            gy16.astype(np.float32) * g_gain,
            ink_map * g_gain,
            energy_offset=(ex1, ey1),
            right_vec=v_1_to_4,
            up_vec=u_P,
        )

    detected: Dict[str, List[List[int]]] = {}
    for name, corners_ordered in detected_1080.items():
        detected[name] = [
            [int(round(pt[0] * scale_x)), int(round(pt[1] * scale_y))]
            for pt in corners_ordered
        ]

    return detected


LIGHTING_VARIANTS = ("median_flat_clahe", "bilateral_flat_clahe")
LIGHTING_FLAT_SIGMA = 45.0      # nen sang vung lon (px) de san phang anh sang lech
LIGHTING_FLAT_LEVEL = 175.0     # muc giay sau chuan hoa
LIGHTING_CLAHE_CLIP = 2.0


def normalize_lighting_for_detection(frame: np.ndarray, variant: str = "median_flat_clahe") -> np.ndarray:
    """22/12/2026: chuan hoa anh sang CHI de do hinh hoc (toa do giu nguyen): khu nhieu nhe giu net manh,
    chia cho nen sang vung lon (san phang anh sang lech / toi / sang), CLAHE khoi phuc tuong phan cuc bo."""
    if frame is None or frame.size == 0:
        return frame
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame.copy()
    if variant.startswith("median"):
        g = cv2.GaussianBlur(cv2.medianBlur(g, 5), (3, 3), 0)
    elif variant.startswith("bilateral"):
        g = cv2.bilateralFilter(g, 7, 40, 5)
    gf = g.astype(np.float32)
    bg = cv2.GaussianBlur(gf, (0, 0), LIGHTING_FLAT_SIGMA)
    g = np.clip(gf / (bg + 1.0) * LIGHTING_FLAT_LEVEL, 0, 255).astype(np.uint8)
    g = cv2.createCLAHE(clipLimit=LIGHTING_CLAHE_CLIP, tileGridSize=(8, 8)).apply(g)
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)


def _layout_homography(ref_slots: Dict[str, List[List[int]]], cur_slots: Dict[str, List[List[int]]]) -> Optional[np.ndarray]:
    names = [n for n in ("Slot 1", "Slot 2", "Slot 3", "Slot 4") if n in ref_slots and n in cur_slots]
    if len(names) < 3:
        return None
    src, dst = [], []
    for n in names:
        a = order_quad_corners(ref_slots[n]); b = order_quad_corners(cur_slots[n])
        if len(a) != 4 or len(b) != 4:
            return None
        src.extend(a); dst.extend(b)
    H, _ = cv2.findHomography(np.asarray(src, np.float32), np.asarray(dst, np.float32), 0)
    return H


def project_layout_quads(ref_slots, cur_slots, quads: Dict[str, List[List[int]]]) -> Dict[str, List[List[int]]]:
    """Chieu cac khung (tru EV...) cua bo cuc da duyet theo 4 o hien tai (homography 16 diem)."""
    H = _layout_homography(ref_slots or {}, cur_slots or {})
    if H is None:
        return {}
    out = {}
    for k, q in (quads or {}).items():
        if q is not None and len(q) == 4:
            pts = cv2.perspectiveTransform(np.asarray(q, np.float32).reshape(-1, 1, 2), H).reshape(-1, 2)
            out[k] = [[int(round(float(x))), int(round(float(y)))] for x, y in pts]
    return out


EV_PRIOR_MAX_DEV_PX = 10.0
SLOT_ANCHOR_MAX_DEV_FRAC = 0.35   # 1 o lech > 35% be rong o so voi vi tri du kien (sau khi bu dich chung) -> loai ca bo


def slots_consistent_with_anchor(detected: Dict[str, List[List[int]]], anchor_slots: Optional[Dict[str, List[List[int]]]],
                                 max_dev_frac: float = SLOT_ANCHOR_MAX_DEV_FRAC) -> bool:
    """22/12/2026: bo 4 o moi phai GIONG HINH bo cuc da duyet (cho phep ca cum dich/xoay nhe do camera xe dich).
    Chan truong hop bat nham hinh chu nhat ke chi tren tam bang barie lam 'o 1' khi xe che vien o that."""
    if not anchor_slots or len(detected or {}) != 4:
        return True
    names = [n for n in ("Slot 1", "Slot 2", "Slot 3", "Slot 4") if n in detected and n in anchor_slots]
    if len(names) != 4:
        return True
    c_det = np.array([np.mean(np.asarray(detected[n], np.float32), axis=0) for n in names])
    c_ref = np.array([np.mean(np.asarray(anchor_slots[n], np.float32), axis=0) for n in names])
    w_ref = float(np.mean([np.ptp(np.asarray(anchor_slots[n], np.float32)[:, 0]) for n in names]))
    # Uoc luong dich + ty le chung bang trung vi (ben voi 1 o sai), roi xet tung o
    shift = np.median(c_det - c_ref, axis=0)
    dev = np.hypot(*(c_det - (c_ref + shift)).T)
    return bool(np.all(dev <= max_dev_frac * max(w_ref, 1.0)))


def _quad_max_dev(a, b) -> float:
    a = np.asarray(a, np.float32); b = np.asarray(b, np.float32)
    return float(max(np.min(np.hypot(b[:, 0] - p[0], b[:, 1] - p[1])) for p in a))


def apply_ev_layout_prior(cur_slots, detected_ev, anchor, max_dev: float = EV_PRIOR_MAX_DEV_PX):
    """22/12/2026: bo cuc sa ban CO DINH -> tru EV luon o cung vi tri so voi 4 o.
    Giu ket qua do neu lech vi tri du kien (chieu tu bo cuc da duyet) <= max_dev px, nguoc lai dung vi tri du kien."""
    if not isinstance(anchor, dict) or not anchor.get("slots") or not anchor.get("ev"):
        return detected_ev
    pred = project_layout_quads(anchor["slots"], cur_slots, anchor["ev"])
    if not pred:
        return detected_ev
    out = {}
    for name, pq in pred.items():
        dq = (detected_ev or {}).get(name)
        out[name] = dq if (dq is not None and len(dq) == 4 and _quad_max_dev(dq, pq) <= max_dev) else pq
    return out


def auto_detect_parking_slots(
    frame: np.ndarray,
    method: str = "fast",
    epochs: int = 80,
    allow_fallback: bool = True,
) -> Dict[str, List[List[int]]]:
    """Hàm phát hiện tự động chuẩn hóa Full HD 1080p cho toàn bộ ứng dụng."""
    if frame is None:
        return {}

    h_orig, w_orig = frame.shape[:2]
    scale_x = w_orig / float(STD_WIDTH)
    scale_y = h_orig / float(STD_HEIGHT)

    detected = train_and_detect_1000x(frame, method=method, epochs=epochs)
    if len(detected) != 4:
        # 22/12/2026: anh sang kem/lech (anh den trang, toi, tuong phan thap) -> do lai tren anh da chuan hoa anh sang
        for variant in LIGHTING_VARIANTS:
            alt = train_and_detect_1000x(normalize_lighting_for_detection(frame, variant), method=method, epochs=epochs)
            if len(alt) == 4:
                detected = alt
                break

    if not allow_fallback:
        return detected if len(detected) == 4 else {}

    if len(detected) >= 2:
        return detected

    fallback = {}
    for name, calibrated_pts in CALIBRATED_1080P_SLOTS.items():
        pts = [
            [int(round(px * scale_x)), int(round(py * scale_y))]
            for px, py in calibrated_pts
        ]
        fallback[name] = pts

    return fallback


def get_default_slots_1080p() -> Dict[str, List[List[int]]]:
    """Trả về tọa độ mặc định chuẩn hóa Full HD 1080p cho 4 ô đỗ."""
    return {k: [list(p) for p in pts] for k, pts in CALIBRATED_1080P_SLOTS.items()}


def get_default_ev_chargers_1080p() -> Dict[str, List[List[int]]]:
    """Trả về tọa độ mặc định chuẩn hóa Full HD 1080p cho 2 trụ sạc EV."""
    return {k: [list(p) for p in pts] for k, pts in CALIBRATED_1080P_EV_CHARGERS.items()}

_EV_GLYPH_TEMPLATES: Optional[Tuple[np.ndarray, np.ndarray]] = None
_EV_GLYPH_LOCK = threading.Lock()


def _get_ev_glyph_templates() -> Tuple[np.ndarray, np.ndarray]:
    """Khởi tạo 1 lần duy nhất bộ mẫu chữ 'E' và 'V' đa phông/độ đậm/khối vẽ tay/góc nghiêng (±18°)/xô phối cảnh."""
    global _EV_GLYPH_TEMPLATES
    if _EV_GLYPH_TEMPLATES is not None:
        return _EV_GLYPH_TEMPLATES
    with _EV_GLYPH_LOCK:
        if _EV_GLYPH_TEMPLATES is not None:
            return _EV_GLYPH_TEMPLATES
        return _build_ev_glyph_templates_locked()


def _build_ev_glyph_templates_locked() -> Tuple[np.ndarray, np.ndarray]:
    global _EV_GLYPH_TEMPLATES

    def _norm_patch(crop: np.ndarray) -> np.ndarray:
        rz = cv2.resize(crop.astype(np.float32), (20, 24), interpolation=cv2.INTER_AREA)
        z = rz - float(np.mean(rz))
        norm = float(np.linalg.norm(z)) + 1e-6
        return (z / norm).reshape(-1)

    def _add_variants(base_crop: np.ndarray, out_list: List[np.ndarray], angles: Tuple[float, ...], shears: Tuple[float, ...]) -> None:
        h0, w0 = base_crop.shape[:2]
        pad = max(8, int(max(h0, w0) * 0.25))
        padded = np.pad(base_crop, ((pad, pad), (pad, pad)), mode="constant", constant_values=0.0)
        hp, wp = padded.shape[:2]
        cx, cy = wp * 0.5, hp * 0.5
        for ang in angles:
            if ang != 0.0:
                M_rot = cv2.getRotationMatrix2D((cx, cy), ang, 1.0)
                warped = cv2.warpAffine(padded, M_rot, (wp, hp), flags=cv2.INTER_LINEAR)
            else:
                warped = padded
            ys, xs = np.where(warped > 0.35)
            if len(xs) < 6:
                continue
            c2 = (warped[ys.min():ys.max() + 1, xs.min():xs.max() + 1] > 0.35).astype(np.float32)
            out_list.append(_norm_patch(c2))
        for sh in shears:
            if abs(sh) < 1e-4:
                continue
            M_sh = np.array([[1.0, sh, -sh * cy], [0.0, 1.0, 0.0]], dtype=np.float32)
            warped = cv2.warpAffine(padded, M_sh, (wp, hp), flags=cv2.INTER_LINEAR)
            ys, xs = np.where(warped > 0.35)
            if len(xs) < 6:
                continue
            c2 = (warped[ys.min():ys.max() + 1, xs.min():xs.max() + 1] > 0.35).astype(np.float32)
            out_list.append(_norm_patch(c2))

    def _build_block_e(t_frac: float, mid_len_frac: float) -> np.ndarray:
        canvas = np.zeros((48, 36), dtype=np.float32)
        t_v = max(4, int(round(36 * t_frac)))
        t_h = max(4, int(round(48 * t_frac * 0.85)))
        canvas[:, :t_v] = 1.0
        canvas[:t_h, :] = 1.0
        canvas[48 - t_h:, :] = 1.0
        mid_y = 24
        m_w = max(t_v + 4, int(round(36 * mid_len_frac)))
        canvas[mid_y - t_h // 2:mid_y + (t_h + 1) // 2, :m_w] = 1.0
        return canvas

    def _build_block_v(t_px: int, bot_half: int) -> np.ndarray:
        canvas = np.zeros((48, 44), dtype=np.uint8)
        cv2.line(canvas, (5, 3), (22 - bot_half, 44), 255, t_px, cv2.LINE_AA)
        cv2.line(canvas, (38, 3), (22 + bot_half, 44), 255, t_px, cv2.LINE_AA)
        ys, xs = np.where(canvas > 80)
        return (canvas[ys.min():ys.max() + 1, xs.min():xs.max() + 1] > 80).astype(np.float32)

    def _build(ch: str) -> np.ndarray:
        tmpls: List[np.ndarray] = []
        angles = (-18.0, -9.0, 0.0, 9.0, 18.0)
        shears = (-0.22, 0.22)
        for font in (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX, cv2.FONT_HERSHEY_TRIPLEX):
            for thk in (2, 4, 6, 8):
                canvas = np.zeros((72, 72), dtype=np.uint8)
                cv2.putText(canvas, ch, (12, 56), font, 1.5, 255, thk, cv2.LINE_AA)
                ys, xs = np.where(canvas > 80)
                if len(xs) == 0:
                    continue
                crop = (canvas[ys.min():ys.max() + 1, xs.min():xs.max() + 1] > 80).astype(np.float32)
                _add_variants(crop, tmpls, angles, shears if thk in (4, 6) else ())

        if ch == "E":
            for t_f in (0.17, 0.23, 0.29):
                for m_f in (0.68, 0.94):
                    _add_variants(_build_block_e(t_f, m_f), tmpls, angles, shears)
        else:
            for t_px in (5, 8, 11):
                for bh in (1, 4):
                    _add_variants(_build_block_v(t_px, bh), tmpls, angles, shears)

        return np.stack(tmpls, axis=0).astype(np.float32)

    _EV_GLYPH_TEMPLATES = (_build("E"), _build("V"))
    return _EV_GLYPH_TEMPLATES


def _score_ev_glyph(bin_crop: np.ndarray, tmpls: np.ndarray, ch: str) -> float:
    """Chấm điểm tương đồng hình thái (NCC + đặc trưng cấu trúc) cho ký tự 'E' hoặc 'V' (0 phụ thuộc màu sắc)."""
    rz = cv2.resize(bin_crop.astype(np.float32), (20, 24), interpolation=cv2.INTER_AREA)
    z = rz - float(np.mean(rz))
    norm = float(np.linalg.norm(z))
    if norm < 1e-4:
        return -1.0
    z_unit = (z / norm).reshape(-1)
    if tmpls.ndim == 2:
        ncc = float(np.max(tmpls @ z_unit))
    else:
        ncc = float(np.max(np.sum(tmpls * (z / norm)[None, :, :], axis=(1, 2))))

    if ch == "E":
        left_spine = float(np.mean(rz[:, :7] > 0.25))
        right_edge = float(np.mean(rz[:, 14:] > 0.25))
        top_bar = float(np.mean(rz[:6, :] > 0.25))
        mid_bar = float(np.mean(rz[7:17, :15] > 0.25))
        bot_bar = float(np.mean(rz[18:, :] > 0.25))
        if (
            left_spine < 0.38
            or top_bar < 0.24
            or bot_bar < 0.24
            or mid_bar < 0.22
            or (left_spine - right_edge) < 0.04
        ):
            return ncc - 0.35
    else:
        top_l = float(np.mean(rz[:8, :7] > 0.25))
        top_r = float(np.mean(rz[:8, 13:] > 0.25))
        top_mid = float(np.mean(rz[:8, 7:13] > 0.25))
        bot_mid = float(np.mean(rz[16:, 5:15] > 0.25))
        bot_corners = 0.5 * (float(np.mean(rz[18:, :4] > 0.25)) + float(np.mean(rz[18:, 16:] > 0.25)))
        if top_l < 0.16 or top_r < 0.16 or bot_mid < 0.20 or top_mid > 0.62 or bot_corners > 0.46:
            return ncc - 0.35
    return ncc


def _apply_affine_pts(pts: Union[List[List[float]], np.ndarray], M: np.ndarray) -> np.ndarray:
    """Biến đổi tập điểm 2D (N, 2) qua ma trận affine 2x3."""
    arr = np.asarray(pts, dtype=np.float32).reshape(-1, 2)
    ones = np.ones((len(arr), 1), dtype=np.float32)
    return (np.hstack([arr, ones]) @ M.T).astype(np.float32)


def _find_ev_text_anchors_in_roi(
    roi_bgr: np.ndarray,
    y_offset: int,
    mid_x: Optional[float],
    *,
    valid_mask: Optional[np.ndarray] = None,
    inv_to_1080: Optional[np.ndarray] = None,
    return_all: bool = False,
) -> Union[Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]], List[Dict[str, Any]]]:
    """Tìm cặp chữ 'E' + 'V' không phụ thuộc màu mực / ánh sáng trên vùng đã chuẩn hóa ngang."""
    roi_h_full, roi_w_full = roi_bgr.shape[:2]
    if roi_h_full < 40 or roi_w_full < 80:
        return [] if return_all else (None, None)

    e_tmpls, v_tmpls = _get_ev_glyph_templates()
    sw = max(40, roi_w_full // 2)
    sh = max(20, roi_h_full // 2)
    sx = float(roi_w_full) / float(sw)
    sy = float(roi_h_full) / float(sh)

    small = cv2.resize(roi_bgr, (sw, sh), interpolation=cv2.INTER_LINEAR)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    bg_u8 = cv2.blur(gray, (37, 37))
    diff_u8 = cv2.subtract(bg_u8, gray)

    valid_small: Optional[np.ndarray] = None
    if valid_mask is not None:
        vs = cv2.resize(valid_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        valid_small = cv2.erode(vs, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))) > 0
        diff_u8[~valid_small] = 0
        if not np.any(valid_small):
            return [] if return_all else (None, None)
    max_diff_u8 = int(diff_u8.max())
    if max_diff_u8 < 10:
        return [] if return_all else (None, None)

    bg_est: Optional[np.ndarray] = None
    diff_f: Optional[np.ndarray] = None

    def _scan_with_thresh(
        min_abs: float,
        rel_ratio: float,
        *,
        custom_bg_u8: Optional[np.ndarray] = None,
    ) -> List[Dict[str, Any]]:
        nonlocal bg_est, diff_f
        if custom_bg_u8 is not None:
            local_diff_u8 = cv2.subtract(custom_bg_u8, gray)
            if valid_small is not None:
                local_diff_u8[~valid_small] = 0
            if int(local_diff_u8.max()) < int(min_abs):
                return []
            bg_cur = custom_bg_u8.astype(np.float32)
            diff_cur = local_diff_u8.astype(np.float32)
        else:
            if max_diff_u8 < int(min_abs):
                return []
            if bg_est is None or diff_f is None:
                bg_est = bg_u8.astype(np.float32)
                diff_f = diff_u8.astype(np.float32)
            bg_cur = bg_est
            diff_cur = diff_f
        thr = np.maximum(min_abs, bg_cur * rel_ratio)
        bw_local = (diff_cur >= thr).astype(np.uint8) * 255
        if valid_small is not None:
            bw_local[~valid_small] = 0
        num, labels, stats, centroids = cv2.connectedComponentsWithStats(bw_local, connectivity=8)

        glyphs = []
        fused_pairs: List[Dict[str, Any]] = []
        for i in range(1, num):
            x, y, w, h, area = [int(v) for v in stats[i]]
            if not (8 <= h <= 115 and 5 <= w <= 190):
                continue
            asp = w / float(h)
            is_single = (5 <= w <= 95) and (0.28 <= asp <= 1.32)
            is_fused_ev = (16 <= w <= 190) and (h >= 10) and (1.05 <= asp <= 2.75)
            if not (is_single or is_fused_ev):
                continue
            fill = area / float(w * h)
            if not (0.14 <= fill <= 0.80):
                continue

            x_roi = x * sx
            y_roi = y * sy + y_offset
            h_full_est = h * sy
            if inv_to_1080 is not None:
                orig_pt = _apply_affine_pts([[x_roi + 0.5 * w * sx, y_roi + 0.5 * h * sy]], inv_to_1080)[0]
                if orig_pt[1] > 995 and orig_pt[0] < 690 and h_full_est < 54:
                    continue
            else:
                if y_roi > 995 and x_roi < 690 and h_full_est < 54:
                    continue

            px1, py1 = max(0, x - 5), max(0, y - 5)
            px2, py2 = min(sw, x + w + 5), min(sh, y + h + 5)
            bg_val = float(np.percentile(gray[py1:py2, px1:px2], 82))
            if bg_val < 42.0:
                continue
            comp_mask = (labels[y:y + h, x:x + w] == i)
            stroke_val = float(np.mean(gray[y:y + h, x:x + w][comp_mask]))
            if (bg_val - stroke_val) < max(11.0, 0.13 * bg_val):
                continue

            if is_single:
                sc_e = _score_ev_glyph(comp_mask, e_tmpls, "E")
                sc_v = _score_ev_glyph(comp_mask, v_tmpls, "V")
                min_sc = 0.44 if h < 11 else 0.40
                if sc_e >= min_sc or sc_v >= min_sc:
                    glyphs.append({
                        "x": x, "y": y, "w": w, "h": h,
                        "cx": float(centroids[i][0]), "cy": float(centroids[i][1]),
                        "sc_e": sc_e, "sc_v": sc_v,
                    })

            if is_fused_ev:
                col_ink = np.mean(comp_mask, axis=0)
                c_lo = max(4, int(round(w * 0.36)))
                c_hi = min(w - 4, int(round(w * 0.66)))
                if c_hi > c_lo:
                    best_split = c_lo + int(np.argmin(col_ink[c_lo:c_hi]))
                    best_fused_sc = 0.0
                    cand_splits = sorted({max(4, min(w - 4, s)) for s in (best_split - 1, best_split, best_split + 1, w // 2)})
                    for sp_x in cand_splits:
                        left_sub = comp_mask[:, :sp_x]
                        right_sub = comp_mask[:, sp_x:]
                        ly, lx = np.where(left_sub)
                        ry, rx = np.where(right_sub)
                        if len(lx) < 12 or len(rx) < 12:
                            continue
                        e_crop = left_sub[ly.min():ly.max() + 1, lx.min():lx.max() + 1]
                        v_crop = right_sub[ry.min():ry.max() + 1, rx.min():rx.max() + 1]
                        eh, ew = e_crop.shape[:2]
                        vh, vw = v_crop.shape[:2]
                        if eh < 8 or vh < 8 or ew < 4 or vw < 4:
                            continue
                        if not (0.28 <= (ew / float(eh)) <= 1.25 and 0.30 <= (vw / float(vh)) <= 1.35):
                            continue
                        if not (0.60 <= (eh / float(vh)) <= 1.65):
                            continue
                        sc_e_s = _score_ev_glyph(e_crop, e_tmpls, "E")
                        sc_v_s = _score_ev_glyph(v_crop, v_tmpls, "V")
                        if sc_e_s >= 0.42 and sc_v_s >= 0.42:
                            sc_pair = 0.50 * (sc_e_s + sc_v_s) - 0.12 * abs(1.0 - (eh / float(vh)))
                            if sc_pair >= 0.46 and sc_pair > best_fused_sc:
                                best_fused_sc = sc_pair
                    if best_fused_sc >= 0.46:
                        x1 = x * sx
                        y1 = y * sy + y_offset
                        x2 = (x + w) * sx
                        y2 = (y + h) * sy + y_offset
                        fused_pairs.append({
                            "score": best_fused_sc,
                            "bbox": (x1, y1, x2, y2),
                            "cx": 0.5 * (x1 + x2),
                            "cy": 0.5 * (y1 + y2),
                            "w": x2 - x1,
                            "h": y2 - y1,
                        })

        pairs: List[Dict[str, Any]] = list(fused_pairs)
        for a in glyphs:
            if a["sc_e"] < 0.42 or a["sc_e"] < a["sc_v"] + 0.06:
                continue
            for b in glyphs:
                if b is a or b["sc_v"] < 0.42 or b["sc_v"] < b["sc_e"] + 0.06:
                    continue
                avg_h = 0.5 * (a["h"] + b["h"])
                gap = b["x"] - (a["x"] + a["w"])
                if not (-0.18 * avg_h <= gap <= 1.15 * avg_h):
                    continue
                h_ratio = a["h"] / float(b["h"])
                if not (0.60 <= h_ratio <= 1.65):
                    continue
                dy_c = abs(a["cy"] - b["cy"])
                dx_c = b["cx"] - a["cx"]
                if dx_c <= 0.30 * avg_h or dy_c > 0.48 * avg_h:
                    continue
                pair_tilt = abs(float(np.degrees(np.arctan2(dy_c, dx_c))))
                if pair_tilt > 28.0:
                    continue
                pair_sc = (
                    0.50 * a["sc_e"] + 0.50 * b["sc_v"]
                    - 0.12 * abs(1.0 - h_ratio)
                    - 0.10 * (dy_c / avg_h)
                    - 0.04 * max(0.0, (gap / avg_h) - 0.65)
                )
                if pair_sc < 0.46:
                    continue
                x1 = min(a["x"], b["x"]) * sx
                y1 = min(a["y"], b["y"]) * sy + y_offset
                x2 = max(a["x"] + a["w"], b["x"] + b["w"]) * sx
                y2 = max(a["y"] + a["h"], b["y"] + b["h"]) * sy + y_offset
                pairs.append({
                    "score": pair_sc,
                    "bbox": (x1, y1, x2, y2),
                    "cx": 0.5 * (x1 + x2),
                    "cy": 0.5 * (y1 + y2),
                    "w": x2 - x1,
                    "h": y2 - y1,
                })
        return pairs

    all_pairs = _scan_with_thresh(13.5, 0.145)

    def _split_lr(pairs_list: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        lb: Optional[Dict[str, Any]] = None
        rb: Optional[Dict[str, Any]] = None
        split_x = mid_x if mid_x is not None else (roi_w_full * 0.5)
        for cand in pairs_list:
            if cand["cx"] < split_x:
                if lb is None or cand["score"] > lb["score"]:
                    lb = cand
            else:
                if rb is None or cand["score"] > rb["score"]:
                    rb = cand
        return lb, rb

    if return_all:
        if len(all_pairs) < 2:
            all_pairs.extend(_scan_with_thresh(9.5, 0.105))
        if len(all_pairs) < 2:
            bg_tight = cv2.blur(gray, (15, 15))
            all_pairs.extend(_scan_with_thresh(11.0, 0.10, custom_bg_u8=bg_tight))
        all_pairs.sort(key=lambda c: c["score"], reverse=True)
        dedup: List[Dict[str, Any]] = []
        for cand in all_pairs:
            if all(np.hypot(cand["cx"] - d["cx"], cand["cy"] - d["cy"]) > max(70.0, 0.9 * max(cand["w"], d["w"])) for d in dedup):
                dedup.append(cand)
        return dedup

    left_best, right_best = _split_lr(all_pairs)
    if left_best is None or right_best is None:
        pairs_2 = _scan_with_thresh(9.5, 0.105)
        l2, r2 = _split_lr(pairs_2)
        if left_best is None:
            left_best = l2
        if right_best is None:
            right_best = r2
    if left_best is None or right_best is None:
        bg_tight = cv2.blur(gray, (15, 15))
        pairs_3 = _scan_with_thresh(11.0, 0.10, custom_bg_u8=bg_tight)
        l3, r3 = _split_lr(pairs_3)
        if left_best is None:
            left_best = l3
        if right_best is None:
            right_best = r3
    return left_best, right_best


def _find_ev_text_anchors(
    f1080: np.ndarray,
    y_top: int,
    mid_x: float
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Bước 1 (Nhận diện bằng chữ 'EV' trước, không phụ thuộc màu viền): Tìm cặp chữ E + V trái/phải dưới hàng 4 ô."""
    roi_h_full = STD_HEIGHT - y_top
    if roi_h_full < 40:
        return None, None
    return _find_ev_text_anchors_in_roi(f1080[y_top:STD_HEIGHT, :], y_top, mid_x)


def _trace_ev_boundary_around_text(
    f1080: np.ndarray,
    ev: Dict[str, Any],
    y_top: int,
    row_angle_deg: float,
    scale_x: float,
    scale_y: float,
    w_orig: int,
    h_orig: int,
    *,
    return_local_float: bool = False,
    valid_mask: Optional[np.ndarray] = None,
) -> Optional[List[List[Union[int, float]]]]:
    """Bước 2: Từ chữ 'EV' đã định vị, lan vùng mặt nền đa ngưỡng ra tới đường bao xung quanh rồi hút khít 4 cạnh."""
    h_img, w_img = f1080.shape[:2]
    x1_ev, y1_ev, x2_ev, y2_ev = ev["bbox"]
    w_ev, h_ev = ev["w"], ev["h"]
    cx_ev, cy_ev = ev["cx"], ev["cy"]

    pad_x = max(175.0, 2.3 * w_ev)
    pad_y = max(130.0, 2.0 * h_ev)
    rx1 = int(max(0, round(cx_ev - pad_x)))
    ry1 = int(max(y_top, round(cy_ev - pad_y)))
    rx2 = int(min(w_img, round(cx_ev + pad_x)))
    ry2 = int(min(h_img, round(cy_ev + pad_y)))
    if rx2 - rx1 < 60 or ry2 - ry1 < 40:
        return None

    patch_full = f1080[ry1:ry2, rx1:rx2]
    ph_f, pw_f = patch_full.shape[:2]

    pw_s, ph_s = max(20, pw_f // 2), max(20, ph_f // 2)
    sx_p, sy_p = pw_f / float(pw_s), ph_f / float(ph_s)
    patch_s = cv2.resize(patch_full, (pw_s, ph_s), interpolation=cv2.INTER_AREA)
    vm_s: Optional[np.ndarray] = None
    if valid_mask is not None:
        vm_patch = valid_mask[ry1:ry2, rx1:rx2]
        if vm_patch.shape[:2] == (ph_f, pw_f):
            vm_s = cv2.resize(vm_patch, (pw_s, ph_s), interpolation=cv2.INTER_NEAREST)

    ex1_s = int(max(0, round((x1_ev - rx1) / sx_p)))
    ey1_s = int(max(0, round((y1_ev - ry1) / sy_p)))
    ex2_s = int(min(pw_s, round((x2_ev - rx1) / sx_p)))
    ey2_s = int(min(ph_s, round((y2_ev - ry1) / sy_p)))
    if ex2_s <= ex1_s + 2 or ey2_s <= ey1_s + 2:
        return None

    patch_s_blur = cv2.GaussianBlur(patch_s, (3, 3), 0)
    lab_s = cv2.cvtColor(patch_s_blur, cv2.COLOR_BGR2LAB).astype(np.float32)
    gray_s = cv2.cvtColor(patch_s_blur, cv2.COLOR_BGR2GRAY).astype(np.float32)

    rg = gray_s[max(0, ey1_s - 4):min(ph_s, ey2_s + 4), max(0, ex1_s - 4):min(pw_s, ex2_s + 4)]
    rlab = lab_s[max(0, ey1_s - 4):min(ph_s, ey2_s + 4), max(0, ex1_s - 4):min(pw_s, ex2_s + 4)]
    if rg.size == 0:
        return None
    l_thr = float(np.percentile(rg, 65))
    bg_px = rlab[rg >= l_thr]
    if bg_px.size == 0:
        return None
    L_bg, a_bg, b_bg = [float(np.median(bg_px[:, k])) for k in range(3)]

    dL_s = np.abs(lab_s[:, :, 0] - L_bg)
    da_s = np.abs(lab_s[:, :, 1] - a_bg)
    db_s = np.abs(lab_s[:, :, 2] - b_bg)
    cdist_s = np.sqrt((0.85 * dL_s) ** 2 + (2.4 * da_s) ** 2 + (2.4 * db_s) ** 2)
    chroma_s = np.sqrt((2.4 * da_s) ** 2 + (2.4 * db_s) ** 2)

    gx_s = cv2.Sobel(gray_s, cv2.CV_32F, 1, 0, ksize=3)
    gy_s = cv2.Sobel(gray_s, cv2.CV_32F, 0, 1, ksize=3)
    grad_s = cv2.magnitude(gx_s, gy_s) / 4.0
    ink_s = np.clip(cv2.blur(gray_s, (25, 25)) - gray_s, 0.0, 255.0)

    k_el3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    k_rc5 = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))

    lum_scale = float(np.clip(L_bg / 170.0, 0.60, 1.15))

    face_masks_spec = (
        (cdist_s < 16.5 * max(0.68, lum_scale)) & (grad_s < 16.0 * max(0.65, lum_scale)),
        (cdist_s < 11.5 * lum_scale) & (grad_s < 10.5 * lum_scale),
        (dL_s < 34.0 * max(0.70, lum_scale)) & (chroma_s < 14.0 * max(0.70, lum_scale)) & (grad_s < 17.5 * lum_scale),
        (ink_s < 10.5 * lum_scale) & (grad_s < 11.5 * lum_scale),
    )

    cnt = None
    rect_s = None
    w_r, h_r = 0.0, 0.0
    max_w_lim = max(480.0, 4.5 * w_ev)
    max_h_lim = max(310.0, 3.8 * h_ev)
    min_w_lim = max(68.0, 1.35 * w_ev)
    min_h_lim = max(16.0, 0.85 * h_ev)
    ev_cx_loc = float(cx_ev - rx1)
    ev_cy_loc = float(cy_ev - ry1)

    fallback_cand = None
    for mask_idx, raw_cond in enumerate(face_masks_spec):
        is_face = raw_cond.astype(np.uint8) * 255
        if vm_s is not None:
            is_face[vm_s == 0] = 0
        cv2.rectangle(is_face, (ex1_s, ey1_s), (ex2_s, ey2_s), 255, -1)
        is_face = cv2.morphologyEx(is_face, cv2.MORPH_OPEN, k_el3)
        cv2.rectangle(is_face, (ex1_s, ey1_s), (ex2_s, ey2_s), 255, -1)
        if vm_s is not None:
            is_face[vm_s == 0] = 0

        _, cc_lbl, _, _ = cv2.connectedComponentsWithStats(is_face, connectivity=4)
        seed_lbl = int(cc_lbl[(ey1_s + ey2_s) // 2, (ex1_s + ex2_s) // 2])
        if seed_lbl == 0:
            continue
        face_mask = (cc_lbl == seed_lbl).astype(np.uint8) * 255
        face_mask = cv2.morphologyEx(face_mask, cv2.MORPH_CLOSE, k_rc5)

        cnts, _ = cv2.findContours(face_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not cnts:
            continue
        c_try = max(cnts, key=cv2.contourArea)
        hull_try = cv2.convexHull(c_try)
        hull_a = float(cv2.contourArea(hull_try))
        if hull_a < 100.0 or (float(cv2.contourArea(c_try)) / hull_a) < 0.72:
            continue
        r_try = cv2.minAreaRect(hull_try)
        (cx_t, cy_t), (ws_t, hs_t), ang_t = _normalize_min_area_rect(r_try)
        wr_t, hr_t = ws_t * sx_p, hs_t * sy_p
        asp_t = wr_t / (hr_t + 1e-5)

        if not (min_w_lim <= wr_t <= 520.0 and min_h_lim <= hr_t <= 310.0 and 1.12 <= asp_t <= 6.0):
            continue
        if wr_t > max_w_lim or hr_t > max_h_lim:
            continue
        if _angle_diff_180(ang_t, row_angle_deg) > 26.0:
            continue

        dx_off = abs(cx_t * sx_p - ev_cx_loc) / max(1.0, wr_t)
        dy_off = abs(cy_t * sy_p - ev_cy_loc) / max(1.0, hr_t)
        box_t_pts = cv2.boxPoints(r_try) * np.array([sx_p, sy_p], dtype=np.float32)
        top_span = ev_cy_loc - float(np.min(box_t_pts[:, 1]))
        bot_span = float(np.max(box_t_pts[:, 1])) - ev_cy_loc
        is_roof_leak = (h_ev >= 42.0 and hr_t > 2.20 * h_ev and top_span > 1.38 * max(12.0, bot_span))
        is_bloated_3d = (
            dx_off > 0.21
            or dy_off > 0.21
            or wr_t > 3.55 * w_ev
            or hr_t > 3.15 * h_ev
            or is_roof_leak
        )
        if mask_idx == 0 and is_bloated_3d:
            fallback_cand = (c_try, r_try, wr_t, hr_t)
            continue
        cnt, rect_s, w_r, h_r = c_try, r_try, wr_t, hr_t
        break

    if cnt is None and fallback_cand is not None:
        cnt, rect_s, w_r, h_r = fallback_cand

    is_neutral_white_3d = (
        h_ev >= 42.0
        and L_bg >= 82.0
        and abs(a_bg - 128.0) <= 7.5
        and abs(b_bg - 128.0) <= 7.5
    )
    if cnt is not None and is_neutral_white_3d:
        bx_c, by_c, bw_c, bh_c = cv2.boundingRect(cnt)
        rx_a, ry_a = max(0, bx_c - 6), max(0, by_c - 6)
        rx_b, ry_b = min(pw_s, bx_c + bw_c + 6), min(ph_s, by_c + bh_c + 6)
        ring_chroma_ratio = float(np.mean(chroma_s[ry_a:ry_b, rx_a:rx_b] >= max(8.5, 12.5 * lum_scale)))
        if ring_chroma_ratio >= 0.14:
            is_neutral_white_3d = False
        elif h_r >= 1.85 * h_ev or w_r >= 2.15 * w_ev:
            tight_3d_cond = (cdist_s < 10.0 * lum_scale) & (grad_s < 7.5 * lum_scale)
            is_t3 = tight_3d_cond.astype(np.uint8) * 255
            if vm_s is not None:
                is_t3[vm_s == 0] = 0
            cv2.rectangle(is_t3, (ex1_s, ey1_s), (ex2_s, ey2_s), 255, -1)
            is_t3 = cv2.morphologyEx(is_t3, cv2.MORPH_OPEN, k_el3)
            cv2.rectangle(is_t3, (ex1_s, ey1_s), (ex2_s, ey2_s), 255, -1)
            if vm_s is not None:
                is_t3[vm_s == 0] = 0
            _, cc_t3 = cv2.connectedComponents(is_t3, connectivity=4)
            sl_t3 = int(cc_t3[(ey1_s + ey2_s) // 2, (ex1_s + ex2_s) // 2])
            if sl_t3 != 0:
                fm_t3 = (cc_t3 == sl_t3).astype(np.uint8) * 255
                cnts_t3, _ = cv2.findContours(fm_t3, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
                if cnts_t3:
                    c_t3 = max(cnts_t3, key=cv2.contourArea)
                    h_t3 = cv2.convexHull(c_t3)
                    ha_t3 = float(cv2.contourArea(h_t3))
                    if ha_t3 >= 400.0 and (float(cv2.contourArea(c_t3)) / ha_t3) >= 0.80:
                        r_t3 = cv2.minAreaRect(h_t3)
                        (cx_t3, cy_t3), (ws_t3, hs_t3), ang_t3 = _normalize_min_area_rect(r_t3)
                        wr_t3, hr_t3 = ws_t3 * sx_p, hs_t3 * sy_p
                        asp_t3 = wr_t3 / (hr_t3 + 1e-5)
                        dx_t3 = abs(cx_t3 * sx_p - ev_cx_loc) / max(1.0, wr_t3)
                        dy_t3 = abs(cy_t3 * sy_p - ev_cy_loc) / max(1.0, hr_t3)
                        if (
                            wr_t3 >= 1.90 * w_ev
                            and hr_t3 >= 1.60 * h_ev
                            and 1.25 <= asp_t3 <= 2.50
                            and dx_t3 <= 0.18
                            and dy_t3 <= 0.18
                            and _angle_diff_180(ang_t3, row_angle_deg) <= 22.0
                            and (hr_t3 <= h_r - 6.0 or wr_t3 <= w_r - 6.0)
                        ):
                            cnt, rect_s, w_r, h_r = c_t3, r_t3, wr_t3, hr_t3

    if cnt is not None and h_ev >= 48.0 and (h_r < 1.85 * h_ev or w_r < 2.10 * w_ev):
        white_grad_cond = (
            (lab_s[:, :, 0] >= max(68.0, L_bg - 34.0))
            & (chroma_s < 16.0 * max(0.75, lum_scale))
            & (grad_s < 19.5 * max(0.75, lum_scale))
        )
        is_wg = white_grad_cond.astype(np.uint8) * 255
        cv2.rectangle(is_wg, (ex1_s, ey1_s), (ex2_s, ey2_s), 255, -1)
        is_wg = cv2.morphologyEx(is_wg, cv2.MORPH_OPEN, k_el3)
        cv2.rectangle(is_wg, (ex1_s, ey1_s), (ex2_s, ey2_s), 255, -1)
        _, cc_wg, _, _ = cv2.connectedComponentsWithStats(is_wg, connectivity=4)
        sl_wg = int(cc_wg[(ey1_s + ey2_s) // 2, (ex1_s + ex2_s) // 2])
        if sl_wg != 0:
            fm_wg = cv2.morphologyEx((cc_wg == sl_wg).astype(np.uint8) * 255, cv2.MORPH_CLOSE, k_rc5)
            cnts_wg, _ = cv2.findContours(fm_wg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            if cnts_wg:
                c_wg = max(cnts_wg, key=cv2.contourArea)
                h_wg = cv2.convexHull(c_wg)
                ha_wg = float(cv2.contourArea(h_wg))
                if ha_wg >= 100.0 and (float(cv2.contourArea(c_wg)) / ha_wg) >= 0.72:
                    r_wg = cv2.minAreaRect(h_wg)
                    (cx_wg, cy_wg), (ws_wg, hs_wg), ang_wg = _normalize_min_area_rect(r_wg)
                    wr_wg, hr_wg = ws_wg * sx_p, hs_wg * sy_p
                    asp_wg = wr_wg / (hr_wg + 1e-5)
                    dx_wg = abs(cx_wg * sx_p - ev_cx_loc) / max(1.0, wr_wg)
                    dy_wg = abs(cy_wg * sy_p - ev_cy_loc) / max(1.0, hr_wg)
                    if (
                        (wr_wg * hr_wg) > (w_r * h_r)
                        and wr_wg <= 3.15 * w_ev
                        and hr_wg <= 3.15 * h_ev
                        and 1.15 <= asp_wg <= 3.2
                        and dx_wg <= 0.24
                        and dy_wg <= 0.24
                        and _angle_diff_180(ang_wg, row_angle_deg) <= 22.0
                    ):
                        cnt, rect_s, w_r, h_r = c_wg, r_wg, wr_wg, hr_wg

    if cnt is None or rect_s is None:
        return None

    init_full = (
        np.array(order_quad_corners(cv2.boxPoints(rect_s)), dtype=np.float32)
        * np.array([sx_p, sy_p], dtype=np.float32)
    )
    center_f = np.mean(init_full, axis=0)
    cnt_f = cnt.reshape(-1, 2).astype(np.float32) * np.array([sx_p, sy_p], dtype=np.float32)

    inner_lines = []
    inner_errs = []
    inner_mids = []
    for k in range(4):
        p1, p2 = init_full[k], init_full[(k + 1) % 4]
        v = p2 - p1
        v_len = float(np.linalg.norm(v)) + 1e-6
        v_dir = v / v_len
        n_out = np.array([-v_dir[1], v_dir[0]], dtype=np.float32)
        if float(np.dot((p1 + p2) * 0.5 - center_f, n_out)) < 0:
            n_out = -n_out
        rel = cnt_f - p1[None, :]
        t_proj = rel @ v_dir
        d_perp = rel @ n_out
        sel = (
            (t_proj >= 0.12 * v_len)
            & (t_proj <= 0.88 * v_len)
            & (np.abs(d_perp) <= max(18.0, 0.16 * min(w_r, h_r)))
        )
        pts_k = cnt_f[sel]
        mid = (p1 + p2) * 0.5
        inner_mids.append(mid)
        max_fit_ang = 12.0 if is_neutral_white_3d else 4.5
        if len(pts_k) >= 12:
            vx, vy, x0, y0 = [float(val) for val in cv2.fitLine(pts_k, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()]
            ang_init = float(np.degrees(np.arctan2(v_dir[1], v_dir[0])))
            ang_fit = float(np.degrees(np.arctan2(vy, vx)))
            if _angle_diff_180(ang_fit, ang_init) <= max_fit_ang:
                err_k = float(np.mean(np.abs((pts_k[:, 0] - x0) * vy - (pts_k[:, 1] - y0) * vx)))
                inner_lines.append([vx, vy, x0, y0])
                inner_errs.append(err_k)
                continue
        inner_lines.append([float(v_dir[0]), float(v_dir[1]), float(mid[0]), float(mid[1])])
        inner_errs.append(4.0)

    side_par_lim = 6.5 if is_neutral_white_3d else 4.0
    for k_a, k_b, max_ang in ((1, 3, 2.2), (0, 2, side_par_lim)):
        vx1, vy1 = inner_lines[k_a][0], inner_lines[k_a][1]
        vx2, vy2 = inner_lines[k_b][0], inner_lines[k_b][1]
        if _angle_diff_180(float(np.degrees(np.arctan2(vy1, vx1))), float(np.degrees(np.arctan2(vy2, vx2)))) > max_ang:
            if inner_errs[k_a] <= inner_errs[k_b]:
                ref_v, tgt_k = (vx1, vy1), k_b
            else:
                ref_v, tgt_k = (vx2, vy2), k_a
            mt = inner_mids[tgt_k]
            inner_lines[tgt_k] = [float(ref_v[0]), float(ref_v[1]), float(mt[0]), float(mt[1])]

    quad_inner_list = []
    for k in range(4):
        pt = line_intersection(inner_lines[(k - 1) % 4], inner_lines[k])
        if pt is None or np.hypot(pt[0] - init_full[k][0], pt[1] - init_full[k][1]) > 24.0:
            pt = [float(init_full[k][0]), float(init_full[k][1])]
        quad_inner_list.append(pt)
    quad_inner = np.array(order_quad_corners(quad_inner_list), dtype=np.float32)

    max_scan = 20 if h_r >= 95.0 else 12
    pad_crop = max_scan + 6
    bx1 = int(max(0, np.floor(np.min(quad_inner[:, 0])) - pad_crop))
    by1 = int(max(0, np.floor(np.min(quad_inner[:, 1])) - pad_crop))
    bx2 = int(min(pw_f, np.ceil(np.max(quad_inner[:, 0])) + pad_crop))
    by2 = int(min(ph_f, np.ceil(np.max(quad_inner[:, 1])) + pad_crop))
    if bx2 <= bx1 + 20 or by2 <= by1 + 16:
        return None

    patch_crop_blur = cv2.GaussianBlur(patch_full[by1:by2, bx1:bx2], (3, 3), 0)
    lab_f = cv2.cvtColor(patch_crop_blur, cv2.COLOR_BGR2LAB).astype(np.float32)
    ch_f, cw_f = lab_f.shape[:2]
    q_loc = quad_inner - np.array([bx1, by1], dtype=np.float32)
    c_loc = np.mean(q_loc, axis=0)

    d_vals = np.arange(-2, max_scan + 1, dtype=np.float32)
    t_rays = np.linspace(0.15, 0.85, 25, dtype=np.float32)
    border_frac = 0.78 if h_r >= 95.0 else 0.55

    side_profiles = []
    sides_with_real_border = 0
    for k in range(4):
        p1, p2 = q_loc[k], q_loc[(k + 1) % 4]
        v = p2 - p1
        v_len = float(np.linalg.norm(v)) + 1e-6
        v_dir = v / v_len
        n_out = np.array([-v_dir[1], v_dir[0]], dtype=np.float32)
        if float(np.dot((p1 + p2) * 0.5 - c_loc, n_out)) < 0:
            n_out = -n_out
        base = p1[None, :] + (t_rays * v_len)[:, None] * v_dir[None, :]
        grid = base[:, None, :] + d_vals[None, :, None] * n_out[None, None, :]
        xs = np.clip(np.round(grid[:, :, 0]).astype(np.int32), 0, cw_f - 1)
        ys = np.clip(np.round(grid[:, :, 1]).astype(np.int32), 0, ch_f - 1)
        L_p = lab_f[ys, xs, 0]
        a_p = lab_f[ys, xs, 1]
        b_p = lab_f[ys, xs, 2]
        cd_face = np.sqrt(
            (0.85 * np.abs(L_p - L_bg)) ** 2
            + (2.4 * np.abs(a_p - a_bg)) ** 2
            + (2.4 * np.abs(b_p - b_bg)) ** 2
        )

        cd_cross_thr = 12.0 * lum_scale
        cd_stay_thr = 10.0 * lum_scale
        cd_rim_thr = 20.0 * max(0.68, lum_scale)
        rim_labs = []
        for r_i in range(len(t_rays)):
            idx_cross = np.where((d_vals >= 0) & (cd_face[r_i] >= cd_cross_thr))[0]
            if len(idx_cross) > 0:
                j0 = int(idx_cross[0])
                j_hi = min(len(d_vals), j0 + 5)
                rim_labs.append(
                    np.median(np.stack([L_p[r_i, j0:j_hi], a_p[r_i, j0:j_hi], b_p[r_i, j0:j_hi]], axis=-1), axis=0)
                )
        if not rim_labs:
            side_profiles.append((p1, p2, v_dir, n_out, 0.0, 2.0, []))
            continue

        rim_med = np.median(np.array(rim_labs, dtype=np.float32), axis=0)
        rim_chroma = float(np.hypot(2.4 * (rim_med[1] - a_bg), 2.4 * (rim_med[2] - b_bg)))
        cd_rim = np.sqrt(
            (0.9 * np.abs(L_p - rim_med[0])) ** 2
            + (2.2 * np.abs(a_p - rim_med[1])) ** 2
            + (2.2 * np.abs(b_p - rim_med[2])) ** 2
        )

        d_in_list, d_out_list, ray_pts = [], [], []
        return_bright_cnt = 0
        for r_i in range(len(t_rays)):
            idx_cross = np.where((d_vals >= 0) & (cd_face[r_i] >= cd_cross_thr))[0]
            if len(idx_cross) == 0:
                continue
            j0 = int(idx_cross[0])
            j_end = j0
            for j in range(j0, len(d_vals)):
                if cd_rim[r_i, j] <= cd_rim_thr and cd_face[r_i, j] >= cd_stay_thr:
                    j_end = j
                else:
                    break
            d_in_r = float(d_vals[j0])
            d_out_r = float(d_vals[j_end])
            if (d_out_r - d_in_r) <= 10.0 and (j_end + 2) < len(d_vals):
                outer_L = float(np.max(L_p[r_i, j_end + 1:min(len(d_vals), j_end + 6)]))
                if outer_L >= max(L_bg - 35.0, float(rim_med[0]) + 16.0):
                    return_bright_cnt += 1
            d_in_list.append(d_in_r)
            d_out_list.append(d_out_r)
            d_tgt = d_in_r + border_frac * max(0.0, d_out_r - d_in_r)
            ray_pts.append(base[r_i] + d_tgt * n_out)

        d_in_m = float(np.median(d_in_list)) if d_in_list else 0.0
        d_out_m = float(np.median(d_out_list)) if d_out_list else 4.0
        ret_ratio = (return_bright_cnt / float(len(d_in_list))) if d_in_list else 0.0
        rim_chroma_thr = max(8.0, 12.0 * lum_scale)
        if rim_chroma >= rim_chroma_thr or ret_ratio >= 0.45:
            sides_with_real_border += 1
        side_profiles.append((p1, p2, v_dir, n_out, d_in_m, d_out_m, ray_pts))

    if sides_with_real_border < 2 and is_neutral_white_3d:
        ordered_local = order_quad_corners(
            [[float(pt[0] + rx1), float(pt[1] + ry1)] for pt in quad_inner]
        )
        ql = np.array(ordered_local, dtype=np.float32)
        wf = float(np.linalg.norm(ql[3] - ql[0]))
        hf = float(np.linalg.norm(ql[1] - ql[0]))
        if hf >= 16.0 and (1.10 <= (wf / (hf + 1e-5)) <= 6.2):
            if return_local_float:
                return ordered_local
            return [
                [
                    int(max(0, min(w_orig - 1, round(p[0] * scale_x)))),
                    int(max(0, min(h_orig - 1, round(p[1] * scale_y)))),
                ]
                for p in ordered_local
            ]

    widths = [max(0.0, sp[5] - sp[4]) for sp in side_profiles if sp[6]]
    med_w = float(np.median(widths)) if widths else (10.0 if h_r >= 95.0 else 5.0)
    w_cap_pad = 3.0 if h_r >= 95.0 else 2.5

    final_lines = []
    line_fit_errs = []
    line_mids = []
    for p1, p2, v_dir, n_out, d_in_m, d_out_m, ray_pts in side_profiles:
        w_clamped = min(max(0.0, d_out_m - d_in_m), max(3.5, med_w + w_cap_pad))
        d_shift = min(float(max_scan - 2), d_in_m + border_frac * w_clamped)
        mid_s = (p1 + p2) * 0.5
        mid_shifted = mid_s + d_shift * n_out
        line_mids.append((mid_shifted, n_out))
        if len(ray_pts) >= 12:
            rp = np.array(ray_pts, dtype=np.float32)
            d_rp = (rp - mid_s[None, :]) @ n_out
            inliers = rp[np.abs(d_rp - d_shift) <= 2.5]
            if len(inliers) >= 10:
                vx, vy, x0, y0 = [float(val) for val in cv2.fitLine(inliers, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()]
                ang_init = float(np.degrees(np.arctan2(v_dir[1], v_dir[0])))
                ang_fit = float(np.degrees(np.arctan2(vy, vx)))
                if _angle_diff_180(ang_fit, ang_init) <= 2.2:
                    err = float(np.mean(np.abs((inliers[:, 0] - x0) * vy - (inliers[:, 1] - y0) * vx)))
                    bloat_pen = max(0.0, (d_out_m - d_in_m) - (med_w + 2.0)) * 0.6
                    final_lines.append([vx, vy, x0, y0])
                    line_fit_errs.append(err + bloat_pen)
                    continue
        final_lines.append([float(v_dir[0]), float(v_dir[1]), float(mid_shifted[0]), float(mid_shifted[1])])
        line_fit_errs.append(2.5 + max(0.0, (d_out_m - d_in_m) - (med_w + 2.0)))

    for k_a, k_b, max_ang in ((1, 3, 2.0), (0, 2, 3.5)):
        vx1, vy1, x1_l, y1_l = final_lines[k_a]
        vx2, vy2, x2_l, y2_l = final_lines[k_b]
        ang1 = float(np.degrees(np.arctan2(vy1, vx1)))
        ang2 = float(np.degrees(np.arctan2(vy2, vx2)))
        if _angle_diff_180(ang1, ang2) > max_ang:
            if line_fit_errs[k_a] <= line_fit_errs[k_b]:
                ref_v = (vx1, vy1)
                tgt_k = k_b
            else:
                ref_v = (vx2, vy2)
                tgt_k = k_a
            mid_tgt = line_mids[tgt_k][0]
            final_lines[tgt_k] = [float(ref_v[0]), float(ref_v[1]), float(mid_tgt[0]), float(mid_tgt[1])]

    new_corners_local: List[List[float]] = []
    for k in range(4):
        pt = line_intersection(final_lines[(k - 1) % 4], final_lines[k])
        if pt is None or np.hypot(pt[0] - q_loc[k][0], pt[1] - q_loc[k][1]) > (max_scan + 10.0):
            pt = [float(q_loc[k][0]), float(q_loc[k][1])]
        new_corners_local.append([float(pt[0] + bx1 + rx1), float(pt[1] + by1 + ry1)])

    ordered_local = order_quad_corners(new_corners_local)
    ql = np.array(ordered_local, dtype=np.float32)
    wf = float(np.linalg.norm(ql[3] - ql[0]))
    hf = float(np.linalg.norm(ql[1] - ql[0]))
    if hf < 16.0 or not (1.10 <= (wf / (hf + 1e-5)) <= 6.2):
        return None

    if return_local_float:
        return ordered_local

    return [
        [
            int(max(0, min(w_orig - 1, round(p[0] * scale_x)))),
            int(max(0, min(h_orig - 1, round(p[1] * scale_y)))),
        ]
        for p in ordered_local
    ]


def _refine_ev_quad_to_ink_centerline(
    roi_bgr: np.ndarray,
    init_pts_local: np.ndarray,
    mode: str = "blue"
) -> List[List[float]]:
    """Hút khít 4 cạnh hộp trụ sạc EV [TL, BL, BR, TR] vào đúng tim nét viền (xanh lá Formex hoặc xanh dương/ngọc giấy)."""
    h, w = roi_bgr.shape[:2]
    b = roi_bgr[:, :, 0].astype(np.float32)
    g = roi_bgr[:, :, 1].astype(np.float32)
    r = roi_bgr[:, :, 2].astype(np.float32)

    if mode == "green":
        green_excess = np.clip(g - np.maximum(r, b), 0.0, 255.0)
        energy = cv2.GaussianBlur(green_excess, (5, 5), 0)
        min_asp, max_asp, max_corner_shift = 1.10, 3.6, 36.0
        offsets = np.linspace(-14.0, 14.0, 29, dtype=np.float32)
    else:
        gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
        teal_contrast = np.clip(np.minimum(b, g) - r, 0.0, 255.0)
        cyan_contrast = np.clip((b + g) * 0.5 - r, 0.0, 255.0)
        bg_g = float(np.percentile(gray, 80))
        darkness = np.clip(bg_g - gray, 0.0, 255.0)
        energy = cv2.GaussianBlur(0.55 * teal_contrast + 0.30 * cyan_contrast + 0.15 * darkness, (3, 3), 0)
        min_asp, max_asp, max_corner_shift = 1.6, 6.2, 22.0
        offsets = np.linspace(-8.0, 8.0, 33, dtype=np.float32)

    pts = np.array(order_quad_corners(init_pts_local), dtype=np.float32)
    center = np.mean(pts, axis=0)
    top_mid = (pts[0] + pts[3]) * 0.5
    bot_mid = (pts[1] + pts[2]) * 0.5
    left_mid = (pts[0] + pts[1]) * 0.5
    right_mid = (pts[3] + pts[2]) * 0.5
    u_x = (right_mid - left_mid) * 0.5
    u_y = (bot_mid - top_mid) * 0.5
    inner_ev_poly = np.array([
        center - 0.74 * u_x - 0.56 * u_y,
        center - 0.74 * u_x + 0.56 * u_y,
        center + 0.74 * u_x + 0.56 * u_y,
        center + 0.74 * u_x - 0.56 * u_y,
    ], dtype=np.float32)
    cv2.fillPoly(energy, [np.round(inner_ev_poly).astype(np.int32)], 0.0)

    angles_deg = np.linspace(-4.0, 4.0, 9, dtype=np.float32) if mode == "green" else np.linspace(-3.0, 3.0, 7, dtype=np.float32)
    t_samples = np.linspace(0.14, 0.86, 21, dtype=np.float32)

    fitted_lines = []
    for k in range(4):
        p1 = pts[k]
        p2 = pts[(k + 1) % 4]
        mid = (p1 + p2) * 0.5
        v = p2 - p1
        v_len = float(np.linalg.norm(v)) + 1e-6
        v_dir = v / v_len

        best_e = -1.0
        best_line = [float(v_dir[0]), float(v_dir[1]), float(mid[0]), float(mid[1])]

        for da in angles_deg:
            rad = np.deg2rad(da)
            ca, sa = float(np.cos(rad)), float(np.sin(rad))
            vr = np.array([v_dir[0] * ca - v_dir[1] * sa, v_dir[0] * sa + v_dir[1] * ca], dtype=np.float32)
            nr = np.array([-vr[1], vr[0]], dtype=np.float32)
            s_vals = (t_samples - 0.5) * v_len
            base_seg = mid[None, :] + s_vals[:, None] * vr[None, :]
            grid = base_seg[None, :, :] + offsets[:, None, None] * nr[None, None, :]
            xs = np.clip(np.round(grid[:, :, 0]).astype(np.int32), 0, w - 1)
            ys = np.clip(np.round(grid[:, :, 1]).astype(np.int32), 0, h - 1)
            vals = np.mean(energy[ys, xs], axis=1) - 0.08 * np.abs(offsets)
            idx_max = int(np.argmax(vals))
            if float(vals[idx_max]) > best_e:
                best_e = float(vals[idx_max])
                d_opt = float(offsets[idx_max])
                p0 = mid + d_opt * nr
                best_line = [float(vr[0]), float(vr[1]), float(p0[0]), float(p0[1])]

        fitted_lines.append(best_line)

    new_corners = []
    for k in range(4):
        pt = line_intersection(fitted_lines[(k - 1) % 4], fitted_lines[k])
        if pt is None or np.hypot(pt[0] - pts[k][0], pt[1] - pts[k][1]) > max_corner_shift:
            pt = [float(pts[k][0]), float(pts[k][1])]
        new_corners.append(pt)

    ordered = order_quad_corners(new_corners)
    q = np.array(ordered, dtype=np.float32)
    wf = float(np.linalg.norm(q[3] - q[0]))
    hf = float(np.linalg.norm(q[1] - q[0]))
    if hf < 18.0 or not (min_asp <= (wf / (hf + 1e-5)) <= max_asp):
        return order_quad_corners(pts)
    return ordered


def _compute_board_frame_from_slots(
    slots_dict: Dict[str, List[List[int]]],
    scale_x: float,
    scale_y: float,
) -> Optional[Dict[str, Any]]:
    """Tính hệ trục tọa độ chuẩn của sa bàn (r_vec: Slot 1->4, d_vec: hướng về phía trụ EV) từ 4 ô đỗ chữ P."""
    if not (slots_dict and all(s in slots_dict and len(slots_dict[s]) == 4 for s in ["Slot 1", "Slot 2", "Slot 3", "Slot 4"])):
        return None
    s_list = [
        np.array(slots_dict[f"Slot {i}"], dtype=np.float32) / np.array([scale_x, scale_y], dtype=np.float32)
        for i in range(1, 5)
    ]
    centers = np.array([np.mean(s, axis=0) for s in s_list], dtype=np.float32)
    row_line = cv2.fitLine(centers, cv2.DIST_L2, 0, 0.01, 0.01)
    r_vec = np.array([float(row_line[0][0]), float(row_line[1][0])], dtype=np.float32)
    r_norm = float(np.linalg.norm(r_vec))
    if r_norm < 1e-4:
        return None
    r_vec /= r_norm
    if float(np.dot(r_vec, centers[3] - centers[0])) < 0.0:
        r_vec = -r_vec

    d_vec = np.array([-r_vec[1], r_vec[0]], dtype=np.float32)
    origin = np.mean(centers, axis=0)

    proj_r = [(s - origin[None, :]) @ r_vec for s in s_list]
    proj_d = [(s - origin[None, :]) @ d_vec for s in s_list]
    avg_slot_h = float(np.mean([float(np.max(pd) - np.min(pd)) for pd in proj_d]))
    if avg_slot_h < 35.0:
        return None

    return {
        "r_vec": r_vec,
        "d_vec": d_vec,
        "origin": origin,
        "proj_r": proj_r,
        "proj_d": proj_d,
        "avg_slot_h": avg_slot_h,
        "row_angle_deg": float(np.degrees(np.arctan2(r_vec[1], r_vec[0]))),
    }


def _warp_canonical_ev_strip(
    f1080: np.ndarray,
    r_vec: np.ndarray,
    d_vec: np.ndarray,
    origin: np.ndarray,
    proj_r: List[np.ndarray],
    proj_d: List[np.ndarray],
    avg_slot_h: float,
) -> Optional[Dict[str, Any]]:
    """Xoay & chuẩn hóa tỷ lệ (scale-normalize) dải vùng tìm trụ sạc EV về phương nằm ngang 0° bất biến mọi góc xoay."""
    s_norm = float(np.clip(280.0 / max(avg_slot_h, 60.0), 0.75, 1.85))
    r_min = float(min(np.min(pr) for pr in proj_r))
    r_max = float(max(np.max(pr) for pr in proj_r))
    r_pad = max(90.0, 0.35 * avg_slot_h)
    r_left = r_min - r_pad
    r_right = r_max + r_pad
    r_mid = 0.5 * (float(np.max(proj_r[1])) + float(np.min(proj_r[2])))

    d_top = float(min(np.max(pd) for pd in proj_d)) + 2.0
    d_max_rear = float(max(np.max(pd) for pd in proj_d))

    img_corners = np.array(
        [[0.0, 0.0], [float(STD_WIDTH), 0.0], [float(STD_WIDTH), float(STD_HEIGHT)], [0.0, float(STD_HEIGHT)]],
        dtype=np.float32,
    )
    img_d_max = float(np.max((img_corners - origin[None, :]) @ d_vec))
    d_bot = min(img_d_max + 8.0, d_max_rear + max(250.0, 1.65 * avg_slot_h))
    if d_bot - d_top < 36.0:
        return None

    strip_w = int(np.clip(np.ceil((r_right - r_left) * s_norm), 160, 2200))
    strip_h = int(np.clip(np.ceil((d_bot - d_top) * s_norm), 60, 900))
    p0 = origin + r_left * r_vec + d_top * d_vec

    is_axis_aligned = (
        float(r_vec[0]) > 0.998 and abs(float(r_vec[1])) < 0.015
        and float(d_vec[1]) > 0.998 and abs(float(d_vec[0])) < 0.015
        and abs(s_norm - 1.0) < 0.03
    )
    if is_axis_aligned:
        sx0 = int(round(float(p0[0])))
        sy0 = int(round(float(p0[1])))
        cw = int(np.clip(np.ceil(r_right - r_left), 160, 2200))
        ch = int(np.clip(np.ceil(d_bot - d_top), 60, 900))
        if sx0 >= 0 and sy0 >= 0 and (sx0 + cw) <= STD_WIDTH and (sy0 + ch) <= STD_HEIGHT:
            strip = f1080[sy0:sy0 + ch, sx0:sx0 + cw]
            M_rect = np.array([[1.0, 0.0, float(-sx0)], [0.0, 1.0, float(-sy0)]], dtype=np.float32)
            M_inv = np.array([[1.0, 0.0, float(sx0)], [0.0, 1.0, float(sy0)]], dtype=np.float32)
            return {
                "strip": strip,
                "valid_mask": None,
                "M_rect": M_rect,
                "M_inv": M_inv,
                "mid_x": float(r_mid - r_left),
                "x1_range": (
                    int(max(0, round(float(np.min(proj_r[0])) - 28.0 - r_left))),
                    int(min(cw, round(float(np.max(proj_r[1])) + 28.0 - r_left))),
                ),
                "x2_range": (
                    int(max(0, round(float(np.min(proj_r[2])) - 28.0 - r_left))),
                    int(min(cw, round(float(np.max(proj_r[3])) + 20.0 - r_left))),
                ),
            }

    M_rect = np.array(
        [
            [s_norm * float(r_vec[0]), s_norm * float(r_vec[1]), -s_norm * float(np.dot(p0, r_vec))],
            [s_norm * float(d_vec[0]), s_norm * float(d_vec[1]), -s_norm * float(np.dot(p0, d_vec))],
        ],
        dtype=np.float32,
    )
    M_inv = cv2.invertAffineTransform(M_rect).astype(np.float32)

    strip = cv2.warpAffine(
        f1080,
        M_rect,
        (strip_w, strip_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    strip_src_corners = _apply_affine_pts(
        [[0.0, 0.0], [float(strip_w), 0.0], [float(strip_w), float(strip_h)], [0.0, float(strip_h)]],
        M_inv,
    )
    all_inside = bool(
        np.all(strip_src_corners[:, 0] >= 0.0)
        and np.all(strip_src_corners[:, 0] <= float(STD_WIDTH))
        and np.all(strip_src_corners[:, 1] >= 0.0)
        and np.all(strip_src_corners[:, 1] <= float(STD_HEIGHT))
    )
    if all_inside:
        valid_mask: Optional[np.ndarray] = None
    else:
        valid_mask = np.zeros((strip_h, strip_w), dtype=np.uint8)
        corners_in_strip = np.round(_apply_affine_pts(img_corners, M_rect)).astype(np.int32)
        cv2.fillConvexPoly(valid_mask, corners_in_strip, 255)
        if float(np.mean(valid_mask > 0)) < 0.06:
            return None

    mid_x_s = float((r_mid - r_left) * s_norm)
    x1_min_s = int(max(0, round((float(np.min(proj_r[0])) - 28.0 - r_left) * s_norm)))
    x1_max_s = int(min(strip_w, round((float(np.max(proj_r[1])) + 28.0 - r_left) * s_norm)))
    x2_min_s = int(max(0, round((float(np.min(proj_r[2])) - 28.0 - r_left) * s_norm)))
    x2_max_s = int(min(strip_w, round((float(np.max(proj_r[3])) + 20.0 - r_left) * s_norm)))

    return {
        "strip": strip,
        "valid_mask": valid_mask,
        "M_rect": M_rect,
        "M_inv": M_inv,
        "mid_x": mid_x_s,
        "x1_range": (x1_min_s, x1_max_s),
        "x2_range": (x2_min_s, x2_max_s),
    }


def _detect_ev_pair_in_canonical_strip(
    strip: np.ndarray,
    valid_mask: Optional[np.ndarray],
    mid_x: float,
    x1_range: Tuple[int, int],
    x2_range: Tuple[int, int],
    M_inv: np.ndarray,
    *,
    allow_color_fallbacks: bool = True,
) -> Tuple[Optional[List[List[float]]], Optional[List[List[float]]]]:
    """Pipeline 3 tầng nhận diện 2 trụ sạc EV trong không gian chuẩn hóa ngang 0° (trả về tọa độ float trên strip)."""
    strip_h, strip_w = strip.shape[:2]
    if strip_h < 45 or strip_w < 120:
        return None, None

    k5 = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    k9 = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))

    ev1_anchor, ev2_anchor = _find_ev_text_anchors_in_roi(
        strip, 0, mid_x, valid_mask=valid_mask, inv_to_1080=M_inv, return_all=False
    )
    b1: Optional[List[List[float]]] = (
        _trace_ev_boundary_around_text(
            strip, ev1_anchor, 0, 0.0, 1.0, 1.0, strip_w, strip_h, return_local_float=True, valid_mask=valid_mask
        )
        if ev1_anchor is not None else None
    )
    b2: Optional[List[List[float]]] = (
        _trace_ev_boundary_around_text(
            strip, ev2_anchor, 0, 0.0, 1.0, 1.0, strip_w, strip_h, return_local_float=True, valid_mask=valid_mask
        )
        if ev2_anchor is not None else None
    )

    def _project_twin_ev_box(
        anc_bad: Dict[str, Any], q_ref: np.ndarray, anc_ref: Dict[str, Any]
    ) -> List[List[float]]:
        ref_cx, ref_cy = float(anc_ref["cx"]), float(anc_ref["cy"])
        bad_cx, bad_cy = float(anc_bad["cx"]), float(anc_bad["cy"])
        sc_x = float(np.clip(float(anc_bad["w"]) / max(10.0, float(anc_ref["w"])), 0.88, 1.12))
        sc_y = float(np.clip(float(anc_bad["h"]) / max(10.0, float(anc_ref["h"])), 0.88, 1.12))
        ref_w = float(np.linalg.norm(q_ref[3] - q_ref[0])) * sc_x
        ref_h = float(np.linalg.norm(q_ref[1] - q_ref[0])) * sc_y
        c_ref = np.mean(q_ref, axis=0)
        off_x = (float(c_ref[0]) - ref_cx) * sc_x
        off_y = (float(c_ref[1]) - ref_cy) * sc_y
        cx_n = bad_cx + off_x
        cy_n = bad_cy + off_y
        hw, hh = 0.5 * ref_w, 0.5 * ref_h
        fixed = np.array([
            [cx_n - hw, cy_n - hh],
            [cx_n - hw, cy_n + hh],
            [cx_n + hw, cy_n + hh],
            [cx_n + hw, cy_n - hh],
        ], dtype=np.float32)
        fixed[:, 0] = np.clip(fixed[:, 0], 0.0, float(strip_w - 1))
        fixed[:, 1] = np.clip(fixed[:, 1], 0.0, float(strip_h - 1))
        return [[float(p[0]), float(p[1])] for p in fixed]

    if b1 is not None and b2 is None and ev1_anchor is not None and ev2_anchor is not None and float(ev2_anchor.get("score", 0.0)) >= 0.65:
        b2 = _project_twin_ev_box(ev2_anchor, np.asarray(b1, dtype=np.float32), ev1_anchor)
    elif b2 is not None and b1 is None and ev1_anchor is not None and ev2_anchor is not None and float(ev1_anchor.get("score", 0.0)) >= 0.65:
        b1 = _project_twin_ev_box(ev1_anchor, np.asarray(b2, dtype=np.float32), ev2_anchor)

    if b1 is not None and b2 is not None and ev1_anchor is not None and ev2_anchor is not None:
        q1 = np.asarray(b1, dtype=np.float32)
        q2 = np.asarray(b2, dtype=np.float32)
        w1 = float(np.linalg.norm(q1[3] - q1[0]))
        h1 = float(np.linalg.norm(q1[1] - q1[0]))
        w2 = float(np.linalg.norm(q2[3] - q2[0]))
        h2 = float(np.linalg.norm(q2[1] - q2[0]))
        a1, a2 = w1 * h1, w2 * h2

        def _clamp_bloated_ev(
            q_bad: np.ndarray, anc_bad: Dict[str, Any], q_ref: np.ndarray, anc_ref: Dict[str, Any]
        ) -> List[List[float]]:
            return _project_twin_ev_box(anc_bad, q_ref, anc_ref)

        top1 = float(ev1_anchor["cy"]) - float(np.min(q1[:, 1]))
        bot1 = float(np.max(q1[:, 1])) - float(ev1_anchor["cy"])
        top2 = float(ev2_anchor["cy"]) - float(np.min(q2[:, 1]))
        bot2 = float(np.max(q2[:, 1])) - float(ev2_anchor["cy"])
        rel_h1 = h1 / max(10.0, float(ev1_anchor["h"]))
        rel_h2 = h2 / max(10.0, float(ev2_anchor["h"]))
        asp1 = w1 / max(1.0, h1)
        asp2 = w2 / max(1.0, h2)
        q1_roof_bloat = (h1 > 1.18 * h2 and (top1 > 1.25 * max(12.0, bot1) or (rel_h1 > 1.30 * rel_h2 and asp1 < 0.85 * asp2)))
        q2_roof_bloat = (h2 > 1.18 * h1 and (top2 > 1.25 * max(12.0, bot2) or (rel_h2 > 1.30 * rel_h1 and asp2 < 0.85 * asp1)))

        if a1 > 1.48 * a2 or h1 > 1.32 * h2 or w1 > 1.32 * w2 or q1_roof_bloat:
            b1 = _clamp_bloated_ev(q1, ev1_anchor, q2, ev2_anchor)
        elif a2 > 1.48 * a1 or h2 > 1.32 * h1 or w2 > 1.32 * w1 or q2_roof_bloat:
            b2 = _clamp_bloated_ev(q2, ev2_anchor, q1, ev1_anchor)

    if (b1 is not None and b2 is not None) or not allow_color_fallbacks:
        return b1, b2

    if (b1 is None or b2 is None) and strip_h >= 80:
        sw, sh = max(40, strip_w // 2), max(20, strip_h // 2)
        sx_inv = float(strip_w) / float(sw)
        sy_inv = float(strip_h) / float(sh)
        roi_small = cv2.resize(strip, (sw, sh), interpolation=cv2.INTER_LINEAR)
        roi_hsv = cv2.cvtColor(roi_small, cv2.COLOR_BGR2HSV)
        green_hsv = cv2.inRange(roi_hsv, (38, 14, 70), (88, 175, 255))
        if valid_mask is not None:
            vs = cv2.resize(valid_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
            green_hsv[vs == 0] = 0

        if cv2.countNonZero(green_hsv) >= 600:
            b_ch = roi_small[:, :, 0].astype(np.int16)
            g_ch = roi_small[:, :, 1].astype(np.int16)
            r_ch = roi_small[:, :, 2].astype(np.int16)
            g_exc = g_ch - np.maximum(r_ch, b_ch)
            green_mask = np.where((green_hsv > 0) & (g_exc >= 7), np.uint8(255), np.uint8(0))
        else:
            green_mask = None

        if green_mask is not None and cv2.countNonZero(green_mask) >= 600:
            closed = cv2.morphologyEx(green_mask, cv2.MORPH_CLOSE, k9)
            cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            left_cands: List[Tuple[float, np.ndarray]] = []
            right_cands: List[Tuple[float, np.ndarray]] = []

            for c in cnts:
                if cv2.contourArea(c) < 850.0:
                    continue
                hull = cv2.convexHull(c)
                rect_o = cv2.minAreaRect(hull)
                (cx_s, cy_s), (w_s, h_s), ang_o = _normalize_min_area_rect(rect_o)
                cx_o, cy_o = cx_s * sx_inv, cy_s * sy_inv
                w_o, h_o = w_s * sx_inv, h_s * sy_inv
                aspect_o = w_o / (h_o + 1e-5)

                if not (150.0 <= w_o <= 520.0 and 85.0 <= h_o <= 310.0 and 1.15 <= aspect_o <= 3.2):
                    continue
                if _angle_diff_180(ang_o, 0.0) > 22.0:
                    continue

                bx, by, bw, bh = cv2.boundingRect(hull)
                border_px = int(np.count_nonzero(green_mask[by:by + bh, bx:bx + bw])) * 4
                if border_px < 2400:
                    continue

                ix1 = max(0, bx + int(0.18 * bw))
                iy1 = max(0, by + int(0.18 * bh))
                ix2 = min(sw, bx + int(0.82 * bw))
                iy2 = min(sh, by + int(0.82 * bh))
                if ix2 <= ix1 + 10 or iy2 <= iy1 + 8:
                    continue
                inter_bgr = roi_small[iy1:iy2, ix1:ix2]
                inter_hsv = roi_hsv[iy1:iy2, ix1:ix2]
                inter_green = green_mask[iy1:iy2, ix1:ix2]
                if float(np.mean(inter_green > 0)) > 0.28:
                    continue
                white_ratio = float(np.mean((inter_hsv[:, :, 1] < 52) & (inter_hsv[:, :, 2] > 95)))
                if white_ratio < 0.45:
                    continue
                inter_gray = cv2.cvtColor(inter_bgr, cv2.COLOR_BGR2GRAY)
                p80 = float(np.percentile(inter_gray, 80))
                dark_ev_ratio = float(np.mean(inter_gray < (p80 - 25.0)))
                if dark_ev_ratio < 0.03:
                    continue

                rect_snug = ((cx_o, cy_o), (max(40.0, w_o - 10.0), max(30.0, h_o - 10.0)), ang_o)
                snug_pts = np.array(order_quad_corners(cv2.boxPoints(rect_snug)), dtype=np.float32)
                score = (
                    border_px * 1.5
                    + white_ratio * 25000.0
                    + min(0.30, dark_ev_ratio) * 30000.0
                    - abs(aspect_o - 1.65) * 6000.0
                )
                if cx_o < mid_x:
                    left_cands.append((score, snug_pts))
                else:
                    right_cands.append((score, snug_pts))

            def _finalize_green(cands_list: List[Tuple[float, np.ndarray]]) -> Optional[List[List[float]]]:
                if not cands_list:
                    return None
                cands_list.sort(key=lambda item: item[0], reverse=True)
                pts_full = cands_list[0][1]
                pad = 28
                px1 = int(max(0, np.floor(np.min(pts_full[:, 0])) - pad))
                py1 = int(max(0, np.floor(np.min(pts_full[:, 1])) - pad))
                px2 = int(min(strip_w, np.ceil(np.max(pts_full[:, 0])) + pad))
                py2 = int(min(strip_h, np.ceil(np.max(pts_full[:, 1])) + pad))
                local_pts = pts_full - np.array([px1, py1], dtype=np.float32)
                refined = _refine_ev_quad_to_ink_centerline(strip[py1:py2, px1:px2], local_pts, mode="green")
                return [[float(pt[0] + px1), float(pt[1] + py1)] for pt in refined]

            if b1 is None:
                b1 = _finalize_green(left_cands)
            if b2 is None:
                b2 = _finalize_green(right_cands)

    twin_row_cy: Optional[float] = None
    for ref_b in (b1, b2):
        if ref_b is not None:
            q_ref = np.asarray(ref_b, dtype=np.float32)
            if float(np.linalg.norm(q_ref[1] - q_ref[0])) >= 115.0:
                twin_row_cy = float(np.mean(q_ref[:, 1]))
                break

    def _find_box_from_binary(
        bin_patch: np.ndarray, roi_bgr: np.ndarray, xmin: int, ymin: int, close_kernel: np.ndarray
    ) -> Optional[List[List[float]]]:
        closed = cv2.morphologyEx(bin_patch, cv2.MORPH_CLOSE, close_kernel)
        cnts, hierarchy = cv2.findContours(closed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        if hierarchy is None or len(cnts) == 0:
            return None
        hierarchy = hierarchy[0]
        roi_h, roi_w_i = bin_patch.shape[:2]
        roi_w = float(roi_w_i)
        roi_hsv_chk = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
        cands = []
        for i, c in enumerate(cnts):
            if hierarchy[i][3] != -1:
                continue
            a = cv2.contourArea(c)
            if a < 2200 or a > 40000:
                continue
            rect_outer = cv2.minAreaRect(c)
            (cx_o, cy_o), (w_o, h_o), ang_o = _normalize_min_area_rect(rect_outer)
            aspect_o = w_o / (h_o + 1e-5)
            if not (120.0 <= w_o <= 340.0 and 28.0 <= h_o <= 115.0 and 1.8 <= aspect_o <= 5.8):
                continue
            if _angle_diff_180(ang_o, 0.0) > 25.0:
                continue

            orig_ctr = _apply_affine_pts([[float(cx_o + xmin), float(cy_o + ymin)]], M_inv)[0]
            if orig_ctr[1] > 975.0 and orig_ctr[0] < 720.0:
                continue
            if twin_row_cy is not None and abs(float(cy_o + ymin) - twin_row_cy) > 105.0:
                continue

            outer_pts = np.array(order_quad_corners(cv2.boxPoints(rect_outer)), dtype=np.float32)
            bx0 = int(max(0, np.min(outer_pts[:, 0])))
            by0 = int(max(0, np.min(outer_pts[:, 1])))
            bx1 = int(min(roi_w_i, np.max(outer_pts[:, 0])))
            by1 = int(min(roi_h, np.max(outer_pts[:, 1])))
            bw0, bh0 = bx1 - bx0, by1 - by0
            if bw0 >= 24 and bh0 >= 14:
                ix0, iy0 = bx0 + int(0.18 * bw0), by0 + int(0.22 * bh0)
                ix1, iy1 = bx0 + int(0.82 * bw0), by0 + int(0.78 * bh0)
                if ix1 > ix0 + 8 and iy1 > iy0 + 6:
                    in_hsv = roi_hsv_chk[iy0:iy1, ix0:ix1]
                    in_bin = bin_patch[iy0:iy1, ix0:ix1]
                    bright_paper_ratio = float(np.mean((in_hsv[:, :, 2] > 68) & (in_hsv[:, :, 1] < 115)))
                    solid_bin_ratio = float(np.mean(in_bin > 0))
                    if bright_paper_ratio < 0.30 or solid_bin_ratio > 0.58:
                        continue

            child_idx = hierarchy[i][2]
            inner_pts = None
            max_inner_area = 0.0
            while child_idx != -1:
                child_a = cv2.contourArea(cnts[child_idx])
                if child_a > max_inner_area and child_a > 1200.0:
                    cand_inner = cv2.minAreaRect(cnts[child_idx])
                    (cx_i, cy_i), (w_i, h_i), ang_i = _normalize_min_area_rect(cand_inner)
                    dw_oi = w_o - w_i
                    dh_oi = h_o - h_i
                    if (
                        w_i > 95.0 and h_i > 18.0 and
                        2.0 <= dw_oi <= 24.0 and
                        2.0 <= dh_oi <= 24.0 and
                        abs(cx_i - cx_o) <= 12.0 and
                        abs(cy_i - cy_o) <= 12.0 and
                        1.5 <= (w_i / (h_i + 1e-5)) <= 6.2 and
                        _angle_diff_180(ang_i, ang_o) <= 14.0
                    ):
                        cand_pts = np.array(order_quad_corners(cv2.boxPoints(cand_inner)), dtype=np.float32)
                        if float(np.max(np.linalg.norm(outer_pts - cand_pts, axis=1))) <= 22.0:
                            max_inner_area = child_a
                            inner_pts = cand_pts
                child_idx = hierarchy[child_idx][0]

            if inner_pts is not None:
                snug_pts = (outer_pts + inner_pts) * 0.5
            else:
                rect_snug = ((cx_o, cy_o), (max(10.0, w_o - 7.0), max(10.0, h_o - 7.0)), ang_o)
                snug_pts = np.array(order_quad_corners(cv2.boxPoints(rect_snug)), dtype=np.float32)

            w_final = float(np.linalg.norm(snug_pts[3] - snug_pts[0]))
            h_final = float(np.linalg.norm(snug_pts[1] - snug_pts[0]))
            if h_final < 18.0 or not (1.6 <= (w_final / (h_final + 1e-5)) <= 6.0):
                continue

            has_hollow_bonus = 25000.0 if inner_pts is not None else 0.0
            center_penalty = abs(cx_o - roi_w * 0.5) * 12.0
            aspect_penalty = abs((w_final / (h_final + 1e-5)) - 3.2) * 1500.0
            score = has_hollow_bonus + a - aspect_penalty - center_penalty
            cands.append((score, snug_pts))

        if not cands:
            return None
        cands.sort(key=lambda x: x[0], reverse=True)
        refined_local = _refine_ev_quad_to_ink_centerline(roi_bgr, cands[0][1], mode="blue")
        return [[float(pt[0] + xmin), float(pt[1] + ymin)] for pt in refined_local]

    def _extract_box_in_strip(xmin: int, xmax: int) -> Optional[List[List[float]]]:
        xmin = max(0, xmin)
        xmax = min(strip_w, xmax)
        if xmax <= xmin + 40 or strip_h < 30:
            return None
        roi_bgr = strip[:, xmin:xmax]
        roi_gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
        if float(np.max(roi_gray)) - float(np.min(roi_gray)) < 16.0:
            return None
        roi_hsv = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
        vm_sub = valid_mask[:, xmin:xmax] if valid_mask is not None else None

        blue_roi = cv2.inRange(roi_hsv, (55, 20, 30), (138, 255, 240))
        if vm_sub is not None:
            blue_roi[vm_sub == 0] = 0
        if cv2.countNonZero(blue_roi) >= 250:
            found = _find_box_from_binary(blue_roi, roi_bgr, xmin, 0, k5)
            if found is not None:
                return found

            teal_roi = cv2.inRange(roi_hsv, (58, 22, 40), (108, 255, 240))
            if vm_sub is not None:
                teal_roi[vm_sub == 0] = 0
            if cv2.countNonZero(teal_roi) >= 250:
                found = _find_box_from_binary(teal_roi, roi_bgr, xmin, 0, k5)
                if found is not None:
                    return found

        dark_roi = cv2.adaptiveThreshold(
            roi_gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 7
        )
        if vm_sub is not None:
            dark_roi[vm_sub == 0] = 0
        if cv2.countNonZero(dark_roi) < 250:
            return None
        return _find_box_from_binary(dark_roi, roi_bgr, xmin, 0, k5)

    if b1 is None:
        b1 = _extract_box_in_strip(x1_range[0], x1_range[1])
    if b2 is None:
        b2 = _extract_box_in_strip(x2_range[0], x2_range[1])

    return b1, b2


def _estimate_standalone_board_angles(f1080: np.ndarray) -> List[float]:
    """Ước lượng các góc xoay ứng viên (0°..360°) của tờ sa bàn khi chạy nhận diện EV độc lập không có slots_dict."""
    small = cv2.resize(f1080, (480, 270), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    h_ch, s_ch, v_ch = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    is_wood = (
        (((h_ch <= WOOD_HUE_LOW_MAX) | (h_ch >= WOOD_HUE_HIGH_MIN)) & (s_ch >= WOOD_SAT_MIN)) |
        ((h_ch <= WOOD_WARM_HUE_MAX) & (s_ch >= WOOD_WARM_SAT_MIN))
    )
    otsu_val, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    p_thr = max(70, min(150, int(otsu_val * 0.88)))
    p_bin = (gray > p_thr).astype(np.uint8) * 255
    p_bin[is_wood] = 0
    p_bin = cv2.morphologyEx(p_bin, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    n_p, _, s_p, _ = cv2.connectedComponentsWithStats(p_bin)

    base_angles: List[float] = []
    if n_p > 1:
        best_p = 1 + int(np.argmax(s_p[1:, cv2.CC_STAT_AREA]))
        if int(s_p[best_p, cv2.CC_STAT_AREA]) > 4000:
            cnts, _ = cv2.findContours(p_bin, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if cnts:
                c_max = max(cnts, key=cv2.contourArea)
                _, _, ang = _normalize_min_area_rect(cv2.minAreaRect(c_max))
                for offset in (0.0, 180.0, 90.0, -90.0):
                    a = (ang + offset) % 360.0
                    base_angles.append(a)

    for a in (0.0, 180.0, 90.0, 270.0):
        base_angles.append(a)

    dedup: List[float] = []
    for a in base_angles:
        a_norm = a % 360.0
        if all(min(abs(a_norm - d), 360.0 - abs(a_norm - d)) > 8.0 for d in dedup):
            dedup.append(a_norm)
    return dedup


def _standalone_multiscale_ev_detect(
    f1080: np.ndarray,
    scale_x: float,
    scale_y: float,
    w_orig: int,
    h_orig: int,
) -> Tuple[Optional[List[List[int]]], Optional[List[List[int]]]]:
    """Nhận diện trụ sạc EV ở MỌI GÓC ĐỘ (0°..360°) ngay cả khi không truyền `slots_dict`."""
    cand_angles = _estimate_standalone_board_angles(f1080)
    cx, cy = STD_WIDTH * 0.5, STD_HEIGHT * 0.5
    diag = int(np.ceil(np.hypot(STD_WIDTH, STD_HEIGHT)))
    img_corners = np.array(
        [[0.0, 0.0], [float(STD_WIDTH), 0.0], [float(STD_WIDTH), float(STD_HEIGHT)], [0.0, float(STD_HEIGHT)]],
        dtype=np.float32,
    )

    best_angle: Optional[float] = None
    best_anchors: List[Dict[str, Any]] = []
    best_M: Optional[np.ndarray] = None
    best_canvas_wh = (STD_WIDTH, STD_HEIGHT)
    best_rank = (-1, -1.0)

    for ang in cand_angles:
        M_rot = cv2.getRotationMatrix2D((cx, cy), ang, 1.0).astype(np.float32)
        rot_corners = _apply_affine_pts(img_corners, M_rot)
        min_xy = np.min(rot_corners, axis=0)
        max_xy = np.max(rot_corners, axis=0)
        cw = int(min(diag + 4, np.ceil(max_xy[0] - min_xy[0])))
        ch = int(min(diag + 4, np.ceil(max_xy[1] - min_xy[1])))
        M_rot[0, 2] -= float(min_xy[0])
        M_rot[1, 2] -= float(min_xy[1])
        M_inv = cv2.invertAffineTransform(M_rot).astype(np.float32)

        rot_full = cv2.warpAffine(f1080, M_rot, (cw, ch), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        vm_full = np.zeros((ch, cw), dtype=np.uint8)
        cv2.fillConvexPoly(vm_full, np.round(_apply_affine_pts(img_corners, M_rot)).astype(np.int32), 255)
        anchors = _find_ev_text_anchors_in_roi(
            rot_full, 0, None, valid_mask=vm_full, inv_to_1080=M_inv, return_all=True
        )
        if not anchors:
            continue

        selected: List[Dict[str, Any]] = []
        if len(anchors) >= 2:
            best_pair_sc = -1e9
            for a_i, a_j in itertools.combinations(anchors[:6], 2):
                dy = abs(a_i["cy"] - a_j["cy"])
                dx = abs(a_i["cx"] - a_j["cx"])
                avg_h = 0.5 * (a_i["h"] + a_j["h"])
                if dx > max(180.0, 2.5 * avg_h) and dy < max(140.0, 2.8 * avg_h):
                    psc = a_i["score"] + a_j["score"] - 0.001 * dy
                    if psc > best_pair_sc:
                        best_pair_sc = psc
                        selected = sorted([a_i, a_j], key=lambda item: item["cx"])
        if not selected:
            selected = [anchors[0]]

        rank = (len(selected), float(sum(item["score"] for item in selected)))
        if rank > best_rank:
            best_rank = rank
            best_angle = ang
            best_anchors = selected
            best_M = M_rot
            best_canvas_wh = (cw, ch)
            if len(selected) == 2 and rank[1] >= 1.25:
                break

    if best_angle is None or best_M is None or not best_anchors:
        return None, None

    if len(best_anchors) >= 2:
        a_l, a_r = best_anchors[0], best_anchors[1]
        delta_ang = float(np.degrees(np.arctan2(a_r["cy"] - a_l["cy"], a_r["cx"] - a_l["cx"])))
        if 2.5 < abs(delta_ang) <= 22.0:
            refined_ang = (best_angle + delta_ang) % 360.0
            M_ref = cv2.getRotationMatrix2D((cx, cy), refined_ang, 1.0).astype(np.float32)
            rc_ref = _apply_affine_pts(img_corners, M_ref)
            min_r = np.min(rc_ref, axis=0)
            max_r = np.max(rc_ref, axis=0)
            cw_r = int(min(diag + 4, np.ceil(max_r[0] - min_r[0])))
            ch_r = int(min(diag + 4, np.ceil(max_r[1] - min_r[1])))
            M_ref[0, 2] -= float(min_r[0])
            M_ref[1, 2] -= float(min_r[1])
            M_ref_inv = cv2.invertAffineTransform(M_ref).astype(np.float32)
            rot_ref = cv2.warpAffine(f1080, M_ref, (cw_r, ch_r), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            vm_ref = np.zeros((ch_r, cw_r), dtype=np.uint8)
            cv2.fillConvexPoly(vm_ref, np.round(_apply_affine_pts(img_corners, M_ref)).astype(np.int32), 255)
            ancs_ref = _find_ev_text_anchors_in_roi(
                rot_ref, 0, None, valid_mask=vm_ref, inv_to_1080=M_ref_inv, return_all=True
            )
            if len(ancs_ref) >= 2:
                best_p_sc = -1e9
                sel_ref: List[Dict[str, Any]] = []
                for ai, aj in itertools.combinations(ancs_ref[:6], 2):
                    dy = abs(ai["cy"] - aj["cy"])
                    dx = abs(ai["cx"] - aj["cx"])
                    avg_h = 0.5 * (ai["h"] + aj["h"])
                    if dx > max(180.0, 2.5 * avg_h) and dy < max(120.0, 2.4 * avg_h):
                        psc = ai["score"] + aj["score"] - 0.001 * dy
                        if psc > best_p_sc:
                            best_p_sc = psc
                            sel_ref = sorted([ai, aj], key=lambda item: item["cx"])
                if len(sel_ref) == 2:
                    best_M = M_ref
                    best_canvas_wh = (cw_r, ch_r)
                    best_anchors = sel_ref

    cw, ch = best_canvas_wh
    M_inv = cv2.invertAffineTransform(best_M).astype(np.float32)
    rot_full = cv2.warpAffine(f1080, best_M, (cw, ch), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    traced_orig: List[List[List[int]]] = []
    for anc in best_anchors[:2]:
        box_rot = _trace_ev_boundary_around_text(
            rot_full, anc, 0, 0.0, 1.0, 1.0, cw, ch, return_local_float=True
        )
        if box_rot is None:
            continue
        pts_1080 = _apply_affine_pts(box_rot, M_inv)
        pts_orig = [
            [
                int(max(0, min(w_orig - 1, round(float(pt[0]) * scale_x)))),
                int(max(0, min(h_orig - 1, round(float(pt[1]) * scale_y)))),
            ]
            for pt in pts_1080
        ]
        traced_orig.append(pts_orig)

    if len(traced_orig) >= 2:
        return traced_orig[0], traced_orig[1]
    if len(traced_orig) == 1:
        if best_anchors[0]["cx"] < cw * 0.5:
            return traced_orig[0], None
        return None, traced_orig[0]
    return None, None


EV_EDGE_SNAP_WIN_PX = 50       # cua so tim bien doc (px @1080p) quanh moi canh trai/phai
EV_EDGE_GRAD_THR = 18.0        # nguong |dI/dx| (Sobel 3x3 tren anh xam lam mo 3x3)
EV_EDGE_MIN_HIT = 0.60         # >= 60% so dong doc canh phai co bien -> moi chap nhan (day dien cong/dut doan khong dat)


def snap_ev_quad_vertical_edges(frame: np.ndarray, quad: List[List[int]], win_px: float = EV_EDGE_SNAP_WIN_PX) -> List[List[int]]:
    """22/12/2026: hut canh TRAI/PHAI cua khung tru EV ve duong bien doc LIEN TUC dai nhat (mep khoi that).
    Khung loang tu chu 'EV' bi lech khi anh sang khong deu: mat khoi toi o 1 phia (loang dung som), sang lan voi tuong
    o phia kia (loang tran toi bo day). Mep khoi la duong thang chay suot chieu cao; day dien cong/dut doan."""
    if frame is None or quad is None or len(quad) != 4:
        return quad
    h_img, w_img = frame.shape[:2]
    q = np.array(order_quad_corners(quad), dtype=np.float32)  # TL, BL, BR, TR
    win = int(max(4, round(win_px * w_img / float(STD_WIDTH))))
    old_w = float(np.mean([q[3][0] - q[0][0], q[2][0] - q[1][0]]))
    # Chi tinh Sobel trong vung quanh khung (khong tinh ca khung 1080p) -> giu ngan sach < 15 ms
    rx1 = int(max(0, np.floor(q[:, 0].min()) - win - 6)); rx2 = int(min(w_img, np.ceil(q[:, 0].max()) + win + 7))
    ry1 = int(max(0, np.floor(q[:, 1].min()) - 6)); ry2 = int(min(h_img, np.ceil(q[:, 1].max()) + 7))
    if rx2 - rx1 < 8 or ry2 - ry1 < 8:
        return quad
    roi = frame[ry1:ry2, rx1:rx2]
    gray = cv2.GaussianBlur(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi, (3, 3), 0).astype(np.float32)
    gx_roi = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3))

    gpad = np.pad(gx_roi, ((0, 0), (1, 1)))                                  # de lay dai +-1 cot khong tran
    gband = np.maximum(np.maximum(gpad[:, :-2], gpad[:, 1:-1]), gpad[:, 2:])   # max |gx| trong dai 3 cot
    rh, rw = gx_roi.shape[:2]
    shifts = np.arange(-win, win + 1, dtype=np.int32)

    def best_shift(a: np.ndarray, b: np.ndarray) -> Optional[int]:
        dy = float(b[1] - a[1])
        if abs(dy) < 8.0:
            return None
        ys = np.linspace(a[1] + 0.15 * dy, a[1] + 0.85 * dy, 40)
        xs0 = a[0] + (ys - a[1]) / dy * (b[0] - a[0])
        yi = np.clip(np.round(ys).astype(np.int32) - ry1, 0, rh - 1)                      # (40,)
        xi = np.round(xs0).astype(np.int32)[None, :] + shifts[:, None] - rx1              # (S, 40)
        inside = (xi >= 0) & (xi < rw)
        xc = np.clip(xi, 0, rw - 1)
        band = np.where(inside, gband[yi[None, :], xc], 0.0)
        exact = np.where(inside, gx_roi[yi[None, :], xc], 0.0)
        hit = np.mean(band > EV_EDGE_GRAD_THR, axis=1)
        score = hit + 0.05 * np.minimum(np.mean(exact, axis=1) / (4.0 * EV_EDGE_GRAD_THR), 2.0) - 0.002 * np.abs(shifts)
        i = int(np.argmax(score))
        return int(shifts[i]) if float(hit[i]) >= EV_EDGE_MIN_HIT else None

    dl = best_shift(q[0], q[1])
    dr = best_shift(q[3], q[2])
    if dl:
        q[0][0] += dl; q[1][0] += dl
    if dr:
        q[3][0] += dr; q[2][0] += dr
    new_w = float(np.mean([q[3][0] - q[0][0], q[2][0] - q[1][0]]))
    if new_w < 0.6 * old_w or new_w > 1.6 * old_w:
        return quad
    return [[int(round(min(max(x, 0), w_img - 1))), int(round(min(max(y, 0), h_img - 1)))] for x, y in q.tolist()]


def auto_detect_ev_chargers(
    frame: np.ndarray,
    slots_dict: Optional[Dict[str, List[List[int]]]] = None,
    allow_fallback: bool = True,
) -> Dict[str, List[List[int]]]:
    """Tự động phát hiện 2 trụ sạc EV bất biến MỌI GÓC ĐỘ (0°..360°), mọi màu viền & bóng đổ."""
    if frame is None:
        return {}

    h_orig, w_orig = frame.shape[:2]
    scale_x = w_orig / float(STD_WIDTH)
    scale_y = h_orig / float(STD_HEIGHT)

    if w_orig == STD_WIDTH and h_orig == STD_HEIGHT:
        f1080 = frame
    else:
        f1080 = cv2.resize(frame, (STD_WIDTH, STD_HEIGHT), interpolation=cv2.INTER_LINEAR)

    def _map_strip_quad_to_orig(pts_strip: Optional[List[List[float]]], M_inv: np.ndarray) -> Optional[List[List[int]]]:
        if pts_strip is None or len(pts_strip) != 4:
            return None
        pts_1080 = _apply_affine_pts(pts_strip, M_inv)
        return [
            [
                int(max(0, min(w_orig - 1, round(float(pt[0]) * scale_x)))),
                int(max(0, min(h_orig - 1, round(float(pt[1]) * scale_y)))),
            ]
            for pt in pts_1080
        ]

    b1: Optional[List[List[int]]] = None
    b2: Optional[List[List[int]]] = None

    board = _compute_board_frame_from_slots(slots_dict, scale_x, scale_y) if slots_dict else None
    if board is not None:
        r_vec = board["r_vec"]
        d_vec = board["d_vec"]
        origin = board["origin"]
        proj_r = board["proj_r"]
        proj_d = board["proj_d"]
        avg_slot_h = board["avg_slot_h"]

        strip_info = _warp_canonical_ev_strip(f1080, r_vec, d_vec, origin, proj_r, proj_d, avg_slot_h)
        if strip_info is not None:
            b1_s, b2_s = _detect_ev_pair_in_canonical_strip(
                strip_info["strip"],
                strip_info["valid_mask"],
                strip_info["mid_x"],
                strip_info["x1_range"],
                strip_info["x2_range"],
                strip_info["M_inv"],
                allow_color_fallbacks=True,
            )
            b1 = _map_strip_quad_to_orig(b1_s, strip_info["M_inv"])
            b2 = _map_strip_quad_to_orig(b2_s, strip_info["M_inv"])

        if b1 is None and b2 is None:
            opp_proj_r = [-pr for pr in reversed(proj_r)]
            opp_proj_d = [-pd for pd in reversed(proj_d)]
            opp_info = _warp_canonical_ev_strip(f1080, -r_vec, -d_vec, origin, opp_proj_r, opp_proj_d, avg_slot_h)
            if opp_info is not None:
                o1_s, o2_s = _detect_ev_pair_in_canonical_strip(
                    opp_info["strip"],
                    opp_info["valid_mask"],
                    opp_info["mid_x"],
                    opp_info["x1_range"],
                    opp_info["x2_range"],
                    opp_info["M_inv"],
                    allow_color_fallbacks=False,
                )
                b1 = _map_strip_quad_to_orig(o1_s, opp_info["M_inv"])
                b2 = _map_strip_quad_to_orig(o2_s, opp_info["M_inv"])
    else:
        y0_fast = 540
        strip_fast = f1080[y0_fast:STD_HEIGHT, :]
        M_inv_fast = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, float(y0_fast)]], dtype=np.float32)
        b1_s, b2_s = _detect_ev_pair_in_canonical_strip(
            strip_fast,
            None,
            float(STD_WIDTH) * 0.5,
            (450, 1150),
            (1180, 1780),
            M_inv_fast,
            allow_color_fallbacks=False,
        )
        b1 = _map_strip_quad_to_orig(b1_s, M_inv_fast)
        b2 = _map_strip_quad_to_orig(b2_s, M_inv_fast)

        if b1 is None or b2 is None:
            m1, m2 = _standalone_multiscale_ev_detect(f1080, scale_x, scale_y, w_orig, h_orig)
            found_0 = (1 if b1 is not None else 0) + (1 if b2 is not None else 0)
            found_m = (1 if m1 is not None else 0) + (1 if m2 is not None else 0)
            if found_m > found_0:
                b1, b2 = m1, m2
            else:
                if b1 is None:
                    b1 = m1
                if b2 is None:
                    b2 = m2

        if b1 is None or b2 is None:
            fb1_s, fb2_s = _detect_ev_pair_in_canonical_strip(
                strip_fast,
                None,
                float(STD_WIDTH) * 0.5,
                (450, 1150),
                (1180, 1780),
                M_inv_fast,
                allow_color_fallbacks=True,
            )
            if b1 is None:
                b1 = _map_strip_quad_to_orig(fb1_s, M_inv_fast)
            if b2 is None:
                b2 = _map_strip_quad_to_orig(fb2_s, M_inv_fast)

    # 22/12/2026: hut canh trai/phai ve mep khoi that (anh sang khong deu)
    if b1 is not None:
        b1 = snap_ev_quad_vertical_edges(frame, b1)
    if b2 is not None:
        b2 = snap_ev_quad_vertical_edges(frame, b2)

    if b1 is not None and b2 is not None:
        c_ev1 = np.mean(np.array(b1, dtype=np.float32), axis=0)
        c_ev2 = np.mean(np.array(b2, dtype=np.float32), axis=0)
        if float(np.linalg.norm(c_ev1 - c_ev2)) < 60.0 * min(scale_x, scale_y):
            b2 = None

    res: Dict[str, List[List[int]]] = {}
    if b1 is not None:
        res["Trụ sạc EV 1"] = b1
    elif allow_fallback and "Trụ sạc EV 1" in CALIBRATED_1080P_EV_CHARGERS:
        res["Trụ sạc EV 1"] = [
            [int(round(p[0] * scale_x)), int(round(p[1] * scale_y))]
            for p in CALIBRATED_1080P_EV_CHARGERS["Trụ sạc EV 1"]
        ]

    if b2 is not None:
        res["Trụ sạc EV 2"] = b2
    elif allow_fallback and "Trụ sạc EV 2" in CALIBRATED_1080P_EV_CHARGERS:
        res["Trụ sạc EV 2"] = [
            [int(round(p[0] * scale_x)), int(round(p[1] * scale_y))]
            for p in CALIBRATED_1080P_EV_CHARGERS["Trụ sạc EV 2"]
        ]

    return res


def check_parking_scene_visible(
    frame: Optional[np.ndarray],
    slot_pts_dict: Optional[Dict[str, List[List[int]]]] = None,
) -> Tuple[bool, str]:
    """Kiểm tra nhanh (< 2ms) xem camera có đang nhìn thấy sa bàn bãi đỗ xe hay không."""
    if frame is None or frame.size == 0:
        return False, "empty_frame"

    small = cv2.resize(frame, (480, 270), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    edges = cv2.Canny(gray, 35, 100)

    clean_mask = np.ones((270, 480), dtype=bool)
    clean_mask[230:, :200] = False
    clean_edge = float(np.mean(edges[clean_mask] > 0))
    clean_std = float(np.std(gray[clean_mask]))

    if clean_edge < 0.008 or clean_std < 9.0:
        return False, f"blank_frame(edge={clean_edge:.4f},std={clean_std:.1f})"

    if slot_pts_dict:
        roi_mask = np.zeros((270, 480), dtype=np.uint8)
        border_mask = np.zeros((270, 480), dtype=np.uint8)
        h_f, w_f = frame.shape[:2]
        all_pts = [p for pts in slot_pts_dict.values() if pts is not None and len(pts) >= 4 for p in pts]
        max_px = max((float(p[0]) for p in all_pts), default=0.0)
        max_py = max((float(p[1]) for p in all_pts), default=0.0)
        use_frame_dims = (w_f > 0 and h_f > 0 and max_px <= float(w_f) + 2.0 and max_py <= float(h_f) + 2.0)
        src_w = float(w_f) if use_frame_dims else float(STD_WIDTH)
        src_h = float(h_f) if use_frame_dims else float(STD_HEIGHT)
        sx = 480.0 / max(1.0, src_w)
        sy = 270.0 / max(1.0, src_h)
        for pts in slot_pts_dict.values():
            if pts is not None and len(pts) >= 4:
                spts = np.array(
                    [[int(round(p[0] * sx)), int(round(p[1] * sy))] for p in pts],
                    dtype=np.int32,
                )
                cv2.fillPoly(roi_mask, [spts], 255)
                cv2.polylines(border_mask, [spts], True, 255, 5)

        if np.any(roi_mask > 0) and np.any(border_mask > 0):
            gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            gmag = cv2.magnitude(gx, gy)

            roi_std = float(np.std(gray[roi_mask > 0]))
            roi_edge = float(np.mean(edges[roi_mask > 0] > 0))
            b_edge = float(np.mean(edges[border_mask > 0] > 0))
            b_grad = float(np.mean(gmag[border_mask > 0]))
            paper_roi = float(
                np.mean(((hsv[:, :, 1] < 105) & (hsv[:, :, 2] > 50))[roi_mask > 0])
            )

            if roi_std < 8.5 or (roi_edge < 0.010 and b_edge < 0.012) or b_grad < 10.0:
                return False, f"no_structure(r_std={roi_std:.1f},b_edge={b_edge:.4f},b_grad={b_grad:.1f})"
            if paper_roi < 0.12:
                return False, f"no_parking_surface(paper={paper_roi:.3f})"

    return True, "ok"

if __name__ == "__main__":
    import time
    for img_name in ["live_raw_now.jpg", "camera_current_fresh_now.jpg", "live_clean_frame.jpg"]:
        test_img = cv2.imread(f"snapshots/{img_name}")
        if test_img is not None:
            t0 = time.perf_counter()
            res = auto_detect_parking_slots(test_img)
            t1 = time.perf_counter()
            ev = auto_detect_ev_chargers(test_img, res if len(res) == 4 else None)
            t2 = time.perf_counter()
            print(f"{img_name}: slots={(t1-t0)*1000:.1f}ms ({len(res)}), ev={(t2-t1)*1000:.1f}ms")
            for k, v in res.items():
                print(f"  {k}: {v}")
            for k, v in ev.items():
                print(f"  {k}: {v}")
