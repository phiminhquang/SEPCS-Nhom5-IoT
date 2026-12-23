"""Công cụ tạo dữ liệu tổng hợp (Synthetic Data Generator)."""

import os
import sys
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

import cv2
import json
import random
import numpy as np

CAR_COLORS = [
    (20, 20, 200),
    (220, 140, 20),
    (230, 230, 235),
    (60, 60, 65),
    (180, 180, 185),
    (30, 190, 230),
    (30, 100, 230),
    (30, 30, 35),
    (140, 40, 40),
]


def render_car_sprite(w=160, h=300, color=None):
    """Vẽ mô hình xe ô tô điện nhìn từ trên xuống (Top-down EV Car Sprite)."""
    if color is None:
        color = random.choice(CAR_COLORS)

    car_rgba = np.zeros((h, w, 4), dtype=np.uint8)

    shadow_pad = 12
    cv2.ellipse(car_rgba, (w // 2, h // 2 + 6), (w // 2 - 4, h // 2 - 8), 0, 0, 360, (10, 10, 10, 120), -1)

    body_pts = np.array([
        [w * 0.15, h * 0.05],
        [w * 0.85, h * 0.05],
        [w * 0.95, h * 0.20],
        [w * 0.95, h * 0.85],
        [w * 0.85, h * 0.96],
        [w * 0.15, h * 0.96],
        [w * 0.05, h * 0.85],
        [w * 0.05, h * 0.20]
    ], dtype=np.int32)

    cv2.fillPoly(car_rgba, [body_pts], (*color, 255))
    cv2.polylines(car_rgba, [body_pts], True, (max(0, color[0]-40), max(0, color[1]-40), max(0, color[2]-40), 255), 2)

    front_glass = np.array([
        [w * 0.22, h * 0.22],
        [w * 0.78, h * 0.22],
        [w * 0.82, h * 0.35],
        [w * 0.18, h * 0.35]
    ], dtype=np.int32)
    cv2.fillPoly(car_rgba, [front_glass], (45, 45, 50, 240))

    rear_glass = np.array([
        [w * 0.20, h * 0.72],
        [w * 0.80, h * 0.72],
        [w * 0.76, h * 0.83],
        [w * 0.24, h * 0.83]
    ], dtype=np.int32)
    cv2.fillPoly(car_rgba, [rear_glass], (45, 45, 50, 240))

    roof_glass = np.array([
        [w * 0.24, h * 0.37],
        [w * 0.76, h * 0.37],
        [w * 0.76, h * 0.70],
        [w * 0.24, h * 0.70]
    ], dtype=np.int32)
    cv2.fillPoly(car_rgba, [roof_glass], (35, 35, 40, 220))

    cv2.fillConvexPoly(car_rgba, np.array([[w*0.12, h*0.06], [w*0.26, h*0.06], [w*0.22, h*0.12]], dtype=np.int32), (255, 255, 230, 255))
    cv2.fillConvexPoly(car_rgba, np.array([[w*0.88, h*0.06], [w*0.74, h*0.06], [w*0.78, h*0.12]], dtype=np.int32), (255, 255, 230, 255))

    cv2.fillConvexPoly(car_rgba, np.array([[w*0.10, h*0.93], [w*0.30, h*0.93], [w*0.25, h*0.96]], dtype=np.int32), (30, 30, 220, 255))
    cv2.fillConvexPoly(car_rgba, np.array([[w*0.90, h*0.93], [w*0.70, h*0.93], [w*0.75, h*0.96]], dtype=np.int32), (30, 30, 220, 255))

    cv2.fillPoly(car_rgba, [np.array([[w*0.02, h*0.24], [w*0.08, h*0.24], [w*0.06, h*0.28]], dtype=np.int32)], (*color, 255))
    cv2.fillPoly(car_rgba, [np.array([[w*0.98, h*0.24], [w*0.92, h*0.24], [w*0.94, h*0.28]], dtype=np.int32)], (*color, 255))

    return car_rgba


def warp_car_to_slot(bg_bgr, car_rgba, slot_pts):
    """Chiếu xe vào trong tứ giác ô đỗ xe với góc ngẫu nhiên và tỉ lệ thực tế."""
    h_bg, w_bg = bg_bgr.shape[:2]
    h_c, w_c = car_rgba.shape[:2]

    pts_dst = np.array(slot_pts, dtype=np.float32)

    shrink_factor = random.uniform(0.82, 0.92)
    center = np.mean(pts_dst, axis=0)
    shrunk_dst = center + (pts_dst - center) * shrink_factor

    jitter = np.random.uniform(-4.0, 4.0, size=(4, 2)).astype(np.float32)
    shrunk_dst += jitter

    src_pts = np.array([
        [0, 0],
        [0, h_c],
        [w_c, h_c],
        [w_c, 0]
    ], dtype=np.float32)

    M = cv2.getPerspectiveTransform(src_pts, shrunk_dst)

    warped_car = cv2.warpPerspective(car_rgba, M, (w_bg, h_bg), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)

    alpha = (warped_car[:, :, 3] / 255.0)[:, :, None]
    car_rgb = warped_car[:, :, :3]

    result = (1.0 - alpha) * bg_bgr.astype(np.float32) + alpha * car_rgb.astype(np.float32)
    return np.clip(result, 0, 255).astype(np.uint8)


def generate_synthetic_dataset(num_samples=300):
    """Tạo bộ dữ liệu mô phỏng xe đỗ đa dạng cho máy GPU huấn luyện."""
    base_frame_path = "snapshots/camera_live_right_now.jpg"
    if not os.path.exists(base_frame_path):
        base_frame_path = "snapshots/camera_current_1736.jpg"

    bg_orig = cv2.imread(base_frame_path)
    if bg_orig is None:
        print(f"Error: Cannot read {base_frame_path}")
        return

    slots_file = "config/slots_config.json"
    with open(slots_file, "r", encoding="utf-8") as f:
        slots_data = json.load(f)

    out_dir_empty = "dataset/cls/empty"
    out_dir_car = "dataset/cls/car"
    os.makedirs(out_dir_empty, exist_ok=True)
    os.makedirs(out_dir_car, exist_ok=True)

    print(f"Starting Synthetic Car Generation: {num_samples} frames...")

    count_empty = 0
    count_car = 0

    for idx in range(num_samples):
        bg = bg_orig.copy()
        alpha_b = random.uniform(0.85, 1.15)
        beta_b = random.uniform(-15, 15)
        bg = cv2.convertScaleAbs(bg, alpha=alpha_b, beta=beta_b)

        if random.random() > 0.5:
            noise = np.random.normal(0, 3, bg.shape).astype(np.int16)
            bg = np.clip(bg.astype(np.int16) + noise, 0, 255).astype(np.uint8)

        slot_names = list(slots_data.keys())

        num_cars = random.randint(0, 4)
        occupied_slots = set(random.sample(slot_names, num_cars))

        for name in slot_names:
            pts = slots_data[name]["points"]
            if name in occupied_slots:
                car = render_car_sprite()
                bg = warp_car_to_slot(bg, car, pts)

        for name in slot_names:
            pts = np.array(slots_data[name]["points"], dtype=np.float32)
            target_pts = np.array([[0, 0], [0, 128], [128, 128], [128, 0]], dtype=np.float32)
            M_slot = cv2.getPerspectiveTransform(pts, target_pts)
            slot_patch = cv2.warpPerspective(bg, M_slot, (128, 128))

            if name in occupied_slots:
                cv2.imwrite(f"{out_dir_car}/car_{count_car:05d}.jpg", slot_patch)
                count_car += 1
            else:
                cv2.imwrite(f"{out_dir_empty}/empty_{count_empty:05d}.jpg", slot_patch)
                count_empty += 1

        if (idx + 1) % 50 == 0:
            print(f"  Generated {idx + 1}/{num_samples} frames (Car patches: {count_car}, Empty: {count_empty})")

    print(f"Finished! Total generated: {count_car} Car patches, {count_empty} Empty patches in dataset/cls/")

if __name__ == "__main__":
    generate_synthetic_dataset(num_samples=250)
