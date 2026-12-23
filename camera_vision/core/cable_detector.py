"""Module nhận diện dây sạc màu xanh (1 đường tâm đơn mượt) & kiểm tra trạng thái kết nối cắm sạc thực sự."""

import os
import site
import threading
from collections import deque
import cv2
import numpy as np
from typing import Dict, List, Optional, Tuple, Any

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CABLE_MODEL_PATH = os.path.join(_BASE_DIR, "models", "ev_cable_classifier.onnx")
PORT_MODEL_PATH = os.path.join(_BASE_DIR, "models", "ev_port_detector.onnx")

_PORT_ONNX_SESSION = None
_PORT_ONNX_INPUT_NAME = None
_PORT_ONNX_CHECKED = False
_PORT_ONNX_LOCK = threading.Lock()


def _get_port_onnx_session():
    """Tải lười (lazy singleton) mô hình AI ONNX nhận diện cổng sạc EVPortNet (ev_port_detector.onnx)."""
    global _PORT_ONNX_SESSION, _PORT_ONNX_INPUT_NAME, _PORT_ONNX_CHECKED
    if _PORT_ONNX_CHECKED:
        return _PORT_ONNX_SESSION, _PORT_ONNX_INPUT_NAME
    with _PORT_ONNX_LOCK:
        if _PORT_ONNX_CHECKED:
            return _PORT_ONNX_SESSION, _PORT_ONNX_INPUT_NAME
        if not os.path.exists(PORT_MODEL_PATH):
            _PORT_ONNX_CHECKED = True
            return None, None
        try:
            import onnxruntime as ort
            sess = ort.InferenceSession(PORT_MODEL_PATH, providers=["CPUExecutionProvider"])
            inps = sess.get_inputs()
            if inps:
                _PORT_ONNX_SESSION = sess
                _PORT_ONNX_INPUT_NAME = inps[0].name
        except Exception:
            _PORT_ONNX_SESSION = None
            _PORT_ONNX_INPUT_NAME = None
        _PORT_ONNX_CHECKED = True
        return _PORT_ONNX_SESSION, _PORT_ONNX_INPUT_NAME


def _smooth_chaikin_curve(pts: np.ndarray) -> np.ndarray:
    """Làm mượt đường cong bằng 2 lượt Gaussian 7 điểm + 1 lượt chia mịn Chaikin (cố định 2 đầu mút)."""
    n = len(pts)
    if n < 3:
        return pts

    cur = pts.astype(np.float32, copy=True)
    if n >= 5:
        g_kernel = np.array([0.06, 0.12, 0.19, 0.26, 0.19, 0.12, 0.06], dtype=np.float32)
        for _ in range(2):
            p0, p_end = cur[0].copy(), cur[-1].copy()
            pad = np.pad(cur, ((3, 3), (0, 0)), mode="edge")
            out = (
                g_kernel[0] * pad[0:n] +
                g_kernel[1] * pad[1:n + 1] +
                g_kernel[2] * pad[2:n + 2] +
                g_kernel[3] * pad[3:n + 3] +
                g_kernel[4] * pad[4:n + 4] +
                g_kernel[5] * pad[5:n + 5] +
                g_kernel[6] * pad[6:n + 6]
            )
            out[0] = p0
            out[-1] = p_end
            cur = out

    if len(cur) >= 3:
        q = 0.75 * cur[:-1] + 0.25 * cur[1:]
        r = 0.25 * cur[:-1] + 0.75 * cur[1:]
        sub = np.empty((2 * len(cur) - 2, 2), dtype=np.float32)
        sub[0::2] = q
        sub[1::2] = r
        cur = np.vstack([cur[0:1], sub, cur[-1:]])
    return cur


def _extract_single_line_polylines(
    comp_u8: np.ndarray,
    inv_sx: float,
    inv_sy: float,
    min_pts: int = 16
) -> List[np.ndarray]:
    """Trích xuất ĐÚNG 1 ĐƯỜNG TÂM ĐƠN siêu mượt đi dọc chính giữa dây sạc (KHÔNG bao quanh 2 mép dây)."""
    bx, by, bw, bh = cv2.boundingRect(comp_u8)
    if bw <= 0 or bh <= 0:
        return []

    sw, sh = bw, bh
    work = comp_u8[by:by + bh, bx:bx + bw].copy()
    polylines: List[np.ndarray] = []
    pw = sw + 2
    offsets = (-1, 1, -pw, pw, -pw - 1, -pw + 1, pw - 1, pw + 1)

    for branch_idx in range(2):
        n_sub, lbl_sub, st_sub, _ = cv2.connectedComponentsWithStats(work)
        if n_sub <= 1:
            break
        best_i = 1 + int(np.argmax(st_sub[1:, cv2.CC_STAT_AREA]))
        min_branch_area = min_pts if branch_idx == 0 else max(28, min_pts * 2)
        if int(st_sub[best_i, cv2.CC_STAT_AREA]) < min_branch_area:
            break

        sub_mask = (lbl_sub == best_i)
        ys, xs = np.where(sub_mask)
        n_pts = int(xs.size)
        if n_pts < min_branch_area:
            break

        idx_pad = np.full((sh + 2, pw), -1, dtype=np.int32)
        idx_pad[ys + 1, xs + 1] = np.arange(n_pts, dtype=np.int32)
        flat_idx = idx_pad.ravel().tolist()
        node_pos = ((ys + 1) * pw + (xs + 1)).tolist()

        def _bfs_furthest(start_idx: int, record_parent: bool = False):
            visited = bytearray(n_pts)
            parent = [-1] * n_pts if record_parent else None
            q = deque([start_idx])
            visited[start_idx] = 1
            last = start_idx
            while q:
                u = q.popleft()
                last = u
                up = node_pos[u]
                for off in offsets:
                    v = flat_idx[up + off]
                    if v >= 0 and not visited[v]:
                        visited[v] = 1
                        if record_parent:
                            parent[v] = u
                        q.append(v)
            return last, parent

        end_a, _ = _bfs_furthest(0, record_parent=False)
        end_b, parent = _bfs_furthest(end_a, record_parent=True)

        xs_l = xs.tolist()
        ys_l = ys.tolist()
        chain = []
        curr = end_b
        while curr != -1:
            chain.append((xs_l[curr], ys_l[curr]))
            curr = parent[curr]

        min_chain = min_pts if branch_idx == 0 else max(24, int(min_pts * 1.6))
        if len(chain) >= min_chain:
            step = 4 if len(chain) >= 32 else (2 if len(chain) >= 16 else 1)
            sampled_chain = chain[::step]
            if sampled_chain[-1] != chain[-1]:
                sampled_chain.append(chain[-1])
            pts_f = np.array(sampled_chain, dtype=np.float32)

            sub_u8 = sub_mask.astype(np.uint8) * 255
            dist_map = cv2.distanceTransform(sub_u8, cv2.DIST_L2, 3)

            centered = np.empty_like(pts_f)
            for k in range(len(pts_f)):
                px, py = int(pts_f[k, 0]), int(pts_f[k, 1])
                x1, x2 = max(0, px - 3), min(sw, px + 4)
                y1, y2 = max(0, py - 3), min(sh, py + 4)
                w_patch = dist_map[y1:y2, x1:x2]
                w_sum = float(np.sum(w_patch))
                if w_sum > 1e-4:
                    ry, rx = np.nonzero(w_patch > 0)
                    wts = w_patch[ry, rx]
                    centered[k, 0] = x1 + float(np.sum(rx * wts) / w_sum)
                    centered[k, 1] = y1 + float(np.sum(ry * wts) / w_sum)
                else:
                    centered[k] = pts_f[k]

            smoothed = _smooth_chaikin_curve(centered)
            glob_pts = np.column_stack([
                (smoothed[:, 0] + bx) * inv_sx,
                (smoothed[:, 1] + by) * inv_sy,
            ]).astype(np.float32)
            approx = cv2.approxPolyDP(glob_pts.reshape(-1, 1, 2), epsilon=0.55, closed=False)
            if len(approx) >= 2 and cv2.arcLength(approx, False) >= 48.0:
                polylines.append(np.round(approx).astype(np.int32))

        if len(chain) >= 2:
            cv2.polylines(work, [np.array(chain, dtype=np.int32).reshape(-1, 1, 2)], False, 0, thickness=13)
        else:
            work[sub_mask] = 0

    return polylines


def _find_wire_endpoints_and_tangents(
    comp_grouped_u8: np.ndarray,
    comp_wire_u8: np.ndarray,
    ev_seed_mask: Optional[np.ndarray] = None
) -> Optional[Tuple[Tuple[float, float], np.ndarray, Tuple[float, float], np.ndarray]]:
    """Tìm chính xác đầu mút tự do của sợi dây xanh & vector tiếp tuyến đi vào đầu giắc đen."""
    bx, by, bw, bh = cv2.boundingRect(comp_grouped_u8)
    if bw <= 0 or bh <= 0:
        return None

    roi = comp_grouped_u8[by:by + bh, bx:bx + bw]
    ys, xs = np.where(roi == 255)
    n_pts = int(xs.size)
    if n_pts < 8:
        return None

    pw = bw + 2
    offsets = (-1, 1, -pw, pw, -pw - 1, -pw + 1, pw - 1, pw + 1)
    idx_pad = np.full((bh + 2, pw), -1, dtype=np.int32)
    idx_pad[ys + 1, xs + 1] = np.arange(n_pts, dtype=np.int32)
    flat_idx = idx_pad.ravel().tolist()
    node_pos = ((ys + 1) * pw + (xs + 1)).tolist()

    def _bfs(start_indices: List[int], record_parent: bool = False):
        visited = bytearray(n_pts)
        parent = [-1] * n_pts if record_parent else None
        q = deque(start_indices)
        for s_i in start_indices:
            visited[s_i] = 1
        last = start_indices[0]
        while q:
            u = q.popleft()
            last = u
            up = node_pos[u]
            for off in offsets:
                v = flat_idx[up + off]
                if v >= 0 and not visited[v]:
                    visited[v] = 1
                    if record_parent:
                        parent[v] = u
                    q.append(v)
        return last, parent

    ev_starts: List[int] = []
    if ev_seed_mask is not None:
        seed_roi = ev_seed_mask[by:by + bh, bx:bx + bw]
        sy_s, sx_s = np.where((roi == 255) & (seed_roi == 255))
        if sx_s.size > 0:
            ev_starts = idx_pad[sy_s + 1, sx_s + 1].tolist()

    if ev_starts:
        idx_b, parent = _bfs(ev_starts, record_parent=True)
    else:
        idx_a, _ = _bfs([0], record_parent=False)
        idx_b, parent = _bfs([idx_a], record_parent=True)

    xs_l = xs.tolist()
    ys_l = ys.tolist()
    chain = []
    curr = idx_b
    while curr != -1:
        chain.append((xs_l[curr] + bx, ys_l[curr] + by))
        curr = parent[curr]
    if len(chain) < 4:
        return None

    wire_chain = [pt for pt in chain if comp_wire_u8[pt[1], pt[0]] == 255]
    pts_use = wire_chain if len(wire_chain) >= 6 else chain

    end_b = (float(pts_use[0][0]), float(pts_use[0][1]))
    end_a = (float(pts_use[-1][0]), float(pts_use[-1][1]))

    step_k = min(6, len(pts_use) - 1)
    vb = np.array([pts_use[0][0] - pts_use[step_k][0], pts_use[0][1] - pts_use[step_k][1]], dtype=np.float32)
    nb = float(np.linalg.norm(vb))
    dir_b = (vb / nb) if nb > 1e-4 else np.array([1.0, 0.0], dtype=np.float32)

    va = np.array([pts_use[-1][0] - pts_use[-1 - step_k][0], pts_use[-1][1] - pts_use[-1 - step_k][1]], dtype=np.float32)
    na = float(np.linalg.norm(va))
    dir_a = (va / na) if na > 1e-4 else np.array([-1.0, 0.0], dtype=np.float32)

    return end_a, dir_a, end_b, dir_b


def _find_ev_branch_tips(
    comp_grouped_u8: np.ndarray,
    comp_wire_u8: np.ndarray,
    ev_seed_mask: np.ndarray,
    max_tips: int = 4,
    min_sep_px: float = 14.0,
) -> List[Tuple[Tuple[float, float], np.ndarray, int, Tuple[float, float], np.ndarray]]:
    """Tìm tối đa `max_tips` đầu mút nhánh xa nhất dọc theo dây xuất phát từ Trụ EV."""
    bx, by, bw, bh = cv2.boundingRect(comp_grouped_u8)
    if bw <= 0 or bh <= 0:
        return []

    roi = comp_grouped_u8[by:by + bh, bx:bx + bw]
    ys, xs = np.where(roi == 255)
    n_pts = int(xs.size)
    if n_pts < 8:
        return []

    pw = bw + 2
    offsets = (-1, 1, -pw, pw, -pw - 1, -pw + 1, pw - 1, pw + 1)
    idx_pad = np.full((bh + 2, pw), -1, dtype=np.int32)
    idx_pad[ys + 1, xs + 1] = np.arange(n_pts, dtype=np.int32)
    flat_idx = idx_pad.ravel().tolist()
    node_pos = ((ys + 1) * pw + (xs + 1)).tolist()

    seed_roi = ev_seed_mask[by:by + bh, bx:bx + bw]
    sy_s, sx_s = np.where((roi == 255) & (seed_roi == 255))
    if sx_s.size == 0:
        return []
    ev_starts = idx_pad[sy_s + 1, sx_s + 1].tolist()

    dist = [-1] * n_pts
    parent = [-1] * n_pts
    q = deque(ev_starts)
    for s_i in ev_starts:
        dist[s_i] = 0
    while q:
        u = q.popleft()
        du = dist[u] + 1
        up = node_pos[u]
        for off in offsets:
            v = flat_idx[up + off]
            if v >= 0 and dist[v] < 0:
                dist[v] = du
                parent[v] = u
                q.append(v)

    xs_l = xs.tolist()
    ys_l = ys.tolist()
    wire_nodes = [
        idx for idx in range(n_pts)
        if dist[idx] > 0 and comp_wire_u8[ys_l[idx] + by, xs_l[idx] + bx] == 255
    ]
    if not wire_nodes:
        wire_nodes = [idx for idx in range(n_pts) if dist[idx] > 0]
    if not wire_nodes:
        return []

    wire_nodes.sort(key=lambda idx: dist[idx], reverse=True)
    max_d = dist[wire_nodes[0]]
    min_d = max(8, int(round(0.58 * max_d)))

    results: List[Tuple[Tuple[float, float], np.ndarray, int, Tuple[float, float], np.ndarray]] = []
    chosen_xy: List[Tuple[float, float]] = []
    trunk_mask = np.zeros((bh, bw), dtype=np.uint8)

    for idx in wire_nodes:
        if dist[idx] < min_d:
            break
        lx = xs_l[idx]
        ly = ys_l[idx]
        if trunk_mask[ly, lx] != 0:
            continue
        gx = float(lx + bx)
        gy = float(ly + by)
        if any(np.hypot(gx - cx, gy - cy) < min_sep_px for cx, cy in chosen_xy):
            continue

        chain = []
        curr = idx
        while curr != -1:
            chain.append((xs_l[curr] + bx, ys_l[curr] + by))
            curr = parent[curr]
        if len(chain) < 4:
            continue

        chain_local = np.array([[p[0] - bx, p[1] - by] for p in chain], dtype=np.int32).reshape(-1, 1, 2)
        cv2.polylines(trunk_mask, [chain_local], False, 255, thickness=15)

        wire_chain = [pt for pt in chain if comp_wire_u8[pt[1], pt[0]] == 255]
        pts_use = wire_chain if len(wire_chain) >= 6 else chain
        end_b = (float(pts_use[0][0]), float(pts_use[0][1]))
        end_a = (float(pts_use[-1][0]), float(pts_use[-1][1]))
        step_k = min(6, len(pts_use) - 1)
        vb = np.array([pts_use[0][0] - pts_use[step_k][0], pts_use[0][1] - pts_use[step_k][1]], dtype=np.float32)
        nb = float(np.linalg.norm(vb))
        dir_b = (vb / nb) if nb > 1e-4 else np.array([1.0, 0.0], dtype=np.float32)

        va = np.array([pts_use[-1][0] - pts_use[-1 - step_k][0], pts_use[-1][1] - pts_use[-1 - step_k][1]], dtype=np.float32)
        na = float(np.linalg.norm(va))
        dir_a = (va / na) if na > 1e-4 else np.array([-1.0, 0.0], dtype=np.float32)

        chosen_xy.append(end_b)
        results.append((end_b, dir_b, int(dist[idx]), end_a, dir_a))
        if len(results) >= max_tips:
            break

    return results


def _extract_black_plug_at_tip(
    tip_xy: Tuple[float, float],
    dir_vec: np.ndarray,
    gray_h: np.ndarray,
    sat_h: np.ndarray,
    k_plug_thin: np.ndarray,
    k_plug_dil: np.ndarray
) -> Dict[str, Any]:
    """Định vị chính xác ĐẦU GIẮC ĐEN (DuPont) gắn ngay tại đầu mút tự do của sợi dây xanh."""
    work_h, work_w = gray_h.shape[:2]
    tx, ty = float(tip_xy[0]), float(tip_xy[1])
    dx, dy = float(dir_vec[0]), float(dir_vec[1])

    scx = int(round(tx + 10.0 * dx))
    scy = int(round(ty + 10.0 * dy))
    rad = 24
    px1 = max(0, scx - rad)
    px2 = min(work_w, scx + rad + 1)
    py1 = max(0, scy - rad)
    py2 = min(work_h, scy + rad + 1)

    plug_mask_h = np.zeros((work_h, work_w), dtype=np.uint8)
    dark_gun_mask = np.zeros((work_h, work_w), dtype=np.uint8)
    itx = max(0, min(work_w - 1, int(round(tx))))
    ity = max(0, min(work_h - 1, int(round(ty))))
    cv2.circle(plug_mask_h, (itx, ity), 4, 255, -1)

    dark_px = 0
    gun_contrast = 0.0
    if px2 > px1 + 6 and py2 > py1 + 6:
        g_patch = gray_h[py1:py2, px1:px2]
        s_patch = sat_h[py1:py2, px1:px2]
        ph, pw_p = g_patch.shape[:2]
        bg_p = float(np.percentile(g_patch, 82))

        k_bh = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
        bh_p = cv2.morphologyEx(g_patch, cv2.MORPH_BLACKHAT, k_bh)
        bh_gun = (
            (bh_p >= 38) &
            (g_patch < min(108.0, max(68.0, bg_p - 38.0))) &
            (s_patch < 115)
        ).astype(np.uint8) * 255

        strict_thresh = min(102.0, max(68.0, bg_p - 44.0))
        dark_strict = ((g_patch < strict_thresh) & (s_patch < 115)).astype(np.uint8) * 255
        thick_dark = cv2.morphologyEx(dark_strict, cv2.MORPH_OPEN, k_plug_thin)
        thin_plug = cv2.subtract(dark_strict, cv2.dilate(thick_dark, k_plug_dil))

        cand_plug = cv2.bitwise_or(thin_plug, bh_gun)

        ltx = max(0, min(pw_p - 1, itx - px1))
        lty = max(0, min(ph - 1, ity - py1))
        yy, xx = np.mgrid[0:ph, 0:pw_p].astype(np.float32)
        rx = xx - float(ltx)
        ry = yy - float(lty)
        dist_tip = np.hypot(rx, ry)
        proj_fwd = rx * dx + ry * dy
        fwd_mask = ((dist_tip <= 24.0) & (proj_fwd >= -5.0)).astype(np.uint8) * 255
        near_all_mask = (dist_tip <= 15.0).astype(np.uint8) * 255

        seed_local = np.zeros((ph, pw_p), dtype=np.uint8)
        cv2.circle(seed_local, (ltx, lty), 7, 255, -1)

        def _collect_plug(zone_mask: np.ndarray) -> Tuple[np.ndarray, int, float]:
            sub_cand = cv2.bitwise_and(cand_plug, zone_mask)
            n_p, lbl_p, st_p, _ = cv2.connectedComponentsWithStats(sub_cand)
            out_m = np.zeros((ph, pw_p), dtype=np.uint8)
            d_cnt = 0
            c_val = 0.0
            for pi in range(1, n_p):
                p_comp = (lbl_p == pi)
                area_p = int(st_p[pi, cv2.CC_STAT_AREA])
                if area_p >= 4 and int(np.sum(p_comp & (seed_local == 255))) > 0:
                    out_m[p_comp] = 255
                    d_cnt += area_p
                    c_val = max(c_val, float(np.mean(bh_p[p_comp])))
            return out_m, d_cnt, c_val

        gun_local, dark_px, gun_contrast = _collect_plug(fwd_mask)
        if dark_px < 5:
            gun_local, dark_px, gun_contrast = _collect_plug(near_all_mask)

        if dark_px > 0:
            if dark_px > 95:
                near_gun = (gun_local == 255) & (dist_tip <= 13.0) & (g_patch < min(96.0, bg_p - 44.0))
                if int(np.sum(near_gun)) >= 6:
                    gun_local = near_gun.astype(np.uint8) * 255
                    dark_px = int(np.sum(near_gun))
                    gun_contrast = float(np.mean(bh_p[near_gun]))
                elif dark_px > 140:
                    core_bh = (gun_local == 255) & (bh_p >= 45) & (g_patch < min(92.0, bg_p - 48.0))
                    if int(np.sum(core_bh)) >= 8:
                        gun_local = core_bh.astype(np.uint8) * 255
                        dark_px = int(np.sum(core_bh))
                        gun_contrast = float(np.mean(bh_p[core_bh]))
            plug_mask_h[py1:py2, px1:px2][gun_local == 255] = 255
            dark_gun_mask[py1:py2, px1:px2][gun_local == 255] = 255

    has_black_gun = bool(dark_px >= 5)
    ys_d, xs_d = np.where(dark_gun_mask == 255)
    if has_black_gun and xs_d.size > 0:
        plug_cx = float(np.mean(xs_d))
        plug_cy = float(np.mean(ys_d))
        bx1, by1 = int(xs_d.min()), int(ys_d.min())
        bx2, by2 = int(xs_d.max()), int(ys_d.max())
    else:
        plug_cx = max(0.0, min(work_w - 1.0, tx + 6.0 * dx))
        plug_cy = max(0.0, min(work_h - 1.0, ty + 6.0 * dy))
        bx1 = max(0, int(round(plug_cx)) - 6)
        by1 = max(0, int(round(plug_cy)) - 6)
        bx2 = min(work_w - 1, int(round(plug_cx)) + 6)
        by2 = min(work_h - 1, int(round(plug_cy)) + 6)

    return {
        "plug_mask_h": plug_mask_h,
        "plug_center_h": (plug_cx, plug_cy),
        "plug_bbox_h": (bx1, by1, bx2, by2),
        "dark_px": dark_px,
        "gun_contrast": gun_contrast,
        "has_black_gun": has_black_gun,
        "wire_tip_h": (tx, ty),
    }


def _detect_car_charging_port(
    frame: np.ndarray,
    car_contour: np.ndarray,
    work_w: int,
    work_h: int,
    hint_plug_pt: Optional[List[int]] = None,
    slot_pts: Optional[List[List[int]]] = None,
) -> Optional[Dict[str, Any]]:
    """Nhận diện chính xác CỔNG SẠC (thanh DuPont đen + MŨI KIM kim loại thò ra cạnh đuôi xe)."""
    h_orig, w_orig = frame.shape[:2]
    bx, by, bw, bh = cv2.boundingRect(car_contour)
    if bw < 20 or bh < 24:
        return None

    rect = cv2.minAreaRect(car_contour)
    (cx_c, cy_c), _, _ = rect
    box = cv2.boxPoints(rect)
    d01 = float(np.linalg.norm(box[1] - box[0]))
    d12 = float(np.linalg.norm(box[2] - box[1]))
    if d01 >= d12:
        u_long = (box[1] - box[0]) / (d01 + 1e-6)
        L_car, W_car = d01, max(12.0, d12)
    else:
        u_long = (box[2] - box[1]) / (d12 + 1e-6)
        L_car, W_car = d12, max(12.0, d01)
    if u_long[1] < 0 or (abs(u_long[1]) < 1e-4 and u_long[0] < 0):
        u_long = -u_long

    u_lat = np.array([-u_long[1], u_long[0]], dtype=np.float32)
    if u_lat[0] < 0 or (abs(u_lat[0]) < 1e-4 and u_lat[1] < 0):
        u_lat = -u_lat
    if slot_pts is not None and len(slot_pts) == 4:
        bot_two = sorted([list(p) for p in slot_pts], key=lambda p: p[1])[-2:]
        bot_two = sorted(bot_two, key=lambda p: p[0])
        v_bot = np.array([bot_two[1][0] - bot_two[0][0], bot_two[1][1] - bot_two[0][1]], dtype=np.float32)
        v_bot_n = float(np.linalg.norm(v_bot))
        if v_bot_n > 10.0:
            u_bot = v_bot / v_bot_n
            det_check = abs(float(u_long[0] * u_bot[1] - u_long[1] * u_bot[0]))
            if det_check >= 0.45:
                u_lat = u_bot

    cnt_pts_f = car_contour.reshape(-1, 2).astype(np.float32)
    c_init = np.mean(cnt_pts_f, axis=0)
    B_mat = np.column_stack([u_long, u_lat]).astype(np.float32)
    det_b = float(np.linalg.det(B_mat))
    if abs(det_b) > 0.25:
        ab_coords = (cnt_pts_f - c_init) @ np.linalg.inv(B_mat).T
        a_min, a_max = float(np.min(ab_coords[:, 0])), float(np.max(ab_coords[:, 0]))
        b_min, b_max = float(np.min(ab_coords[:, 1])), float(np.max(ab_coords[:, 1]))
        L_car = max(20.0, a_max - a_min)
        W_car = max(14.0, b_max - b_min)
        c_pt = c_init + 0.5 * (a_min + a_max) * u_long + 0.5 * (b_min + b_max) * u_lat
    else:
        c_pt = np.array([cx_c, cy_c], dtype=np.float32)

    W_CAR_CAN, H_CAN, PAD_X = 120, 240, 48
    W_TOT = W_CAR_CAN + 2 * PAD_X
    src_pts = np.array([
        c_pt - 0.5 * L_car * u_long - 0.5 * W_car * u_lat,
        c_pt - 0.5 * L_car * u_long + 0.5 * W_car * u_lat,
        c_pt + 0.5 * L_car * u_long - 0.5 * W_car * u_lat,
    ], dtype=np.float32)
    dst_pts = np.array([
        [float(PAD_X), 0.0],
        [float(PAD_X + W_CAR_CAN - 1), 0.0],
        [float(PAD_X), float(H_CAN - 1)],
    ], dtype=np.float32)
    M_fwd = cv2.getAffineTransform(src_pts, dst_pts)
    M_inv = cv2.getAffineTransform(dst_pts, src_pts)
    warped = cv2.warpAffine(frame, M_fwd, (W_TOT, H_CAN), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    cnt_pts = car_contour.reshape(-1, 2).astype(np.float32)
    cnt_w = np.round(cnt_pts @ M_fwd[:, :2].T + M_fwd[:, 2]).astype(np.int32).reshape(-1, 1, 2)
    car_mask = np.zeros((H_CAN, W_TOT), dtype=np.uint8)
    cv2.drawContours(car_mask, [cnt_w], -1, 255, -1)
    car_hull = np.zeros((H_CAN, W_TOT), dtype=np.uint8)
    cv2.drawContours(car_hull, [cv2.convexHull(cnt_w)], -1, 255, -1)
    k_er = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    car_inner = cv2.erode(car_mask, k_er)
    car_body = (car_inner == 255) if np.any(car_inner) else (car_mask == 255)

    slot_border_mask = np.zeros((H_CAN, W_TOT), dtype=np.uint8)
    slot_area_mask = np.full((H_CAN, W_TOT), 255, dtype=np.uint8)
    if slot_pts is not None and len(slot_pts) == 4:
        s_w = np.round(np.asarray(slot_pts, dtype=np.float32) @ M_fwd[:, :2].T + M_fwd[:, 2]).astype(np.int32)
        cv2.polylines(slot_border_mask, [s_w.reshape(-1, 1, 2)], True, 255, 36)
        slot_area_mask[:] = 0
        cv2.fillConvexPoly(slot_area_mask, s_w, 255)
        slot_area_mask = cv2.dilate(slot_area_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (17, 17)))

    gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)
    car_body_p75_init = float(np.percentile(gray[car_body], 75)) if np.any(car_body) else 140.0
    natural_dx = float(np.mean(np.abs(np.diff(gray.astype(np.int16), axis=1)) > 0))
    is_real_cam = (natural_dx > 0.45)
    slot_poly_check = (
        np.asarray(slot_pts, dtype=np.float32).reshape(-1, 2)
        if (slot_pts is not None and len(slot_pts) == 4) else None
    )

    hsv = cv2.cvtColor(warped, cv2.COLOR_BGR2HSV)
    b_ch = warped[:, :, 0].astype(np.int16)
    g_ch = warped[:, :, 1].astype(np.int16)
    r_ch = warped[:, :, 2].astype(np.int16)
    not_bright_blue = (~((b_ch > 150) & ((b_ch - r_ch) > 95) & ((b_ch - g_ch) > 40))).astype(np.float32)

    # NHẬN DIỆN MŨI KIM & VÒNG DÂY CỔNG SẠC TRƯỚC KHI CHẤM ĐIỂM AI
    pin_bh = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 9)))
    vert_bh = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (11, 1)))
    pin_horiz = np.clip(pin_bh.astype(np.int16) - (vert_bh.astype(np.int16) * 0.55), 0, 255).astype(np.uint8)

    hull_near = cv2.dilate(car_hull, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1)))
    hull_far = cv2.dilate(car_hull, cv2.getStructuringElement(cv2.MORPH_RECT, (76, 5)))
    side_zone = (hull_far == 255) & (hull_near == 0) & (slot_border_mask == 0)
    is_pin_px = (pin_horiz >= 10) & side_zone & (hsv[:, :, 1] < 95) & (gray < 180)
    pin_mask = cv2.morphologyEx(is_pin_px.astype(np.uint8) * 255, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 5)))
    pin_cnts, _ = cv2.findContours(pin_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    detected_pins = []
    for pc in pin_cnts:
        px, py, pw, ph = cv2.boundingRect(pc)
        if px <= 4 or (px + pw) >= (W_TOT - 4) or py < 10:
            continue
        p_rect = cv2.minAreaRect(pc)
        p_w_rot, p_h_rot = float(p_rect[1][0]), float(p_rect[1][1])
        pin_len = max(p_w_rot, p_h_rot, float(pw))
        pin_thk = min(p_w_rot, p_h_rot) if min(p_w_rot, p_h_rot) > 0.5 else float(ph)
        if not (7.0 <= pin_len <= 28.0 and pin_thk <= 7.0 and (pin_len / max(1.0, pin_thk)) >= 1.6 and pw >= ph):
            continue
        y_mid = py + ph // 2
        row_hull = np.where(car_hull[max(0, y_mid - 5):min(H_CAN, y_mid + 6), :] > 0)[1]
        if row_hull.size == 0:
            continue
        hull_xl, hull_xr = int(np.min(row_hull)), int(np.max(row_hull))
        above_g = float(np.median(gray[max(0, py - 7):max(1, py - 1), px:px + pw]))
        below_g = float(np.median(gray[min(H_CAN - 1, py + ph + 1):min(H_CAN, py + ph + 7), px:px + pw]))
        pin_g = float(np.percentile(gray[py:py + ph, px:px + pw], 25))
        if min(above_g, below_g) - pin_g < 10.0:
            continue
        strength = float(np.mean(pin_horiz[py:py + ph, px:px + pw]))
        if strength < 11.0:
            continue
        if px + pw >= hull_xl - 9 and px < hull_xl:
            detected_pins.append(("LEFT", px, y_mid, pin_len, strength))
        elif px <= hull_xr + 9 and px + pw > hull_xr:
            detected_pins.append(("RIGHT", px + pw, y_mid, pin_len, strength))

    bg_paper_zone = (hull_far == 0) & (slot_border_mask == 0)
    bg_paper_g = float(np.percentile(gray[bg_paper_zone], 75)) if int(np.sum(bg_paper_zone)) >= 40 else 185.0
    bg_paper_s = float(np.median(hsv[:, :, 1][bg_paper_zone])) if int(np.sum(bg_paper_zone)) >= 40 else 55.0
    hull_wire = cv2.dilate(car_hull, cv2.getStructuringElement(cv2.MORPH_RECT, (68, 5)))
    side_zone_color = (hull_wire == 255) & (hull_near == 0) & (slot_area_mask == 255) & (slot_border_mask == 0)
    wire_hue_ok = ((hsv[:, :, 0] > 52) | (hsv[:, :, 0] < 19)) if bg_paper_s >= 40.0 else True
    is_colored_wire_px = (
        side_zone_color
        & (hsv[:, :, 1] > max(68.0, bg_paper_s + 42.0))
        & (hsv[:, :, 2] > 45)
        & wire_hue_ok
    )
    is_dark_wire_px = side_zone & (gray < min(105.0, max(75.0, bg_paper_g - 70.0)))
    sw_blobs_raw = []
    for is_colored_mode, px_mask in ((True, is_colored_wire_px), (False, is_dark_wire_px)):
        sw_mask_m = cv2.morphologyEx(px_mask.astype(np.uint8) * 255, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        sw_cnts_m, _ = cv2.findContours(sw_mask_m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for swc in sw_cnts_m:
            swx, swy, sww, swh = cv2.boundingRect(swc)
            sw_a = float(cv2.contourArea(swc))
            if not (sw_a >= 24.0 and 5 <= sww <= 54 and 4 <= swh <= 56 and swx > 2 and (swx + sww) < (W_TOT - 2)):
                continue
            sw_ymid = swy + swh // 2
            if sw_ymid < 12:
                continue
            if is_colored_mode:
                if (0.28 * H_CAN <= sw_ymid <= 0.68 * H_CAN) and swh > int(round(1.5 * sww)) and sww <= 18:
                    continue
            else:
                if swh > 28 or swh > int(round(1.5 * sww)):
                    continue
            row_hull_sw = np.where(car_hull[max(0, sw_ymid - 6):min(H_CAN, sw_ymid + 7), :] > 0)[1]
            if row_hull_sw.size == 0:
                continue
            h_xl_sw, h_xr_sw = int(np.min(row_hull_sw)), int(np.max(row_hull_sw))
            attached_left = (swx + sww >= h_xl_sw - 10) and (swx < h_xl_sw)
            attached_right = (swx <= h_xr_sw + 10) and (swx + sww > h_xr_sw)
            if attached_left or attached_right:
                sw_blobs_raw.append((sw_ymid, sw_a * (1.5 if is_colored_mode else 1.0)))
    side_wire_blobs = sw_blobs_raw

    if is_real_cam:
        y_bot_lo, y_bot_hi = int(round(0.78 * H_CAN)), int(round(0.985 * H_CAN))
        y_top_lo, y_top_hi = int(round(0.015 * H_CAN)), int(round(0.22 * H_CAN))
    else:
        y_bot_lo, y_bot_hi = int(round(0.64 * H_CAN)), int(round(0.95 * H_CAN))
        y_top_lo, y_top_hi = int(round(0.05 * H_CAN)), int(round(0.36 * H_CAN))

    def _band_physical_anchor(y_lo_b: int, y_hi_b: int, is_bottom: bool) -> Tuple[Optional[float], float, float]:
        """Trả về (anchor_y, total_pin_strength, total_wire_area) nếu đầu xe này có mũi kim / dây cổng sạc gắn trực tiếp."""
        b_pins = []
        for p_cand in detected_pins:
            ps_c, _, py_c, plen_c, pstr_c = p_cand
            if not ((y_lo_b - 8) <= py_c <= (y_hi_b + 8)):
                continue
            py1_c, py2_c = max(0, int(py_c) - 5), min(H_CAN, int(py_c) + 6)
            rc_cols = np.where(car_mask[int(py_c), :] > 0)[0]
            if rc_cols.size >= 16:
                xl_c, xr_c = int(rc_cols[0]), int(rc_cols[-1])
                adj_p = (
                    gray[py1_c:py2_c, xl_c:min(xr_c, xl_c + int(round(W_CAR_CAN * 0.48)))]
                    if ps_c == "LEFT"
                    else gray[py1_c:py2_c, max(xl_c, xr_c - int(round(W_CAR_CAN * 0.48))):xr_c]
                )
                if adj_p.size > 0 and float(np.median(adj_p)) <= min(105.0, car_body_p75_init - 8.0):
                    b_pins.append((float(py_c), float(plen_c * pstr_c)))
        if is_bottom:
            b_wires = [(float(wy), float(wa)) for wy, wa in side_wire_blobs if (y_lo_b - 6) <= wy <= (y_hi_b + 16)]
        else:
            b_wires = [(float(wy), float(wa)) for wy, wa in side_wire_blobs if (y_lo_b - 16) <= wy <= (y_hi_b + 6)]
        pin_sum = sum(w for _, w in b_pins)
        wire_sum = sum(w for _, w in b_wires)
        pts_w = [(y, w * 1.4) for y, w in b_pins] + [(y, w) for y, w in b_wires]
        if not pts_w:
            return None, 0.0, 0.0
        tot_w = sum(w for _, w in pts_w)
        anc_y = sum(y * w for y, w in pts_w) / max(1e-5, tot_w)
        return anc_y, pin_sum, wire_sum

    anc_y_bot, pin_s_bot, sw_area_bot = _band_physical_anchor(y_bot_lo, y_bot_hi, True)
    anc_y_top, pin_s_top, sw_area_top = _band_physical_anchor(y_top_lo, y_top_hi, False)
    strong_phys_bot = (pin_s_bot > 0.0 and pin_s_top == 0.0) or (
        sw_area_bot >= 75.0 and (sw_area_top < 25.0 or sw_area_bot >= 2.2 * sw_area_top)
    )
    strong_phys_top = (pin_s_top > 0.0 and pin_s_bot == 0.0) or (
        sw_area_top >= 75.0 and (sw_area_bot < 25.0 or sw_area_top >= 2.2 * sw_area_bot)
    )

    plug_hint_bot = False
    plug_hint_top = False
    plug_hint_y_can: Optional[float] = None
    if hint_plug_pt is not None and len(hint_plug_pt) >= 2:
        h_can = M_fwd[:, :2] @ np.array([float(hint_plug_pt[0]), float(hint_plug_pt[1])], dtype=np.float32) + M_fwd[:, 2]
        hx_h, hy_h = float(h_can[0]), float(h_can[1])
        if -72.0 <= hx_h <= (W_TOT + 72.0):
            if 0.58 * H_CAN <= hy_h <= 1.25 * H_CAN:
                plug_hint_bot = True
                plug_hint_y_can = float(np.clip(hy_h, y_bot_lo + 4, y_bot_hi - 4))
            elif -0.25 * H_CAN <= hy_h <= 0.42 * H_CAN:
                plug_hint_top = True
                plug_hint_y_can = float(np.clip(hy_h, y_top_lo + 4, y_top_hi - 4))

    # SUY LUẬN AI ONNX KẾT HỢP NEO VẬT LÝ CHỐNG NHẦM KÍNH
    if is_real_cam:
        port_sess, port_inp_name = _get_port_onnx_session()
        if port_sess is not None and port_inp_name is not None:
            try:
                port_src = warped
                if car_body_p75_init < 112.0:
                    p_gain = float(np.clip(145.0 / max(car_body_p75_init, 35.0), 1.0, 2.2))
                    port_src = np.clip(warped.astype(np.float32) * p_gain, 0, 255).astype(np.uint8)
                inp_128 = cv2.resize(port_src, (128, 128), interpolation=cv2.INTER_AREA)
                rgb_128 = cv2.cvtColor(inp_128, cv2.COLOR_BGR2RGB)
                inp_tensor = (rgb_128.transpose(2, 0, 1).astype(np.float32) * (1.0 / 255.0))[None, :, :, :]
                t_logits, p_box = port_sess.run(None, {port_inp_name: inp_tensor})
                tl = t_logits[0].astype(np.float64)
                tl = tl - np.max(tl)
                t_probs = np.exp(tl) / np.sum(np.exp(tl))
                tail_cls = int(np.argmax(t_probs))
                tail_conf = float(t_probs[tail_cls])
                cx_n, cy_n, bw_n, bh_n = [float(v) for v in p_box[0]]

                tail_y_consistent = (
                    (tail_cls == 0 and 0.78 <= cy_n <= 0.97)
                    or (tail_cls == 1 and 0.03 <= cy_n <= 0.22)
                )
                ai_top_weak = (tail_cls == 1 and not (strong_phys_top or plug_hint_top) and tail_conf < 0.94)
                ai_contradicts_phys = (
                    (tail_cls == 1 and (strong_phys_bot or plug_hint_bot) and not strong_phys_top)
                    or (tail_cls == 0 and (strong_phys_top or plug_hint_top) and not strong_phys_bot)
                )
                ai_off_anchor = False
                if tail_cls == 0 and strong_phys_bot and anc_y_bot is not None:
                    if abs(cy_n * float(H_CAN) - anc_y_bot) >= 14.0:
                        ai_off_anchor = True
                elif tail_cls == 1 and strong_phys_top and anc_y_top is not None:
                    if abs(cy_n * float(H_CAN) - anc_y_top) >= 14.0:
                        ai_off_anchor = True
                if plug_hint_y_can is not None and abs(cy_n * float(H_CAN) - plug_hint_y_can) >= 18.0:
                    ai_off_anchor = True

                if (
                    not ai_contradicts_phys
                    and not ai_off_anchor
                    and not ai_top_weak
                    and tail_conf >= 0.72
                    and (0.14 <= cx_n <= 0.86)
                    and tail_y_consistent
                ):
                    cx_c_ai = cx_n * float(W_TOT)
                    cy_c_ai = cy_n * float(H_CAN)
                    hw_ai = max(14.0, min(float(W_CAR_CAN) * 0.34, 0.5 * bw_n * float(W_TOT)))
                    hh_ai = max(6.0, min(float(H_CAN) * 0.072, 0.5 * bh_n * float(H_CAN)))
                    body_hw_ai = min(hw_ai, float(W_CAR_CAN) * 0.24)

                    corners_ai = np.array([
                        [cx_c_ai - hw_ai, cy_c_ai - hh_ai],
                        [cx_c_ai + hw_ai, cy_c_ai - hh_ai],
                        [cx_c_ai + hw_ai, cy_c_ai + hh_ai],
                        [cx_c_ai - hw_ai, cy_c_ai + hh_ai],
                    ], dtype=np.float32)
                    corners_orig_ai = corners_ai @ M_inv[:, :2].T + M_inv[:, 2]
                    port_poly_ai = [
                        [max(0, min(w_orig - 1, int(round(float(p[0]))))), max(0, min(h_orig - 1, int(round(float(p[1])))))]
                        for p in corners_orig_ai
                    ]
                    ctr_orig_ai = np.mean(corners_orig_ai, axis=0)
                    port_pt_ai = [
                        max(0, min(w_orig - 1, int(round(float(ctr_orig_ai[0]))))),
                        max(0, min(h_orig - 1, int(round(float(ctr_orig_ai[1]))))),
                    ]
                    ai_port_in_slot = (
                        slot_poly_check is None
                        or cv2.pointPolygonTest(slot_poly_check, (float(port_pt_ai[0]), float(port_pt_ai[1])), True) >= -14.0
                    )
                    if ai_port_in_slot:
                        xs_ai = [p[0] for p in port_poly_ai]
                        ys_ai = [p[1] for p in port_poly_ai]
                        port_bbox_ai = [int(min(xs_ai)), int(min(ys_ai)), int(max(xs_ai)), int(max(ys_ai))]

                        body_c_ai = np.array([
                            [cx_c_ai - body_hw_ai, cy_c_ai - hh_ai],
                            [cx_c_ai + body_hw_ai, cy_c_ai - hh_ai],
                            [cx_c_ai + body_hw_ai, cy_c_ai + hh_ai],
                            [cx_c_ai - body_hw_ai, cy_c_ai + hh_ai],
                        ], dtype=np.float32) @ M_inv[:, :2].T + M_inv[:, 2]
                        bxs_ai = [max(0, min(w_orig - 1, int(round(float(p[0]))))) for p in body_c_ai]
                        bys_ai = [max(0, min(h_orig - 1, int(round(float(p[1]))))) for p in body_c_ai]
                        port_body_bbox_ai = [int(min(bxs_ai)), int(min(bys_ai)), int(max(bxs_ai)), int(max(bys_ai))]

                        sx_ai = work_w / float(w_orig)
                        sy_ai = work_h / float(h_orig)
                        port_mask_h_ai = np.zeros((work_h, work_w), dtype=np.uint8)
                        hx1_ai = max(0, min(work_w - 1, int(round(port_body_bbox_ai[0] * sx_ai))))
                        hy1_ai = max(0, min(work_h - 1, int(round(port_body_bbox_ai[1] * sy_ai))))
                        hx2_ai = max(hx1_ai + 1, min(work_w, int(round(port_body_bbox_ai[2] * sx_ai))))
                        hy2_ai = max(hy1_ai + 1, min(work_h, int(round(port_body_bbox_ai[3] * sy_ai))))
                        cv2.rectangle(port_mask_h_ai, (hx1_ai, hy1_ai), (hx2_ai, hy2_ai), 255, -1)

                        return {
                            "port_point": port_pt_ai,
                            "port_bbox": port_bbox_ai,
                            "port_body_bbox": port_body_bbox_ai,
                            "port_poly": port_poly_ai,
                            "pin_tip": None,
                            "port_mask_h": port_mask_h_ai,
                            "score": float(tail_conf * 100.0),
                            "dark_ratio": 1.0,
                            "band": "TAIL_BOTTOM" if tail_cls == 0 else "TAIL_TOP",
                        }
            except Exception:
                pass

    # CHẤM ĐIỂM THANH CỔNG SẠC DUPONT TRONG THÂN XE
    kh = max(11, int(round(H_CAN * 0.105)) | 1)
    k_bh = cv2.getStructuringElement(cv2.MORPH_RECT, (3, kh))
    blackhat = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, k_bh).astype(np.float32)

    grad_along = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3))
    grad_edge = np.clip(grad_along * 0.35, 0.0, 90.0)

    car_body_p75 = car_body_p75_init
    dark_ref = min(135.0, max(55.0, car_body_p75 * 0.94))
    dark_score = np.clip(dark_ref - gray.astype(np.float32), 0.0, dark_ref)
    if is_real_cam:
        base_score = (0.45 * blackhat + 0.20 * grad_edge + 0.35 * dark_score) * not_bright_blue
    else:
        base_score = (0.55 * blackhat + 0.25 * grad_edge + 0.20 * dark_score) * not_bright_blue

    bw_bar = max(14, int(round(W_CAR_CAN * 0.48)))
    bh_bar = max(8, int(round(H_CAN * 0.08)))

    if is_real_cam:
        rear_win_diff_bot = 0.0
        rear_win_diff_top = 0.0
    else:
        c_x1, c_x2 = PAD_X + int(round(0.32 * W_CAR_CAN)), PAD_X + int(round(0.68 * W_CAR_CAN))
        g_in_bot = float(np.median(gray[int(round(0.58 * H_CAN)):int(round(0.72 * H_CAN)), c_x1:c_x2]))
        g_in_top = float(np.median(gray[int(round(0.28 * H_CAN)):int(round(0.42 * H_CAN)), c_x1:c_x2]))
        rear_win_diff_bot = float(np.clip(g_in_top - g_in_bot, -30.0, 45.0))
        rear_win_diff_top = float(np.clip(g_in_bot - g_in_top, -30.0, 45.0))

    x_l_lim = PAD_X + int(round(0.06 * W_CAR_CAN))
    x_r_lim = PAD_X + int(round(0.94 * W_CAR_CAN))

    body_for_band = (car_mask == 255) if is_real_cam else car_body
    mask_bot = np.zeros((H_CAN, W_TOT), dtype=bool)
    mask_bot[y_bot_lo:y_bot_hi, x_l_lim:x_r_lim] = True
    mask_bot &= body_for_band

    mask_top = np.zeros((H_CAN, W_TOT), dtype=bool)
    mask_top[y_top_lo:y_top_hi, x_l_lim:x_r_lim] = True
    mask_top &= body_for_band

    candidate_bands = [
        ("TAIL_BOTTOM", mask_bot, y_bot_lo, y_bot_hi, rear_win_diff_bot, sw_area_bot, sw_area_top, anc_y_bot, plug_hint_bot),
        ("TAIL_TOP", mask_top, y_top_lo, y_top_hi, rear_win_diff_top, sw_area_top, sw_area_bot, anc_y_top, plug_hint_top),
    ]

    best_cand = None
    best_total_score = -1e9
    for band_tag, band_mask, y_lo, y_hi, rear_ctx_diff, sw_area_self, sw_area_other, band_anc_y, band_plug_hint in candidate_bands:
        if band_tag == "TAIL_TOP" and plug_hint_bot and not strong_phys_top:
            continue
        if band_tag == "TAIL_BOTTOM" and plug_hint_top and not strong_phys_bot:
            continue
        if not np.any(band_mask):
            continue
        band_score = base_score * band_mask.astype(np.float32)
        bar_resp = cv2.boxFilter(band_score, cv2.CV_32F, (bw_bar, bh_bar))
        bar_resp[~band_mask] = 0.0

        raw_band_pins = [p for p in detected_pins if (y_lo - 10) <= p[2] <= (y_hi + 10)]
        valid_band_pins = []
        for p_cand in raw_band_pins:
            ps_c, _, py_c, _, _ = p_cand
            py1_c, py2_c = max(0, int(py_c) - 5), min(H_CAN, int(py_c) + 6)
            rc_cols = np.where(car_mask[int(py_c), :] > 0)[0]
            if rc_cols.size >= 16:
                xl_c, xr_c = int(rc_cols[0]), int(rc_cols[-1])
                if ps_c == "LEFT":
                    adj_p = gray[py1_c:py2_c, xl_c:min(xr_c, xl_c + int(round(W_CAR_CAN * 0.48)))]
                else:
                    adj_p = gray[py1_c:py2_c, max(xl_c, xr_c - int(round(W_CAR_CAN * 0.48))):xr_c]
                if adj_p.size > 0 and float(np.median(adj_p)) <= min(105.0, car_body_p75 - 8.0):
                    valid_band_pins.append(p_cand)
        best_pin = max(valid_band_pins, key=lambda p: p[3] * p[4]) if valid_band_pins else None

        has_band_side_wire = (sw_area_self >= 28.0) and (sw_area_other < 20.0 or sw_area_self >= 1.8 * sw_area_other)
        if band_plug_hint and plug_hint_y_can is not None:
            row_w = np.exp(-0.5 * ((np.arange(H_CAN, dtype=np.float32) - float(plug_hint_y_can)) / 9.0) ** 2)[:, None]
            bar_guided = (bar_resp + 1.0) * (0.20 + 1.80 * row_w)
            bar_guided[~band_mask] = 0.0
            best_flat = int(np.argmax(bar_guided))
        elif best_pin is not None:
            py_p = float(best_pin[2])
            row_w = np.exp(-0.5 * ((np.arange(H_CAN, dtype=np.float32) - py_p) / 9.0) ** 2)[:, None]
            bar_guided = bar_resp * (1.0 + 0.85 * row_w)
            best_flat = int(np.argmax(bar_guided))
        elif has_band_side_wire and band_anc_y is not None:
            row_w = np.exp(-0.5 * ((np.arange(H_CAN, dtype=np.float32) - float(band_anc_y)) / 8.5) ** 2)[:, None]
            bar_guided = bar_resp * (0.30 + 1.40 * row_w)
            best_flat = int(np.argmax(bar_guided))
        elif is_real_cam and band_tag == "TAIL_BOTTOM":
            pref_y = 0.91 * float(H_CAN)
            row_w = np.exp(-0.5 * ((np.arange(H_CAN, dtype=np.float32) - pref_y) / 18.0) ** 2)[:, None]
            bar_guided = bar_resp * (0.70 + 0.55 * row_w)
            best_flat = int(np.argmax(bar_guided))
        else:
            best_flat = int(np.argmax(bar_resp))
        cy_l, cx_l = np.unravel_index(best_flat, bar_resp.shape)
        val = float(bar_resp[cy_l, cx_l])
        if val < (5.0 if is_real_cam else 6.0) and best_pin is None and not has_band_side_wire and not band_plug_hint:
            continue

        px1 = max(0, int(cx_l) - bw_bar // 2)
        px2 = min(W_TOT, int(cx_l) + bw_bar // 2)
        py1 = max(0, int(cy_l) - bh_bar // 2)
        py2 = min(H_CAN, int(cy_l) + bh_bar // 2)
        patch_g = gray[py1:py2, px1:px2]
        patch_m = band_mask[py1:py2, px1:px2]
        if patch_g.size == 0 or not np.any(patch_m):
            continue

        vals_in = patch_g[patch_m]
        dark_thr = min(135.0, max(45.0, car_body_p75 - 8.0))
        dark_ratio = float(np.mean(vals_in < dark_thr))
        p25_gray = float(np.percentile(vals_in, 25))
        max_p25 = min(122.0, max(40.0, car_body_p75 - 10.0))
        if best_pin is None and not has_band_side_wire and not band_plug_hint and (dark_ratio < (0.22 if is_real_cam else 0.25) or p25_gray > max_p25):
            continue

        bh_local = float(np.mean(blackhat[py1:py2, px1:px2][patch_m]))
        ge_local = float(np.mean(grad_edge[py1:py2, px1:px2][patch_m]))
        pin_bonus = 45.0 if best_pin is not None else (38.0 if has_band_side_wire else 0.0)
        charger_side_prior = (60.0 if is_real_cam else 30.0) if band_tag == "TAIL_BOTTOM" else 0.0
        plug_bonus = 80.0 if band_plug_hint else 0.0
        total_sc = val + 0.60 * bh_local + 0.35 * ge_local + 0.65 * rear_ctx_diff + charger_side_prior + pin_bonus + plug_bonus

        cand_orig = M_inv[:, :2] @ np.array([float(cx_l), float(cy_l)], dtype=np.float32) + M_inv[:, 2]
        cand_gx, cand_gy = float(cand_orig[0]), float(cand_orig[1])

        if hint_plug_pt is not None:
            d_hint = float(np.hypot(cand_gx - hint_plug_pt[0], cand_gy - hint_plug_pt[1]))
            max_h = 115.0
            if d_hint <= max_h:
                total_sc += max(0.0, 28.0 * (1.0 - d_hint / max_h))

        if total_sc > best_total_score:
            best_total_score = total_sc
            best_cand = (int(cx_l), int(cy_l), int(px1), int(py1), int(px2), int(py2), val, dark_ratio, band_tag, best_pin)

    if best_cand is None:
        return None

    cx_l, cy_l, px1, py1, px2, py2, best_val, dark_ratio, band_tag, best_pin = best_cand

    y_r1 = max(0, cy_l - max(4, bh_bar // 2))
    y_r2 = min(H_CAN, cy_l + max(4, bh_bar // 2) + 1)
    row_g = gray[y_r1:y_r2, :]
    row_not_blue = not_bright_blue[y_r1:y_r2, :]
    row_car_cols = np.where(car_mask[cy_l, :] > 0)[0]
    car_xl_row = int(row_car_cols[0]) if row_car_cols.size > 0 else (PAD_X + 6)
    car_xr_row = int(row_car_cols[-1]) if row_car_cols.size > 0 else (PAD_X + W_CAR_CAN - 6)

    col_mean_g = np.mean(row_g, axis=0)
    col_blue_ok = (np.mean(row_not_blue, axis=0) >= 0.75)
    in_car_cols = (car_mask[cy_l, :] > 0) & col_blue_ok
    if np.any(in_car_cols):
        row_p30 = float(np.percentile(col_mean_g[in_car_cols], 30))
        rect_thr = min(108.0, max(55.0, row_p30 + 22.0))
    else:
        rect_thr = 85.0
    is_dark_rect_col = in_car_cols & (col_mean_g <= rect_thr)

    runs = []
    c_start = None
    for x_i in range(W_TOT):
        if is_dark_rect_col[x_i]:
            if c_start is None:
                c_start = x_i
        else:
            if c_start is not None:
                runs.append((c_start, x_i - 1))
                c_start = None
    if c_start is not None:
        runs.append((c_start, W_TOT - 1))

    merged_runs = []
    for r_l, r_r in runs:
        if merged_runs and (r_l - merged_runs[-1][1]) <= 3:
            merged_runs[-1] = (merged_runs[-1][0], r_r)
        else:
            merged_runs.append((r_l, r_r))

    target_w_min = max(24, int(round(W_CAR_CAN * 0.34)))
    target_w_max = max(54, int(round(W_CAR_CAN * 0.68)))
    bx1_can, bx2_can = px1, px2

    valid_pin_for_rect = False
    if best_pin is not None:
        p_side_chk, _, p_y_chk, _, _ = best_pin
        py_c1, py_c2 = max(0, int(p_y_chk) - 5), min(H_CAN, int(p_y_chk) + 6)
        row_chk_cols = np.where(car_mask[int(p_y_chk), :] > 0)[0]
        if row_chk_cols.size >= 16:
            cxl_chk, cxr_chk = int(row_chk_cols[0]), int(row_chk_cols[-1])
            if p_side_chk == "LEFT":
                adj_patch = gray[py_c1:py_c2, cxl_chk:min(cxr_chk, cxl_chk + int(round(W_CAR_CAN * 0.48)))]
            else:
                adj_patch = gray[py_c1:py_c2, max(cxl_chk, cxr_chk - int(round(W_CAR_CAN * 0.48))):cxr_chk]
            if adj_patch.size > 0 and float(np.median(adj_patch)) <= min(90.0, car_body_p75 - 12.0):
                valid_pin_for_rect = True

    if best_pin is not None and valid_pin_for_rect:
        p_side, _, p_y, _, _ = best_pin
        cy_l = int(round(0.45 * cy_l + 0.55 * float(p_y)))
        if p_side == "LEFT":
            cand_runs = [rn for rn in merged_runs if (rn[1] - rn[0] + 1) >= 16 and rn[0] <= car_xl_row + 24]
            if cand_runs:
                r_l, r_r = min(cand_runs, key=lambda rn: abs(rn[0] - car_xl_row))
                bx1_can = max(car_xl_row, r_l)
                bx2_can = min(car_xr_row, r_r, bx1_can + target_w_max)
                if (bx2_can - bx1_can) < target_w_min:
                    bx2_can = min(car_xr_row, bx1_can + int(round(W_CAR_CAN * 0.52)))
            else:
                bx1_can = car_xl_row
                bx2_can = min(car_xr_row, car_xl_row + int(round(W_CAR_CAN * 0.54)))
        else:
            cand_runs = [rn for rn in merged_runs if (rn[1] - rn[0] + 1) >= 16 and rn[1] >= car_xr_row - 24]
            if cand_runs:
                r_l, r_r = min(cand_runs, key=lambda rn: abs(rn[1] - car_xr_row))
                bx2_can = min(car_xr_row, r_r)
                bx1_can = max(car_xl_row, r_l, bx2_can - target_w_max)
                if (bx2_can - bx1_can) < target_w_min:
                    bx1_can = max(car_xl_row, bx2_can - int(round(W_CAR_CAN * 0.52)))
            else:
                bx2_can = car_xr_row
                bx1_can = max(car_xl_row, car_xr_row - int(round(W_CAR_CAN * 0.54)))
    else:
        valid_runs = [rn for rn in merged_runs if (rn[1] - rn[0] + 1) >= 18]
        if valid_runs:
            best_run = max(
                valid_runs,
                key=lambda rn: (min(rn[1] - rn[0] + 1, target_w_max)) * max(10.0, 140.0 - float(np.mean(col_mean_g[rn[0]:rn[1] + 1])))
            )
            r_l, r_r = best_run
            if (r_r - r_l) > target_w_max:
                r_mid = max(r_l + target_w_max // 2, min(r_r - target_w_max // 2, cx_l))
                bx1_can = int(r_mid - target_w_max // 2)
                bx2_can = int(r_mid + target_w_max // 2)
            else:
                bx1_can, bx2_can = r_l, r_r
                target_w_std = max(44, int(round(W_CAR_CAN * 0.50)))
                if (bx2_can - bx1_can) < target_w_std:
                    dist_l = abs(bx1_can - car_xl_row)
                    dist_r = abs(car_xr_row - bx2_can)
                    if dist_l <= dist_r:
                        bx2_can = min(car_xr_row, bx1_can + target_w_std)
                    else:
                        bx1_can = max(car_xl_row, bx2_can - target_w_std)
        bx1_can = max(car_xl_row, bx1_can)
        bx2_can = min(car_xr_row, bx2_can)

    rect_cx_can = 0.5 * float(bx1_can + bx2_can)
    body_hw = max(10.0, min(float(W_CAR_CAN) * 0.24, 0.5 * float(bx2_can - bx1_can)))
    body_corners_can = np.array([
        [rect_cx_can - body_hw, float(cy_l - bh_bar // 2)],
        [rect_cx_can + body_hw, float(cy_l - bh_bar // 2)],
        [rect_cx_can + body_hw, float(cy_l + bh_bar // 2)],
        [rect_cx_can - body_hw, float(cy_l + bh_bar // 2)],
    ], dtype=np.float32)
    body_corners_orig = body_corners_can @ M_inv[:, :2].T + M_inv[:, 2]
    bxs_p = [max(0, min(w_orig - 1, int(round(float(p[0]))))) for p in body_corners_orig]
    bys_p = [max(0, min(h_orig - 1, int(round(float(p[1]))))) for p in body_corners_orig]
    port_body_bbox = [int(min(bxs_p)), int(min(bys_p)), int(max(bxs_p)), int(max(bys_p))]

    corners_can = np.array([
        [float(bx1_can), float(cy_l - bh_bar // 2)],
        [float(bx2_can), float(cy_l - bh_bar // 2)],
        [float(bx2_can), float(cy_l + bh_bar // 2)],
        [float(bx1_can), float(cy_l + bh_bar // 2)],
    ], dtype=np.float32)
    corners_orig = corners_can @ M_inv[:, :2].T + M_inv[:, 2]
    port_poly = [
        [max(0, min(w_orig - 1, int(round(float(p[0]))))), max(0, min(h_orig - 1, int(round(float(p[1])))))]
        for p in corners_orig
    ]
    ctr_orig = np.mean(corners_orig, axis=0)
    port_pt = [
        max(0, min(w_orig - 1, int(round(float(ctr_orig[0]))))),
        max(0, min(h_orig - 1, int(round(float(ctr_orig[1]))))),
    ]
    if slot_poly_check is not None:
        if cv2.pointPolygonTest(slot_poly_check, (float(port_pt[0]), float(port_pt[1])), True) < -14.0:
            return None
    xs_p = [p[0] for p in port_poly]
    ys_p = [p[1] for p in port_poly]
    port_bbox = [int(min(xs_p)), int(min(ys_p)), int(max(xs_p)), int(max(ys_p))]

    sx = work_w / float(w_orig)
    sy = work_h / float(h_orig)
    port_mask_h = np.zeros((work_h, work_w), dtype=np.uint8)
    hx1 = max(0, min(work_w - 1, int(round(port_body_bbox[0] * sx))))
    hy1 = max(0, min(work_h - 1, int(round(port_body_bbox[1] * sy))))
    hx2 = max(hx1 + 1, min(work_w, int(round(port_body_bbox[2] * sx))))
    hy2 = max(hy1 + 1, min(work_h, int(round(port_body_bbox[3] * sy))))
    cv2.rectangle(port_mask_h, (hx1, hy1), (hx2, hy2), 255, -1)

    return {
        "port_point": port_pt,
        "port_bbox": port_bbox,
        "port_body_bbox": port_body_bbox,
        "port_poly": port_poly,
        "pin_tip": None,
        "port_mask_h": port_mask_h,
        "score": best_val,
        "dark_ratio": dark_ratio,
        "band": band_tag,
    }


def _inspect_metal_pin_and_mating(
    frame: Optional[np.ndarray],
    plug_pt: Optional[List[int]],
    plug_bbox: Optional[List[int]],
    port_info: Optional[Dict[str, Any]],
    car_bbox: Tuple[int, int, int, int],
    port_overlap: bool = False,
) -> Dict[str, Any]:
    """Quan sát vùng đầu kim kim loại giữa vỏ nhựa đen SÚNG SẠC và CỔNG SẠC trên ảnh gốc 1080p."""
    if port_info is None or plug_pt is None:
        return {
            "near_port": True if port_info is None else False,
            "pin_visible": False,
            "pin_disappeared": True if port_info is None else False,
            "box_gap": 0.0,
            "bright_cut_ratio": 0.0,
        }

    pt_p = port_info["port_point"]
    q_bbox = port_info.get("port_body_bbox") or port_info.get("port_bbox")
    d_gp = float(np.hypot(plug_pt[0] - pt_p[0], plug_pt[1] - pt_p[1]))
    _, _, bw_c, bh_c = car_bbox
    max_mate_dist = max(78.0, 0.54 * max(bw_c, bh_c))

    box_gap = d_gp
    if plug_bbox is not None and len(plug_bbox) == 4 and q_bbox is not None and len(q_bbox) == 4:
        dx_g = max(0.0, max(float(plug_bbox[0] - q_bbox[2]), float(q_bbox[0] - plug_bbox[2])))
        dy_g = max(0.0, max(float(plug_bbox[1] - q_bbox[3]), float(q_bbox[1] - plug_bbox[3])))
        box_gap = float(np.hypot(dx_g, dy_g))

    near_port = (d_gp <= max_mate_dist) or port_overlap or (box_gap <= 14.0)
    inline_mating = (
        near_port
        and (abs(float(plug_pt[1]) - float(pt_p[1])) <= 24.0 or abs(float(plug_pt[0]) - float(pt_p[0])) <= 24.0)
        and (box_gap <= 56.0)
    )
    if not near_port or (not port_overlap and box_gap > 22.0 and not inline_mating):
        return {
            "near_port": near_port,
            "pin_visible": True,
            "pin_disappeared": False,
            "inline_mated": False,
            "box_gap": box_gap,
            "bright_cut_ratio": 1.0,
        }

    if frame is None:
        return {
            "near_port": True,
            "pin_visible": False,
            "pin_disappeared": True,
            "inline_mated": bool(inline_mating),
            "box_gap": box_gap,
            "bright_cut_ratio": 0.0,
        }

    h_f, w_f = frame.shape[:2]
    p_a = np.array([float(plug_pt[0]), float(plug_pt[1])], dtype=np.float32)
    p_b = np.array([float(pt_p[0]), float(pt_p[1])], dtype=np.float32)
    vec = p_b - p_a
    v_len = float(np.linalg.norm(vec))
    if v_len < 6.0:
        return {
            "near_port": True,
            "pin_visible": False,
            "pin_disappeared": True,
            "inline_mated": True,
            "box_gap": box_gap,
            "bright_cut_ratio": 0.0,
        }

    v_dir = vec / v_len
    n_perp = np.array([-v_dir[1], v_dir[0]], dtype=np.float32)

    seg_start = 0.15 * v_len
    seg_end = 0.85 * v_len
    n_steps = max(12, min(90, int(round(seg_end - seg_start)) + 1))
    s_vals = np.linspace(seg_start, seg_end, n_steps, dtype=np.float32)[:, None]
    step_px = float((seg_end - seg_start) / max(1, n_steps - 1))
    offs = np.array([-2.0, -1.0, 0.0, 1.0, 2.0], dtype=np.float32)
    center_pts = p_a[None, :] + s_vals * v_dir[None, :]
    grid = center_pts[:, None, :] + offs[None, :, None] * n_perp[None, None, :]
    xs = np.clip(np.round(grid[:, :, 0]).astype(np.int32), 0, w_f - 1)
    ys = np.clip(np.round(grid[:, :, 1]).astype(np.int32), 0, h_f - 1)

    bgr_s = frame[ys, xs].astype(np.float32)
    gray_s = 0.114 * bgr_s[:, :, 0] + 0.587 * bgr_s[:, :, 1] + 0.299 * bgr_s[:, :, 2]

    min_across = np.min(gray_s, axis=1)
    dark_ref = float(np.percentile(min_across, 35))
    bright_thresh = max(125.0, dark_ref + 52.0)
    bright_cuts = (min_across > bright_thresh)
    bright_cut_ratio = float(np.mean(bright_cuts))

    max_bright_run = 0
    cur_run = 0
    for is_b in bright_cuts:
        if is_b:
            cur_run += 1
            if cur_run > max_bright_run:
                max_bright_run = cur_run
        else:
            cur_run = 0
    bright_gap_px = float(max_bright_run) * step_px

    pin_visible = (dark_ref > 105.0) or (bright_gap_px >= 4.5) or (bright_cut_ratio >= 0.30)

    return {
        "near_port": True,
        "pin_visible": bool(pin_visible),
        "pin_disappeared": not bool(pin_visible),
        "inline_mated": bool(inline_mating and not pin_visible),
        "box_gap": box_gap,
        "bright_gap_px": bright_gap_px,
        "bright_cut_ratio": bright_cut_ratio,
    }


class EVCableDetector:
    """Bộ nhận diện dây sạc màu xanh (1 đường tâm đơn) & xác minh cắm khít Trụ EV <-> Ổ cắm trên xe."""

    def __init__(self, model_path: str = CABLE_MODEL_PATH):
        self.model_path = model_path
        self.session = None
        self.input_name = "input"
        self.input_size = 64
        self.net_cv = None
        self.device = "CPU"
        self._geom_cache_key = None
        self._geom_cache = None
        self._port_anchors: Dict[str, Dict[str, Any]] = {}

        self._work_w = 640
        self._work_h = 360
        self._k_thick = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        self._k_thick_dil = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        self._k_bridge_small = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._k_bridge_gap = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
        self._k_car_erode = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._k_ev_pad = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        self._k_ev_touch = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
        self._k_slot_touch = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))
        self._k_plug_thin = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
        self._k_excl_dil = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
        self._k_plug_dil = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        self._k_car_contact = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))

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

        if os.path.exists(model_path):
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
                    inp_meta = self.session.get_inputs()[0]
                    self.input_name = inp_meta.name
                    if len(inp_meta.shape) == 4 and isinstance(inp_meta.shape[2], int):
                        self.input_size = int(inp_meta.shape[2])
            except Exception:
                self.session = None

            if self.session is None:
                try:
                    self.net_cv = cv2.dnn.readNetFromONNX(model_path)
                    self.device = "CPU"
                except Exception:
                    self.net_cv = None

    def predict_cable_patch(self, patch_bgr: np.ndarray) -> float:
        """Dự đoán xác suất p_connected ∈ [0, 1] cho 1 mảnh ảnh (đã cắm khít vào ổ cắm trên xe hay chưa)."""
        return self.predict_cable_patches_batch([patch_bgr])[0]

    def predict_cable_patches_batch(self, patches_bgr: List[Optional[np.ndarray]]) -> List[float]:
        """Suy luận ONNX theo lô trả về xác suất p_cable_connected ∈ [0, 1] cho từng ô."""
        n = len(patches_bgr)
        if n == 0 or (self.session is None and self.net_cv is None):
            return [0.5] * n

        sz = self.input_size
        valid_indices = []
        batch_list = []
        for idx, patch in enumerate(patches_bgr):
            if patch is not None and patch.size > 0:
                resized = cv2.resize(patch, (sz, sz), interpolation=cv2.INTER_AREA)
                rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                batch_list.append(rgb.transpose(2, 0, 1))
                valid_indices.append(idx)

        probs_out = [0.0] * n
        if not batch_list:
            return probs_out

        inp = np.stack(batch_list, axis=0).astype(np.float32) * (1.0 / 255.0)
        if self.session is not None:
            try:
                out = self.session.run(None, {self.input_name: inp})[0]
                for out_i, orig_idx in enumerate(valid_indices):
                    probs_out[orig_idx] = float(out[out_i, 1])
                return probs_out
            except Exception:
                pass

        if self.net_cv is not None:
            for out_i, orig_idx in enumerate(valid_indices):
                self.net_cv.setInput(inp[out_i:out_i + 1])
                out = self.net_cv.forward()[0]
                probs_out[orig_idx] = float(out[1])
        return probs_out

    def _get_or_build_geom_cache(
        self,
        w_orig: int,
        h_orig: int,
        slots_pts: Dict[str, List[List[int]]],
        ev_chargers_pts: Dict[str, List[List[int]]]
    ) -> Dict[str, Any]:
        """Cache toàn bộ mặt nạ vùng tiếp xúc trụ sạc EV & ô đỗ."""
        work_w, work_h = self._work_w, self._work_h
        key = (
            w_orig, h_orig,
            tuple((k, tuple(tuple(int(c) for c in p) for p in v)) for k, v in sorted(slots_pts.items())),
            tuple((k, tuple(tuple(int(c) for c in p) for p in v)) for k, v in sorted(ev_chargers_pts.items())),
        )
        if self._geom_cache is not None and self._geom_cache_key == key:
            return self._geom_cache

        sx = work_w / float(w_orig)
        sy = work_h / float(h_orig)

        min_slot_y_h = work_h
        for pts in slots_pts.values():
            if len(pts) == 4:
                my = int(min(p[1] for p in pts) * sy)
                if my < min_slot_y_h:
                    min_slot_y_h = my
        y_top_guard = max(0, min_slot_y_h - 16) if min_slot_y_h < work_h else 0

        ev_box_mask = np.zeros((work_h, work_w), dtype=np.uint8)
        ev_polys_h: Dict[str, np.ndarray] = {}
        ev_touch_masks: Dict[str, np.ndarray] = {}
        for ev_name, pts in ev_chargers_pts.items():
            if len(pts) >= 4:
                p_h = np.round(np.array(pts, dtype=np.float32) * [sx, sy]).astype(np.int32)
                ev_polys_h[ev_name] = p_h
                m_ev = np.zeros((work_h, work_w), dtype=np.uint8)
                cv2.fillPoly(m_ev, [p_h], 255)
                cv2.fillPoly(ev_box_mask, [p_h], 255)
                ev_touch_masks[ev_name] = cv2.dilate(m_ev, self._k_ev_touch)

        ev_box_pad = cv2.dilate(ev_box_mask, self._k_ev_pad)
        not_ev_box_pad = cv2.bitwise_not(ev_box_pad)

        slot_polys_h: Dict[str, np.ndarray] = {}
        slot_masks_h: Dict[str, np.ndarray] = {}
        slot_touch_masks: Dict[str, np.ndarray] = {}
        all_slots_mask_h = np.zeros((work_h, work_w), dtype=np.uint8)
        slot_crop_boxes: Dict[str, Tuple[int, int, int, int]] = {}
        for s_name, pts in slots_pts.items():
            if len(pts) == 4:
                p_h = np.round(np.array(pts, dtype=np.float32) * [sx, sy]).astype(np.int32)
                slot_polys_h[s_name] = p_h
                m_s = np.zeros((work_h, work_w), dtype=np.uint8)
                cv2.fillPoly(m_s, [p_h], 255)
                slot_masks_h[s_name] = m_s
                cv2.fillPoly(all_slots_mask_h, [p_h], 255)
                slot_touch_masks[s_name] = cv2.dilate(m_s, self._k_slot_touch)

                pts_f = np.array(pts, dtype=np.float32)
                ctr_s = np.mean(pts_f, axis=0)
                d_edges = [float(np.linalg.norm(pts_f[(k + 1) % 4] - pts_f[k])) for k in range(4)]
                half_sq = int(round(0.56 * max(d_edges)))
                slot_crop_boxes[s_name] = (
                    max(0, int(ctr_s[0]) - half_sq), max(0, int(ctr_s[1]) - half_sq),
                    min(w_orig, int(ctr_s[0]) + half_sq), min(h_orig, int(ctr_s[1]) + half_sq)
                )

        self._geom_cache_key = key
        self._geom_cache = {
            "y_top_guard": y_top_guard,
            "not_ev_box_pad": not_ev_box_pad,
            "ev_polys_h": ev_polys_h,
            "ev_touch_masks": ev_touch_masks,
            "slot_polys_h": slot_polys_h,
            "slot_masks_h": slot_masks_h,
            "slot_touch_masks": slot_touch_masks,
            "all_slots_mask_h": all_slots_mask_h,
            "slot_crop_boxes": slot_crop_boxes,
        }
        return self._geom_cache

    def detect_cables(
        self,
        frame: np.ndarray,
        slots_pts: Dict[str, List[List[int]]],
        ev_chargers_pts: Dict[str, List[List[int]]],
        use_roi_band: bool = True,
    ) -> Dict[str, Any]:
        """Phát hiện dây sạc màu xanh (dạng 1 đường tâm đơn), truy vết Trụ EV <-> Ô đỗ, và tạo exclusion_mask."""
        h_orig, w_orig = frame.shape[:2]
        work_w, work_h = self._work_w, self._work_h
        inv_sx = w_orig / float(work_w)
        inv_sy = h_orig / float(work_h)

        gcache = self._get_or_build_geom_cache(w_orig, h_orig, slots_pts, ev_chargers_pts)
        y_top_guard = gcache["y_top_guard"]
        not_ev_box_pad = gcache["not_ev_box_pad"]
        ev_polys_h = gcache["ev_polys_h"]
        ev_touch_masks = gcache["ev_touch_masks"]
        slot_polys_h = gcache["slot_polys_h"]
        slot_masks_h = gcache["slot_masks_h"]
        slot_touch_masks = gcache["slot_touch_masks"]
        all_slots_mask_h = gcache["all_slots_mask_h"]
        slot_crop_boxes = gcache["slot_crop_boxes"]

        y_proc_top = max(0, y_top_guard - 8) if use_roi_band else 0
        y_orig_top = max(0, min(h_orig - 2, int(round(y_proc_top * inv_sy))))
        roi_h = max(2, work_h - y_proc_top)

        f_band = cv2.resize(frame[y_orig_top:h_orig, :], (work_w, roi_h), interpolation=cv2.INTER_AREA)
        hsv_band = cv2.cvtColor(f_band, cv2.COLOR_BGR2HSV)
        gray_band = cv2.cvtColor(f_band, cv2.COLOR_BGR2GRAY)

        b_f = f_band[:, :, 0].astype(np.float32)
        g_f = f_band[:, :, 1].astype(np.float32)
        r_f = f_band[:, :, 2].astype(np.float32)
        bmr_f = b_f - r_f
        bmg_f = b_f - g_f
        rel_bg = bmg_f / (b_f + 1.0)
        bmr_ridge_band = bmr_f - cv2.GaussianBlur(bmr_f, (15, 15), 0)

        h_ch = hsv_band[:, :, 0]
        s_band = hsv_band[:, :, 1]
        v_ch = hsv_band[:, :, 2]

        not_glare_strong = ~((g_f >= 180.0) & (r_f >= 95.0))
        not_glare_weak = ~((g_f >= 188.0) & (r_f >= 108.0))

        strong_hazy_cobalt_b = (
            (h_ch >= 108) & (h_ch <= 128) &
            (s_band >= 54) & (v_ch >= 72) &
            (bmr_f >= 26.0) & (bmg_f >= 19.0) &
            (rel_bg >= 0.16) & (bmr_ridge_band >= 14.0) &
            not_glare_strong
        )
        strong_blue_b = (
            (
                (h_ch >= 104) & (h_ch <= 128) &
                (s_band >= 105) & (v_ch >= 88) &
                (bmr_f >= 64.0) & (bmg_f >= 34.0) &
                (rel_bg >= 0.22) & (bmr_ridge_band >= 16.0) &
                not_glare_strong
            )
            | strong_hazy_cobalt_b
        ).astype(np.uint8) * 255

        weak_hazy_cobalt_b = (
            (h_ch >= 108) & (h_ch <= 129) &
            (s_band >= 22) & (v_ch >= 72) &
            (bmr_f >= 9.0) & (bmg_f >= 10.0) &
            (rel_bg >= 0.08) & (bmr_ridge_band >= 5.0) &
            not_glare_weak
        )
        weak_blue_b = (
            (
                (h_ch >= 102) & (h_ch <= 130) &
                (s_band >= 78) & (v_ch >= 76) &
                (bmr_f >= 46.0) & (bmg_f >= 26.0) &
                (rel_bg >= 0.17) & (bmr_ridge_band >= 12.0) &
                not_glare_weak
            )
            | weak_hazy_cobalt_b
        ).astype(np.uint8) * 255

        pure_blue_b = (
            (h_ch >= 104) & (h_ch <= 128) &
            (s_band >= 180) & (v_ch >= 95) &
            (bmr_f >= 82.0) & (bmg_f >= 52.0) & (r_f <= 48.0) &
            (bmr_ridge_band >= 18.0)
        )

        rel_guard = max(0, y_top_guard - y_proc_top)
        if rel_guard > 0:
            strong_blue_b[:rel_guard, :] = 0
            weak_blue_b[:rel_guard, :] = 0
            pure_blue_b[:rel_guard, :] = False

        thick_blue_b = (
            (h_ch >= 96) & (h_ch <= 132) &
            (s_band >= 82) & (v_ch >= 45) &
            (bmr_f >= 46.0) & (bmg_f >= 16.0)
        ).astype(np.uint8) * 255
        thick_mid_b = cv2.morphologyEx(thick_blue_b, cv2.MORPH_OPEN, self._k_thick)
        not_thick_b = cv2.bitwise_not(cv2.dilate(thick_mid_b, self._k_thick_dil))

        all_slots_band = all_slots_mask_h[y_proc_top:work_h, :]
        not_ev_band = not_ev_box_pad[y_proc_top:work_h, :]
        sharp_wire_outside_b = (
            (all_slots_band == 0) &
            (h_ch >= 104) & (h_ch <= 126) &
            (s_band >= 140) & (v_ch >= 85) &
            (bmg_f >= 50.0) & (bmr_ridge_band >= 24.0) &
            not_glare_strong
        ).astype(np.uint8) * 255
        sharp_wire_inside_b = (
            (all_slots_band == 255) &
            (h_ch >= 104) & (h_ch <= 126) &
            (s_band >= 160) & (v_ch >= 92) &
            (bmr_f >= 78.0) & (bmg_f >= 50.0) &
            (bmr_ridge_band >= 24.0) &
            not_glare_strong
        ).astype(np.uint8) * 255
        if rel_guard > 0:
            sharp_wire_outside_b[:rel_guard, :] = 0
            sharp_wire_inside_b[:rel_guard, :] = 0
        valid_zone_b = cv2.bitwise_and(
            cv2.bitwise_or(not_thick_b, cv2.bitwise_or(sharp_wire_outside_b, sharp_wire_inside_b)),
            not_ev_band
        )

        strong_thin_b = cv2.bitwise_and(strong_blue_b, valid_zone_b)
        weak_thin_b = cv2.bitwise_and(weak_blue_b, valid_zone_b)

        weak_small_b = cv2.morphologyEx(weak_thin_b, cv2.MORPH_CLOSE, self._k_bridge_small)
        n_wcc, w_lbl, w_st, _ = cv2.connectedComponentsWithStats(weak_small_b)
        if n_wcc > 1:
            keep_w = (w_st[:, cv2.CC_STAT_AREA] >= 8)
            keep_w[0] = False
            weak_closed_b = (keep_w[w_lbl].astype(np.uint8) * 255)
        else:
            weak_closed_b = np.zeros_like(weak_small_b)

        weak_grouped_b = cv2.morphologyEx(weak_closed_b, cv2.MORPH_CLOSE, self._k_bridge_gap)
        weak_grouped_b = cv2.bitwise_and(weak_grouped_b, not_ev_band)

        if y_proc_top == 0:
            gray_h = gray_band
            s_ch = s_band
            bmr_ridge = bmr_ridge_band
            strong_thin = strong_thin_b
            weak_closed = weak_closed_b
            weak_grouped = weak_grouped_b
            pure_blue_on_car_h = pure_blue_b
        else:
            gray_h = np.zeros((work_h, work_w), dtype=np.uint8)
            gray_h[y_proc_top:work_h, :] = gray_band
            s_ch = np.zeros((work_h, work_w), dtype=np.uint8)
            s_ch[y_proc_top:work_h, :] = s_band
            bmr_ridge = np.zeros((work_h, work_w), dtype=np.float32)
            bmr_ridge[y_proc_top:work_h, :] = bmr_ridge_band
            strong_thin = np.zeros((work_h, work_w), dtype=np.uint8)
            strong_thin[y_proc_top:work_h, :] = strong_thin_b
            weak_closed = np.zeros((work_h, work_w), dtype=np.uint8)
            weak_closed[y_proc_top:work_h, :] = weak_closed_b
            weak_grouped = np.zeros((work_h, work_w), dtype=np.uint8)
            weak_grouped[y_proc_top:work_h, :] = weak_grouped_b
            pure_blue_on_car_h = np.zeros((work_h, work_w), dtype=bool)
            pure_blue_on_car_h[y_proc_top:work_h, :] = pure_blue_b

        slot_names_ordered = list(slot_crop_boxes.keys())
        ai_patches = [frame[y1:y2, x1:x2] for x1, y1, x2, y2 in (slot_crop_boxes[n] for n in slot_names_ordered)]
        ai_probs_list = self.predict_cable_patches_batch(ai_patches)
        ai_probs = {name: prob for name, prob in zip(slot_names_ordered, ai_probs_list)}

        n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(weak_grouped)

        slot_cables: Dict[str, Dict[str, Any]] = {
            s_name: {
                "state": "NONE",
                "connected": False,
                "in_slot": False,
                "charger": None,
                "confidence": 0.0,
                "geo_connected": False,
                "ai_prob": float(ai_probs.get(s_name, 0.0)),
                "has_wire_near": False,
                "plug_point": None,
                "plug_bbox": None,
            }
            for s_name in slots_pts
        }
        connected_polylines: List[np.ndarray] = []
        in_slot_unplugged_polylines: List[np.ndarray] = []
        outside_unplugged_polylines: List[np.ndarray] = []
        unplugged_polylines: List[np.ndarray] = []
        plug_markers: List[Dict[str, Any]] = []
        exclusion_mask_h = np.zeros((work_h, work_w), dtype=np.uint8)
        components_meta: List[Dict[str, Any]] = []
        has_onnx = (self.session is not None or self.net_cv is not None)

        for i in range(1, n_cc):
            area_g = int(stats[i, cv2.CC_STAT_AREA])
            w_c = int(stats[i, cv2.CC_STAT_WIDTH])
            h_c = int(stats[i, cv2.CC_STAT_HEIGHT])
            span = max(w_c, h_c)
            if area_g < 22 or span < 26:
                continue

            comp_grouped = (labels == i)
            comp_wire = comp_grouped & (weak_closed == 255)
            wire_px = int(np.sum(comp_wire))
            strong_px = int(np.sum(comp_wire & (strong_thin == 255)))
            if wire_px < 20 or strong_px < 14:
                continue

            comp_u8 = (comp_wire.astype(np.uint8) * 255)
            cnts_w, _ = cv2.findContours(comp_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not cnts_w:
                continue
            total_peri = sum(cv2.arcLength(c, False) for c in cnts_w)
            if total_peri < 45.0:
                continue
            avg_thickness = (2.0 * wire_px) / (total_peri + 1e-5)
            if avg_thickness > 7.5:
                continue

            touched_chargers = []
            for ev_name, m_touch in ev_touch_masks.items():
                overlap_ev = int(np.sum(comp_wire & (m_touch == 255)))
                if overlap_ev >= 4:
                    touched_chargers.append((overlap_ev, ev_name))
            touched_chargers.sort(reverse=True)
            linked_charger = touched_chargers[0][1] if touched_chargers else None
            if linked_charger is None and ev_polys_h and span >= 36 and strong_px >= 28:
                outside_ev_px = int(np.sum(comp_wire & (all_slots_mask_h == 0)))
                if outside_ev_px >= 18:
                    ys_cw, xs_cw = np.where(comp_wire)
                    if xs_cw.size > 0:
                        best_ev_d = 26.0
                        best_ev_n = None
                        for ev_name, ep in ev_polys_h.items():
                            dmin_ev = min(
                                abs(float(cv2.pointPolygonTest(ep, (float(x_w), float(y_w)), True)))
                                for x_w, y_w in zip(xs_cw[::3], ys_cw[::3])
                            )
                            if dmin_ev <= best_ev_d:
                                best_ev_d = dmin_ev
                                best_ev_n = ev_name
                        linked_charger = best_ev_n

            comp_grouped_u8 = (comp_grouped.astype(np.uint8) * 255)
            ev_seed_m = ev_touch_masks.get(linked_charger) if linked_charger is not None else None

            branch_tips = (
                _find_ev_branch_tips(comp_grouped_u8, comp_u8, ev_seed_m, max_tips=4, min_sep_px=14.0)
                if (linked_charger is not None and ev_seed_m is not None)
                else []
            )
            if branch_tips:
                max_d_geo = max(1, max(bt[2] for bt in branch_tips))
                best_tip_score = -1e9
                free_tip, free_dir, plug_info = None, None, None
                for tip_b, vec_b, d_geo, _, _ in branch_tips:
                    cand_p = _extract_black_plug_at_tip(
                        tip_b, vec_b, gray_h, s_ch, self._k_plug_thin, self._k_plug_dil
                    )
                    ix_t = max(0, min(work_w - 1, int(round(tip_b[0]))))
                    iy_t = max(0, min(work_h - 1, int(round(tip_b[1]))))
                    tip_ridge = float(np.max(bmr_ridge[max(0, iy_t - 2):iy_t + 3, max(0, ix_t - 2):ix_t + 3]))
                    gun_sc = (
                        min(60.0, float(cand_p.get("gun_contrast", 0.0)) * 0.85)
                        + min(25.0, float(cand_p["dark_px"]) * 0.45)
                    ) if cand_p.get("has_black_gun", False) else 0.0
                    tip_sc = 35.0 * (float(d_geo) / float(max_d_geo)) + min(45.0, max(0.0, tip_ridge) * 0.9) + gun_sc
                    if tip_sc > best_tip_score:
                        best_tip_score = tip_sc
                        free_tip, free_dir, plug_info = tip_b, vec_b, cand_p
            else:
                ep_info = _find_wire_endpoints_and_tangents(comp_grouped_u8, comp_u8, ev_seed_mask=None)
                if ep_info is None:
                    continue
                end_a, dir_a, end_b, dir_b = ep_info
                cand_a = _extract_black_plug_at_tip(end_a, dir_a, gray_h, s_ch, self._k_plug_thin, self._k_plug_dil)
                cand_b = _extract_black_plug_at_tip(end_b, dir_b, gray_h, s_ch, self._k_plug_thin, self._k_plug_dil)

                def _score_loose_end(ep_xy, pinfo):
                    ex, ey = ep_xy
                    margin = min(ex, ey, work_w - 1 - ex, work_h - 1 - ey)
                    sc = 30.0 if margin >= 8.0 else -20.0
                    sc += min(30.0, float(pinfo["dark_px"]) * 2.0) + min(25.0, float(pinfo.get("gun_contrast", 0.0)) * 0.4)
                    pcx, pcy = pinfo["plug_center_h"]
                    if slot_polys_h:
                        best_sd = max(
                            float(cv2.pointPolygonTest(sp, (pcx, pcy), True))
                            for sp in slot_polys_h.values()
                        )
                        if best_sd >= -10.0:
                            sc += 25.0 + min(20.0, best_sd)
                    return sc

                if _score_loose_end(end_b, cand_b) >= _score_loose_end(end_a, cand_a):
                    free_tip, free_dir, plug_info = end_b, dir_b, cand_b
                else:
                    free_tip, free_dir, plug_info = end_a, dir_a, cand_a

            plug_mask_h = plug_info["plug_mask_h"]
            plug_cx_h, plug_cy_h = plug_info["plug_center_h"]
            pbx1_h, pby1_h, pbx2_h, pby2_h = plug_info["plug_bbox_h"]

            plug_pt_1080 = [int(round(plug_cx_h * inv_sx)), int(round(plug_cy_h * inv_sy))]
            bw_o = max(36, min(84, int(round((pbx2_h - pbx1_h) * inv_sx)) + 14))
            bh_o = max(36, min(64, int(round((pby2_h - pby1_h) * inv_sy)) + 14))
            plug_bbox_1080 = [
                max(0, plug_pt_1080[0] - bw_o // 2),
                max(0, plug_pt_1080[1] - bh_o // 2),
                min(w_orig - 1, plug_pt_1080[0] + bw_o // 2),
                min(h_orig - 1, plug_pt_1080[1] + bh_o // 2),
            ]

            best_slot = None
            best_slot_key = (-1, -1e9)
            for s_name, s_poly in slot_polys_h.items():
                ov_plug = int(np.sum((plug_mask_h == 255) & (slot_masks_h[s_name] == 255)))
                sd_poly = float(cv2.pointPolygonTest(s_poly, (plug_cx_h, plug_cy_h), True))
                if ov_plug >= 5 or sd_poly >= -10.0:
                    cand_key = (ov_plug, sd_poly)
                    if cand_key > best_slot_key:
                        best_slot_key = cand_key
                        best_slot = s_name

            has_black_gun_pre = bool(plug_info.get("has_black_gun", False))
            outside_slot_px = int(np.sum(comp_wire & (all_slots_mask_h == 0)))
            if linked_charger is None and outside_slot_px < 20 and not (has_black_gun_pre and best_slot is not None):
                continue
            if linked_charger is None and best_slot is None:
                continue

            if (linked_charger is not None or outside_slot_px >= 25 or has_black_gun_pre) and (
                int(np.sum(comp_wire & (all_slots_mask_h == 255))) > 0 or best_slot is not None
            ):
                exclusion_mask_h[comp_wire] = 255
                exclusion_mask_h[plug_mask_h == 255] = 255
                if has_black_gun_pre:
                    eh_h, ew_h = exclusion_mask_h.shape[:2]
                    ex1 = max(0, int(pbx1_h) - 2)
                    ey1 = max(0, int(pby1_h) - 2)
                    ex2 = min(ew_h, int(pbx2_h) + 3)
                    ey2 = min(eh_h, int(pby2_h) + 3)
                    if ex2 > ex1 and ey2 > ey1:
                        exclusion_mask_h[ey1:ey2, ex1:ex2] = 255

            centerlines = _extract_single_line_polylines(comp_u8, inv_sx, inv_sy, min_pts=14)

            is_comp_connected = False
            is_comp_in_slot = False
            comp_slot_entries = []

            if best_slot is not None:
                s_name = best_slot
                is_comp_in_slot = True
                slot_cables[s_name]["has_wire_near"] = True
                slot_cables[s_name]["in_slot"] = True
                if slot_cables[s_name]["state"] == "NONE":
                    slot_cables[s_name]["state"] = "IN_SLOT_UNPLUGGED"
                    slot_cables[s_name]["charger"] = linked_charger
                    slot_cables[s_name]["plug_point"] = plug_pt_1080
                    slot_cables[s_name]["plug_bbox"] = plug_bbox_1080

                ai_p = float(ai_probs.get(s_name, 0.5))
                ov_slot_wire = int(np.sum(comp_wire & (slot_touch_masks[s_name] == 255)))
                ov_slot_plug = int(np.sum((plug_mask_h == 255) & (slot_touch_masks[s_name] == 255)))
                geo_linked = (
                    linked_charger is not None
                    and span >= 28
                    and strong_px >= 24
                    and (ov_slot_wire >= 4 or ov_slot_plug >= 5)
                )
                if linked_charger is not None:
                    if has_onnx:
                        confirmed = (geo_linked and ai_p >= 0.62)
                    else:
                        confirmed = (span >= 70 and strong_px >= 80 and (ov_slot_wire >= 4 or ov_slot_plug >= 5))
                else:
                    confirmed = False

                comp_slot_entries.append({
                    "slot_name": s_name,
                    "overlap_slot": max(ov_slot_wire, ov_slot_plug),
                    "tip_pt": plug_pt_1080,
                    "plug_bbox": plug_bbox_1080,
                    "wire_and_plug_h": plug_mask_h,
                    "ai_prob": ai_p,
                    "geo_linked": geo_linked,
                    "pre_confirmed": confirmed,
                })

                if confirmed:
                    is_comp_connected = True
                    conf = min(0.99, max(0.75, 0.45 + 0.55 * ai_p))
                    if conf > slot_cables[s_name]["confidence"]:
                        slot_cables[s_name].update({
                            "state": "CONNECTED",
                            "connected": True,
                            "in_slot": True,
                            "charger": linked_charger,
                            "confidence": float(conf),
                            "geo_connected": True,
                            "ai_prob": ai_p,
                            "plug_point": plug_pt_1080,
                            "plug_bbox": plug_bbox_1080,
                        })

            marker_state = "CONNECTED" if is_comp_connected else ("IN_SLOT_UNPLUGGED" if is_comp_in_slot else "OUTSIDE")
            has_black_gun = bool(plug_info.get("has_black_gun", False))
            if is_comp_in_slot or has_black_gun:
                plug_markers.append({
                    "state": marker_state,
                    "slot": best_slot,
                    "charger": linked_charger,
                    "plug_point": plug_pt_1080,
                    "plug_bbox": plug_bbox_1080,
                    "has_black_gun": has_black_gun,
                    "ai_prob": float(ai_probs.get(best_slot, 0.0)) if best_slot else 0.0,
                })

            components_meta.append({
                "linked_charger": linked_charger,
                "span": span,
                "strong_px": strong_px,
                "polylines": centerlines,
                "comp_u8": comp_u8,
                "plug_point": plug_pt_1080,
                "plug_bbox": plug_bbox_1080,
                "has_black_gun": has_black_gun,
                "target_slot": best_slot,
                "slot_entries": comp_slot_entries,
            })
            if is_comp_connected:
                connected_polylines.extend(centerlines)
            elif is_comp_in_slot:
                in_slot_unplugged_polylines.extend(centerlines)
                unplugged_polylines.extend(centerlines)
            else:
                outside_unplugged_polylines.extend(centerlines)
                unplugged_polylines.extend(centerlines)

        ev_linked_comps = [c for c in components_meta if c.get("linked_charger") is not None and c.get("comp_u8") is not None]
        if ev_linked_comps:
            for ci in components_meta:
                if ci.get("linked_charger") is not None or ci.get("target_slot") is None or ci.get("comp_u8") is None:
                    continue
                if ci.get("span", 0) < 28 or ci.get("strong_px", 0) < 24:
                    continue
                yi, xi = np.where(ci["comp_u8"] == 255)
                if xi.size == 0:
                    continue
                pi = np.column_stack([xi[::2], yi[::2]]).astype(np.float32)
                best_d = 24.0
                best_chg = None
                for cj in ev_linked_comps:
                    yj, xj = np.where(cj["comp_u8"] == 255)
                    if xj.size == 0:
                        continue
                    pj = np.column_stack([xj[::2], yj[::2]]).astype(np.float32)
                    dmin = float(np.min(np.hypot(pi[:, None, 0] - pj[None, :, 0], pi[:, None, 1] - pj[None, :, 1])))
                    if dmin <= best_d:
                        best_d = dmin
                        best_chg = cj["linked_charger"]
                if best_chg is not None:
                    ci["linked_charger"] = best_chg
                    for ent in ci.get("slot_entries", []):
                        if ent.get("overlap_slot", 0) >= 4:
                            ent["geo_linked"] = True
                    ts_i = ci["target_slot"]
                    if ts_i in slot_cables and slot_cables[ts_i].get("charger") is None:
                        slot_cables[ts_i]["charger"] = best_chg
                    for mk in plug_markers:
                        if mk.get("slot") == ts_i and mk.get("charger") is None:
                            mk["charger"] = best_chg

        if np.any(exclusion_mask_h):
            exclusion_mask_h = cv2.dilate(exclusion_mask_h, self._k_excl_dil)
            exclusion_mask_full = cv2.resize(exclusion_mask_h, (w_orig, h_orig), interpolation=cv2.INTER_NEAREST)
        else:
            exclusion_mask_full = None

        return {
            "slot_cables": slot_cables,
            "plug_markers": plug_markers,
            "connected_polylines": connected_polylines,
            "in_slot_unplugged_polylines": in_slot_unplugged_polylines,
            "outside_unplugged_polylines": outside_unplugged_polylines,
            "unplugged_polylines": unplugged_polylines,
            "connected_contours": connected_polylines,
            "in_slot_unplugged_contours": in_slot_unplugged_polylines,
            "outside_unplugged_contours": outside_unplugged_polylines,
            "unplugged_contours": unplugged_polylines,
            "exclusion_mask": exclusion_mask_full,
            "has_any_cable": bool(plug_markers or connected_polylines or unplugged_polylines),
            "_components_meta": components_meta,
            "_slots_pts": slots_pts,
            "_pure_blue_on_car_h": pure_blue_on_car_h,
            "_wire_mask_h": weak_closed,
            "_frame_shape": (h_orig, w_orig),
        }

    def reset_port_anchors(self) -> None:
        """Xóa bộ nhớ neo vị trí CỔNG SẠC của các xe (gọi khi mở khóa căn chỉnh hoặc ngắt camera)."""
        self._port_anchors.clear()

    def _build_port_mask_h(self, port_bbox: List[int], w_orig: int, h_orig: int) -> np.ndarray:
        work_w, work_h = self._work_w, self._work_h
        sx = work_w / float(w_orig)
        sy = work_h / float(h_orig)
        port_mask_h = np.zeros((work_h, work_w), dtype=np.uint8)
        hx1 = max(0, min(work_w - 1, int(round(port_bbox[0] * sx))))
        hy1 = max(0, min(work_h - 1, int(round(port_bbox[1] * sy))))
        hx2 = max(hx1 + 1, min(work_w, int(round(port_bbox[2] * sx))))
        hy2 = max(hy1 + 1, min(work_h, int(round(port_bbox[3] * sy))))
        cv2.rectangle(port_mask_h, (hx1, hy1), (hx2, hy2), 255, -1)
        return port_mask_h

    def verify_car_connections(
        self,
        cable_res: Dict[str, Any],
        car_res: Dict[str, Dict[str, Any]],
        frame: Optional[np.ndarray] = None
    ) -> Dict[str, Any]:
        """Xác minh đồng thời (CHỈ THỰC THI CHO CÁC Ô XE ĐÃ ĐỖ ĐÚNG VỊ TRÍ - ALIGNED)."""
        h_orig, w_orig = cable_res.get("_frame_shape", (1080, 1920))
        work_w, work_h = self._work_w, self._work_h
        sx = work_w / float(w_orig)
        sy = work_h / float(h_orig)
        has_onnx = (self.session is not None or self.net_cv is not None)

        aligned_slots = {
            s_name for s_name, cr in car_res.items()
            if cr.get("occupied", False) and cr.get("alignment", "NONE") == "ALIGNED"
        }

        for s_old in list(self._port_anchors.keys()):
            if s_old not in aligned_slots:
                cr_old = car_res.get(s_old, {})
                if not cr_old.get("occupied", False):
                    self._port_anchors.pop(s_old, None)
                else:
                    anc_old = self._port_anchors[s_old]
                    anc_old["miss_frames"] = int(anc_old.get("miss_frames", 0)) + 1
                    if anc_old["miss_frames"] > 60:
                        self._port_anchors.pop(s_old, None)
            else:
                self._port_anchors[s_old]["miss_frames"] = 0

        slot_cables = cable_res["slot_cables"]
        for s_name, sc in slot_cables.items():
            sc["connected"] = False
            sc["geo_connected"] = False
            sc["plug_touches_car"] = False
            sc["confidence"] = 0.0
            sc["in_slot"] = False
            sc["state"] = "NONE"
            sc["charger"] = None
            sc["plug_point"] = None
            sc["plug_bbox"] = None
            if s_name not in aligned_slots:
                sc["ai_prob"] = 0.0
                sc["port_point"] = None
                sc["port_bbox"] = None

        if not aligned_slots:
            cable_res["plug_markers"] = []
            cable_res["port_markers"] = []
            cable_res["connected_polylines"] = []
            cable_res["in_slot_unplugged_polylines"] = []
            cable_res["outside_unplugged_polylines"] = []
            cable_res["unplugged_polylines"] = []
            cable_res["connected_contours"] = []
            cable_res["in_slot_unplugged_contours"] = []
            cable_res["outside_unplugged_contours"] = []
            cable_res["unplugged_contours"] = []
            return cable_res

        car_masks_h: Dict[str, np.ndarray] = {}
        car_bboxes: Dict[str, Tuple[int, int, int, int]] = {}
        car_ports: Dict[str, Dict[str, Any]] = {}
        all_cars_mask_h = np.zeros((work_h, work_w), dtype=np.uint8)
        for s_name, cr in car_res.items():
            if cr.get("occupied", False) and cr.get("contour") is not None:
                cnt_orig = cr.get("full_contour") if cr.get("full_contour") is not None else cr["contour"]
                c_scaled = np.round(cnt_orig.astype(np.float32) * [sx, sy]).astype(np.int32)
                m_car = np.zeros((work_h, work_w), dtype=np.uint8)
                cv2.drawContours(m_car, [c_scaled], -1, 255, -1)
                all_cars_mask_h = cv2.bitwise_or(all_cars_mask_h, m_car)
                if s_name in aligned_slots:
                    bx, by, bw, bh = cv2.boundingRect(cnt_orig)
                    car_bboxes[s_name] = (bx, by, bw, bh)
                    car_masks_h[s_name] = m_car

        all_cars_rect_h = np.zeros((work_h, work_w), dtype=np.uint8)
        for s_name, cr in car_res.items():
            if cr.get("occupied", False) and cr.get("contour") is not None:
                c_sc = np.round(cr["contour"].astype(np.float32) * [sx, sy]).astype(np.int32)
                if len(c_sc) >= 3:
                    r_box = cv2.boxPoints(cv2.minAreaRect(c_sc)).astype(np.int32)
                    cv2.fillPoly(all_cars_rect_h, [r_box], 255)
        all_cars_dil_h = cv2.dilate(
            cv2.bitwise_or(all_cars_mask_h, all_cars_rect_h),
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
        )
        has_any_car_mask = bool(np.any(all_cars_dil_h))
        valid_components: List[Dict[str, Any]] = []
        for comp in cable_res.get("_components_meta", []):
            cu8 = comp.get("comp_u8")
            if comp.get("linked_charger") is None and has_any_car_mask and cu8 is not None:
                tot_px = int(np.sum(cu8 == 255))
                if tot_px > 0:
                    on_car_px = int(np.sum((cu8 == 255) & (all_cars_dil_h == 255)))
                    off_car_px = tot_px - on_car_px
                    if (on_car_px / float(tot_px)) >= 0.55 or off_car_px < 24:
                        continue
            valid_components.append(comp)
        cable_res["_components_meta"] = valid_components

        valid_wire_mask_h = np.zeros((work_h, work_w), dtype=np.uint8)
        slot_plug_hints: Dict[str, List[int]] = {}
        slot_hint_linked: Dict[str, bool] = {}
        for comp in valid_components:
            cu8 = comp.get("comp_u8")
            if cu8 is not None:
                valid_wire_mask_h = cv2.bitwise_or(valid_wire_mask_h, cu8)
            ts = comp.get("target_slot")
            pt = comp.get("plug_point")
            is_ev = (comp.get("linked_charger") is not None)
            if ts in aligned_slots:
                slot_cables[ts]["in_slot"] = True
                slot_cables[ts]["state"] = "IN_SLOT_UNPLUGGED"
                if pt is not None and (ts not in slot_plug_hints or (is_ev and not slot_hint_linked.get(ts, False))):
                    slot_plug_hints[ts] = pt
                    slot_hint_linked[ts] = is_ev

        slots_pts_map = cable_res.get("_slots_pts", {})
        for s_name in aligned_slots:
            cr = car_res[s_name]
            if cr.get("contour") is not None and s_name in car_bboxes:
                cnt_orig = cr.get("full_contour") if cr.get("full_contour") is not None else cr["contour"]
                bx, by, bw, bh = cv2.boundingRect(cnt_orig)
                m_car = car_masks_h[s_name]

                if frame is not None:
                    cx_c = float(bx + 0.5 * bw)
                    cy_c = float(by + 0.5 * bh)
                    car_roi = frame[max(0, by):min(h_orig, by + bh), max(0, bx):min(w_orig, bx + bw)]
                    car_mean_bgr = np.mean(car_roi.reshape(-1, 3), axis=0).astype(np.float32) if car_roi.size > 0 else np.zeros(3, dtype=np.float32)

                    wire_on_car_px = int(np.sum((valid_wire_mask_h == 255) & (m_car == 255)))
                    slot_has_wire = bool(slot_cables.get(s_name, {}).get("in_slot", False)) or (wire_on_car_px >= 10)

                    p_new = _detect_car_charging_port(
                        frame,
                        cnt_orig,
                        work_w,
                        work_h,
                        hint_plug_pt=slot_plug_hints.get(s_name),
                        slot_pts=slots_pts_map.get(s_name),
                    )

                    anc = self._port_anchors.get(s_name)
                    anc_valid = False
                    if anc is not None:
                        acx, acy = anc["centroid"]
                        abx, aby, abw, abh = anc["bbox"]
                        c_shift = float(np.hypot(cx_c - acx, cy_c - acy))
                        w_rat = float(bw) / max(1.0, float(abw))
                        h_rat = float(bh) / max(1.0, float(abh))
                        bgr_diff = float(np.linalg.norm(car_mean_bgr - anc["mean_bgr"]))
                        ix1 = max(bx, abx)
                        iy1 = max(by, aby)
                        ix2 = min(bx + bw, abx + abw)
                        iy2 = min(by + bh, aby + abh)
                        inter_a = float(max(0, ix2 - ix1) * max(0, iy2 - iy1))
                        min_a = float(max(1, min(bw * bh, abw * abh)))
                        overlap_min = inter_a / min_a
                        if anc.get("clean", False) and slot_has_wire:
                            if (overlap_min >= 0.45 or c_shift <= 55.0) and bgr_diff <= 72.0:
                                anc_valid = True
                        elif c_shift <= 24.0 and (0.76 <= w_rat <= 1.30) and (0.76 <= h_rat <= 1.30) and bgr_diff <= 48.0:
                            anc_valid = True
                        if not anc_valid:
                            self._port_anchors.pop(s_name, None)
                            anc = None

                    p_chosen = None
                    if anc_valid and anc is not None:
                        if anc.get("clean", False) and slot_has_wire:
                            dx_c, dy_c = 0.0, 0.0
                        else:
                            dx_c = cx_c - anc["centroid"][0]
                            dy_c = cy_c - anc["centroid"][1]
                        anc_pt = [
                            int(round(anc["port_point"][0] + dx_c)),
                            int(round(anc["port_point"][1] + dy_c)),
                        ]
                        ab = anc["port_bbox"]
                        anc_bbox = [
                            max(0, int(round(ab[0] + dx_c))),
                            max(0, int(round(ab[1] + dy_c))),
                            min(w_orig - 1, int(round(ab[2] + dx_c))),
                            min(h_orig - 1, int(round(ab[3] + dy_c))),
                        ]

                        use_anchor = False
                        if p_new is None:
                            use_anchor = True
                        elif anc.get("clean", False) and slot_has_wire:
                            use_anchor = True
                        else:
                            jump_dist = float(np.hypot(p_new["port_point"][0] - anc_pt[0], p_new["port_point"][1] - anc_pt[1]))
                            flipped_end = (p_new.get("band") != anc.get("band"))
                            if flipped_end or jump_dist > 36.0:
                                anc["jump_streak"] = int(anc.get("jump_streak", 0)) + 1
                                if anc.get("clean", False) or slot_has_wire or anc["jump_streak"] < 4:
                                    use_anchor = True
                            else:
                                anc["jump_streak"] = 0
                                alpha = 0.18 if not slot_has_wire else 0.08
                                sm_pt = [
                                    int(round((1.0 - alpha) * anc_pt[0] + alpha * p_new["port_point"][0])),
                                    int(round((1.0 - alpha) * anc_pt[1] + alpha * p_new["port_point"][1])),
                                ]
                                nb = p_new["port_bbox"]
                                sm_bbox = [
                                    max(0, int(round((1.0 - alpha) * anc_bbox[0] + alpha * nb[0]))),
                                    max(0, int(round((1.0 - alpha) * anc_bbox[1] + alpha * nb[1]))),
                                    min(w_orig - 1, int(round((1.0 - alpha) * anc_bbox[2] + alpha * nb[2]))),
                                    min(h_orig - 1, int(round((1.0 - alpha) * anc_bbox[3] + alpha * nb[3]))),
                                ]
                                sm_poly = p_new.get("port_poly")
                                if sm_poly is not None and anc.get("port_poly") is not None and len(sm_poly) == 4 and len(anc["port_poly"]) == 4:
                                    ap = np.asarray(anc["port_poly"], dtype=np.float32) + np.array([dx_c, dy_c], dtype=np.float32)
                                    np_p = np.asarray(sm_poly, dtype=np.float32)
                                    sm_poly = np.round((1.0 - alpha) * ap + alpha * np_p).astype(int).tolist()
                                sm_pin = p_new.get("pin_tip") or anc.get("pin_tip")
                                sm_body_bbox = p_new.get("port_body_bbox") or sm_bbox
                                p_chosen = {
                                    "port_point": sm_pt,
                                    "port_bbox": sm_bbox,
                                    "port_body_bbox": sm_body_bbox,
                                    "port_poly": sm_poly,
                                    "pin_tip": sm_pin,
                                    "port_mask_h": self._build_port_mask_h(sm_body_bbox, w_orig, h_orig),
                                    "score": p_new.get("score", anc.get("score", 15.0)),
                                    "dark_ratio": p_new.get("dark_ratio", 0.5),
                                    "band": p_new.get("band", anc.get("band")),
                                }
                                anc["port_point"] = list(sm_pt)
                                anc["port_bbox"] = list(sm_bbox)
                                anc["port_body_bbox"] = list(sm_body_bbox)
                                anc["port_poly"] = sm_poly
                                anc["pin_tip"] = sm_pin
                                anc["centroid"] = (cx_c, cy_c)
                                anc["bbox"] = (bx, by, bw, bh)
                                if not slot_has_wire:
                                    anc["clean"] = True
                                    anc["mean_bgr"] = 0.7 * anc["mean_bgr"] + 0.3 * car_mean_bgr

                        if use_anchor:
                            anc_poly = anc.get("port_poly")
                            if anc_poly is not None and len(anc_poly) == 4:
                                anc_poly = [[int(round(p[0] + dx_c)), int(round(p[1] + dy_c))] for p in anc_poly]
                            anc_pin = anc.get("pin_tip")
                            if anc_pin is not None and len(anc_pin) == 2:
                                anc_pin = [int(round(anc_pin[0] + dx_c)), int(round(anc_pin[1] + dy_c))]
                            abb = anc.get("port_body_bbox") or anc["port_bbox"]
                            anc_body_bbox = [
                                max(0, int(round(abb[0] + dx_c))),
                                max(0, int(round(abb[1] + dy_c))),
                                min(w_orig - 1, int(round(abb[2] + dx_c))),
                                min(h_orig - 1, int(round(abb[3] + dy_c))),
                            ]
                            p_chosen = {
                                "port_point": anc_pt,
                                "port_bbox": anc_bbox,
                                "port_body_bbox": anc_body_bbox,
                                "port_poly": anc_poly,
                                "pin_tip": anc_pin,
                                "port_mask_h": self._build_port_mask_h(anc_body_bbox, w_orig, h_orig),
                                "score": anc.get("score", 15.0),
                                "dark_ratio": 0.5,
                                "band": anc.get("band"),
                                "anchored": True,
                            }
                        elif p_chosen is None and p_new is not None:
                            p_chosen = p_new
                            self._port_anchors[s_name] = {
                                "centroid": (cx_c, cy_c),
                                "bbox": (bx, by, bw, bh),
                                "mean_bgr": car_mean_bgr,
                                "port_point": list(p_new["port_point"]),
                                "port_bbox": list(p_new["port_bbox"]),
                                "port_body_bbox": list(p_new.get("port_body_bbox") or p_new["port_bbox"]),
                                "port_poly": p_new.get("port_poly"),
                                "pin_tip": p_new.get("pin_tip"),
                                "band": p_new.get("band"),
                                "score": p_new.get("score", 15.0),
                                "clean": not slot_has_wire,
                            }
                    elif p_new is not None:
                        p_chosen = p_new
                        self._port_anchors[s_name] = {
                            "centroid": (cx_c, cy_c),
                            "bbox": (bx, by, bw, bh),
                            "mean_bgr": car_mean_bgr,
                            "port_point": list(p_new["port_point"]),
                            "port_bbox": list(p_new["port_bbox"]),
                            "port_body_bbox": list(p_new.get("port_body_bbox") or p_new["port_bbox"]),
                            "port_poly": p_new.get("port_poly"),
                            "pin_tip": p_new.get("pin_tip"),
                            "band": p_new.get("band"),
                            "score": p_new.get("score", 15.0),
                            "clean": not slot_has_wire,
                        }

                    if p_chosen is not None:
                        car_ports[s_name] = p_chosen

        zoom_ai_probs: Dict[str, float] = {}
        if frame is not None and has_onnx and car_bboxes:
            zoom_names = []
            zoom_patches = []
            for s_name, sc in cable_res["slot_cables"].items():
                if s_name in aligned_slots and sc.get("in_slot", False) and s_name in car_bboxes:
                    bx, by, bw, bh = car_bboxes[s_name]
                    side = max(bw, bh)
                    cx = bx + bw // 2
                    cy = by + bh // 2
                    half = int(side * 0.72)
                    x1 = max(0, cx - half)
                    y1 = max(0, cy - half)
                    x2 = min(w_orig, cx + half)
                    y2 = min(h_orig, cy + half)
                    zoom_names.append(s_name)
                    zoom_patches.append(frame[y1:y2, x1:x2])
            if zoom_patches:
                probs_z = self.predict_cable_patches_batch(zoom_patches)
                zoom_ai_probs = {n: p for n, p in zip(zoom_names, probs_z)}

        connected_polylines: List[np.ndarray] = []
        in_slot_unplugged_polylines: List[np.ndarray] = []
        outside_unplugged_polylines: List[np.ndarray] = []
        unplugged_polylines: List[np.ndarray] = []
        plug_markers: List[Dict[str, Any]] = []

        all_cars_inner_h = np.zeros((work_h, work_w), dtype=np.uint8)
        for m_car in car_masks_h.values():
            all_cars_inner_h = cv2.bitwise_or(all_cars_inner_h, cv2.erode(m_car, self._k_car_erode))
        has_car_inner = bool(np.any(all_cars_inner_h))
        pure_blue_on_car_h = cable_res.get("_pure_blue_on_car_h")
        inv_sx = w_orig / float(work_w)
        inv_sy = h_orig / float(work_h)

        for comp in cable_res.get("_components_meta", []):
            linked_charger = comp["linked_charger"]
            polylines = comp["polylines"]
            raw_slot_entries = comp["slot_entries"]
            comp_plug_pt = comp.get("plug_point")
            comp_plug_bbox = comp.get("plug_bbox")
            comp_target_slot = comp.get("target_slot")

            if comp_target_slot is not None and comp_target_slot not in aligned_slots:
                continue

            slot_entries = [ent for ent in raw_slot_entries if ent["slot_name"] in aligned_slots]

            comp_u8 = comp.get("comp_u8")
            if has_car_inner and comp_u8 is not None and pure_blue_on_car_h is not None:
                glare_on_car = (comp_u8 == 255) & (all_cars_inner_h == 255) & (~pure_blue_on_car_h)
                if int(np.sum(glare_on_car)) >= 6:
                    cleaned_u8 = comp_u8.copy()
                    cleaned_u8[glare_on_car] = 0
                    polylines = _extract_single_line_polylines(cleaned_u8, inv_sx, inv_sy, min_pts=16)
                    comp["polylines"] = polylines

            comp_connected = False
            comp_in_slot = bool(slot_entries)
            comp_ai_eff = 0.0
            comp_pin_visible = False

            for ent in slot_entries:
                s_name = ent["slot_name"]
                wp_mask = ent["wire_and_plug_h"]
                ai_slot = ent["ai_prob"]
                if s_name in zoom_ai_probs:
                    ai_zoom = zoom_ai_probs[s_name]
                    ai_eff = 0.25 * ai_slot + 0.75 * ai_zoom
                else:
                    ai_eff = ai_slot
                comp_ai_eff = float(ai_eff)
                geo_linked = ent["geo_linked"]
                tip_pt = ent["tip_pt"]
                plug_bbox = ent.get("plug_bbox", comp_plug_bbox)

                car_m = car_masks_h.get(s_name)
                touches_car = False
                if car_m is not None:
                    wp_dil = cv2.dilate(wp_mask, self._k_car_contact)
                    contact_px = int(np.sum((wp_dil == 255) & (car_m == 255)))
                    touches_car = (contact_px >= 4)

                port_info = car_ports.get(s_name)
                port_overlap = False
                if port_info is not None:
                    port_m_dil = cv2.dilate(port_info["port_mask_h"], self._k_car_contact)
                    gun_m_dil = cv2.dilate(wp_mask, self._k_car_contact)
                    port_overlap = int(np.sum((port_m_dil == 255) & (gun_m_dil == 255))) > 0

                pin_info = _inspect_metal_pin_and_mating(
                    frame=frame,
                    plug_pt=tip_pt,
                    plug_bbox=plug_bbox,
                    port_info=port_info,
                    car_bbox=car_bboxes.get(s_name, (0, 0, 120, 180)),
                    port_overlap=port_overlap,
                )
                near_port = bool(pin_info["near_port"])
                pin_visible = bool(pin_info["pin_visible"])
                pin_disappeared = bool(pin_info["pin_disappeared"])
                inline_mated = bool(pin_info.get("inline_mated", False))
                box_gap = float(pin_info.get("box_gap", 999.0))
                comp_pin_visible = comp_pin_visible or pin_visible

                if not touches_car and port_info is not None and pin_disappeared and (port_overlap or inline_mated):
                    touches_car = True

                physical_port_mated = (
                    (port_info is not None)
                    and (port_overlap or box_gap <= 14.0 or (touches_car and inline_mated))
                    and pin_disappeared
                )

                ai_mated_ok = ((ai_eff >= 0.62) or physical_port_mated) if has_onnx else True
                slot_cables[s_name]["in_slot"] = True
                slot_cables[s_name]["ai_prob"] = float(max(ai_eff, 0.85) if physical_port_mated else ai_eff)
                slot_cables[s_name]["pin_visible"] = pin_visible
                slot_cables[s_name]["pin_disappeared"] = pin_disappeared

                if linked_charger is not None and geo_linked and touches_car and near_port and pin_disappeared and ai_mated_ok:
                    comp_connected = True
                    eff_score = max(ai_eff, 0.85) if physical_port_mated else ai_eff
                    conf = min(0.99, max(0.75, 0.40 + 0.60 * eff_score))
                    if conf > slot_cables[s_name]["confidence"]:
                        slot_cables[s_name].update({
                            "state": "CONNECTED",
                            "connected": True,
                            "in_slot": True,
                            "plug_touches_car": True,
                            "pin_visible": False,
                            "pin_disappeared": True,
                            "charger": linked_charger,
                            "confidence": float(conf),
                            "geo_connected": True,
                            "ai_prob": float(eff_score),
                            "plug_point": tip_pt,
                            "plug_bbox": plug_bbox,
                        })
                elif slot_cables[s_name]["state"] != "CONNECTED":
                    slot_cables[s_name].update({
                        "state": "IN_SLOT_UNPLUGGED",
                        "connected": False,
                        "in_slot": True,
                        "plug_touches_car": touches_car,
                        "pin_visible": pin_visible,
                        "pin_disappeared": pin_disappeared,
                        "charger": linked_charger,
                        "ai_prob": float(ai_eff),
                        "plug_point": tip_pt,
                        "plug_bbox": plug_bbox,
                    })

            m_state = "CONNECTED" if comp_connected else ("IN_SLOT_UNPLUGGED" if comp_in_slot else "OUTSIDE")
            comp_has_gun = bool(comp.get("has_black_gun", False))
            if comp_plug_pt is not None and comp_in_slot:
                plug_markers.append({
                    "state": m_state,
                    "slot": comp_target_slot,
                    "charger": linked_charger,
                    "plug_point": comp_plug_pt,
                    "plug_bbox": comp_plug_bbox,
                    "has_black_gun": comp_has_gun,
                    "pin_visible": comp_pin_visible,
                    "ai_prob": comp_ai_eff,
                })

            if comp_connected:
                connected_polylines.extend(polylines)
            elif comp_in_slot:
                in_slot_unplugged_polylines.extend(polylines)
                unplugged_polylines.extend(polylines)
            else:
                outside_unplugged_polylines.extend(polylines)
                unplugged_polylines.extend(polylines)

        active_chargers = [
            c["linked_charger"] for c in cable_res.get("_components_meta", [])
            if c.get("linked_charger") is not None
        ]
        if frame is not None and active_chargers:
            for s_name in aligned_slots:
                sc = slot_cables.get(s_name)
                p_info = car_ports.get(s_name)
                if sc is None or p_info is None or sc.get("connected", False) or not sc.get("in_slot", False):
                    continue
                has_mated_marker = False
                has_detached_gun = False
                for mk in plug_markers:
                    if mk.get("slot") == s_name and mk.get("plug_point") is not None:
                        d_gp = float(np.hypot(
                            mk["plug_point"][0] - p_info["port_point"][0],
                            mk["plug_point"][1] - p_info["port_point"][1],
                        ))
                        if d_gp <= 45.0 and not mk.get("pin_visible", False):
                            has_mated_marker = True
                        elif mk.get("has_black_gun", False) and d_gp > 45.0:
                            has_detached_gun = True
                if has_detached_gun and not has_mated_marker:
                    continue
                ai_cur = float(sc.get("ai_prob", 0.0))
                if has_onnx and ai_cur < 0.75:
                    continue

                px_p, py_p = int(p_info["port_point"][0]), int(p_info["port_point"][1])
                rad_p = max(36, int(round(0.28 * max(car_bboxes.get(s_name, (0, 0, 120, 180))[2:]))))
                rx1 = max(0, px_p - rad_p)
                ry1 = max(0, py_p - rad_p)
                rx2 = min(w_orig, px_p + rad_p)
                ry2 = min(h_orig, py_p + rad_p)
                if rx2 <= rx1 + 10 or ry2 <= ry1 + 10:
                    continue
                patch_p = frame[ry1:ry2, rx1:rx2]
                hsv_p = cv2.cvtColor(patch_p, cv2.COLOR_BGR2HSV)
                b_p = patch_p[:, :, 0].astype(np.int16)
                g_p = patch_p[:, :, 1].astype(np.int16)
                r_p = patch_p[:, :, 2].astype(np.int16)
                blue_near_port = (
                    (hsv_p[:, :, 0] >= 100) & (hsv_p[:, :, 0] <= 132) &
                    (hsv_p[:, :, 1] >= 110) & (hsv_p[:, :, 2] >= 45) &
                    ((b_p - r_p) >= 65) & ((b_p - g_p) >= 24)
                )
                ys_bp, xs_bp = np.where(blue_near_port)
                if xs_bp.size < 18:
                    continue

                gx_bp = xs_bp.astype(np.float32) + float(rx1)
                gy_bp = ys_bp.astype(np.float32) + float(ry1)
                dists_bp = np.hypot(gx_bp - float(px_p), gy_bp - float(py_p))
                idx_near = int(np.argmin(dists_bp))
                d_min_bp = float(dists_bp[idx_near])
                if d_min_bp > max(38.0, 0.75 * rad_p):
                    continue

                cand_plug_pt = [int(round(0.45 * gx_bp[idx_near] + 0.55 * px_p)), int(round(0.45 * gy_bp[idx_near] + 0.55 * py_p))]
                cand_plug_bbox = [
                    max(0, cand_plug_pt[0] - 24),
                    max(0, cand_plug_pt[1] - 18),
                    min(w_orig - 1, cand_plug_pt[0] + 24),
                    min(h_orig - 1, cand_plug_pt[1] + 18),
                ]
                pin_chk = _inspect_metal_pin_and_mating(
                    frame=frame,
                    plug_pt=cand_plug_pt,
                    plug_bbox=cand_plug_bbox,
                    port_info=p_info,
                    car_bbox=car_bboxes.get(s_name, (0, 0, 120, 180)),
                    port_overlap=(d_min_bp <= 26.0),
                )
                if not pin_chk["pin_disappeared"]:
                    continue

                pref_chg = "Trụ sạc EV 1" if s_name in ("Slot 1", "Slot 2") else "Trụ sạc EV 2"
                chosen_chg = pref_chg if pref_chg in active_chargers else active_chargers[0]
                conf = min(0.99, max(0.80, 0.40 + 0.60 * ai_cur))
                sc.update({
                    "state": "CONNECTED",
                    "connected": True,
                    "in_slot": True,
                    "plug_touches_car": True,
                    "pin_visible": False,
                    "pin_disappeared": True,
                    "charger": chosen_chg,
                    "confidence": float(conf),
                    "geo_connected": True,
                    "ai_prob": float(ai_cur),
                    "plug_point": cand_plug_pt,
                    "plug_bbox": cand_plug_bbox,
                })
                updated_mk = False
                for mk in plug_markers:
                    if mk.get("slot") == s_name:
                        mk.update({
                            "state": "CONNECTED",
                            "charger": chosen_chg,
                            "plug_point": cand_plug_pt,
                            "plug_bbox": cand_plug_bbox,
                            "pin_visible": False,
                            "ai_prob": float(ai_cur),
                        })
                        updated_mk = True
                if not updated_mk:
                    plug_markers.append({
                        "state": "CONNECTED",
                        "slot": s_name,
                        "charger": chosen_chg,
                        "plug_point": cand_plug_pt,
                        "plug_bbox": cand_plug_bbox,
                        "has_black_gun": True,
                        "pin_visible": False,
                        "ai_prob": float(ai_cur),
                    })

        best_mk_by_slot: Dict[str, Dict[str, Any]] = {}
        for mk in plug_markers:
            sn = mk.get("slot")
            if sn is None:
                continue
            cand_rank = (
                1 if mk.get("state") == "CONNECTED" else 0,
                1 if mk.get("charger") is not None else 0,
                1 if mk.get("has_black_gun", False) else 0,
                float(mk.get("ai_prob", 0.0)),
            )
            prev_mk = best_mk_by_slot.get(sn)
            if prev_mk is None:
                best_mk_by_slot[sn] = mk
            else:
                prev_rank = (
                    1 if prev_mk.get("state") == "CONNECTED" else 0,
                    1 if prev_mk.get("charger") is not None else 0,
                    1 if prev_mk.get("has_black_gun", False) else 0,
                    float(prev_mk.get("ai_prob", 0.0)),
                )
                if cand_rank > prev_rank:
                    best_mk_by_slot[sn] = mk
        plug_markers = list(best_mk_by_slot.values())

        port_markers: List[Dict[str, Any]] = []
        for s_name, p_info in car_ports.items():
            is_slot_conn = bool(slot_cables.get(s_name, {}).get("connected", False))
            if s_name in slot_cables:
                slot_cables[s_name]["port_point"] = p_info["port_point"]
                slot_cables[s_name]["port_bbox"] = p_info["port_bbox"]
            port_markers.append({
                "slot": s_name,
                "state": "CONNECTED" if is_slot_conn else "READY",
                "port_point": p_info["port_point"],
                "port_bbox": p_info["port_bbox"],
                "port_poly": p_info.get("port_poly"),
                "pin_tip": p_info.get("pin_tip"),
            })

        cable_res["plug_markers"] = plug_markers
        cable_res["port_markers"] = port_markers
        cable_res["connected_polylines"] = connected_polylines
        cable_res["in_slot_unplugged_polylines"] = in_slot_unplugged_polylines
        cable_res["outside_unplugged_polylines"] = outside_unplugged_polylines
        cable_res["unplugged_polylines"] = unplugged_polylines
        cable_res["connected_contours"] = connected_polylines
        cable_res["in_slot_unplugged_contours"] = in_slot_unplugged_polylines
        cable_res["outside_unplugged_contours"] = outside_unplugged_polylines
        cable_res["unplugged_contours"] = unplugged_polylines
        return cable_res

if __name__ == "__main__":
    det = EVCableDetector()
    print(f"EVCableDetector initialized on: {det.device} (ONNX={det.session is not None}, input={det.input_size}x{det.input_size})")
