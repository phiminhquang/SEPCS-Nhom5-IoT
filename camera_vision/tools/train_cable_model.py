"""Huấn luyện mô hình AI ONNX (64x64 RGB) phân biệt chính xác."""

import os
import sys
import random
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

try:
    site_pkg = os.path.join(os.path.dirname(os.__file__), "site-packages")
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

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import Dataset, DataLoader

MODEL_OUT_PATH = os.path.join(_ROOT, "models", "ev_cable_classifier.onnx")
DATASET_DIR = os.path.join(_ROOT, "dataset", "cable")
INPUT_SIZE = 64


class EVCableCNN(nn.Module):
    """Mạng CNN gọn nhẹ (64x64 RGB) chuyên phân biệt đầu cắm dây sạc đã cắm khít hay chưa."""

    def __init__(self):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 24, kernel_size=3, padding=1),
            nn.BatchNorm2d(24),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            nn.Conv2d(24, 48, kernel_size=3, padding=1),
            nn.BatchNorm2d(48),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            nn.Conv2d(48, 64, kernel_size=3, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            nn.Conv2d(64, 96, kernel_size=3, padding=1),
            nn.BatchNorm2d(96),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            nn.Conv2d(96, 96, kernel_size=3, padding=1),
            nn.BatchNorm2d(96),
            nn.ReLU(inplace=True),
            nn.AdaptiveAvgPool2d((2, 2)),
        )
        self.classifier = nn.Sequential(
            nn.Flatten(),
            nn.Linear(96 * 2 * 2, 96),
            nn.ReLU(inplace=True),
            nn.Dropout(0.30),
            nn.Linear(96, 2),
        )
        self.softmax = nn.Softmax(dim=-1)

    def forward(self, x):
        x = self.features(x)
        x = self.classifier(x)
        return self.softmax(x)


def _strip_osd_lines(bgr: np.ndarray) -> np.ndarray:
    """Xóa sạch nét đứt OSD màu xanh lá / đỏ thuần trên ảnh chụp màn hình để model không học nhầm OSD."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    osd_green = (hsv[:, :, 0] >= 50) & (hsv[:, :, 0] <= 70) & (hsv[:, :, 1] >= 185) & (hsv[:, :, 2] >= 175)
    osd_red = ((hsv[:, :, 0] <= 8) | (hsv[:, :, 0] >= 172)) & (hsv[:, :, 1] >= 185) & (hsv[:, :, 2] >= 175)
    mask = (osd_green | osd_red).astype(np.uint8) * 255
    if int(np.sum(mask > 0)) < 10:
        return bgr
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    return cv2.inpaint(bgr, cv2.dilate(mask, k), 4, cv2.INPAINT_TELEA)


def _draw_synthetic_car_with_socket(patch: np.ndarray, car_bgr: tuple, angle_deg: float = 0.0) -> dict:
    """Vẽ xe mô hình tổng hợp kèm ổ cắm cái DuPont màu đen + dây trắng gắn trên nóc/đuôi xe."""
    h, w = patch.shape[:2]
    cx = w // 2 + random.randint(-12, 12)
    cy = h // 2 + random.randint(-8, 8)
    cw = random.randint(44, 62)
    ch = random.randint(86, 114)
    rect = ((float(cx), float(cy)), (float(cw), float(ch)), float(angle_deg))
    box = cv2.boxPoints(rect).astype(np.int32)
    cv2.fillPoly(patch, [box], car_bgr)

    win_col = tuple(max(12, int(c * 0.30)) for c in car_bgr)
    rad = np.deg2rad(angle_deg)
    ca, sa = float(np.cos(rad)), float(np.sin(rad))
    v_long = np.array([-sa, ca], dtype=np.float32)
    v_lat = np.array([ca, sa], dtype=np.float32)

    front_w_ctr = np.array([cx, cy], dtype=np.float32) - 0.16 * ch * v_long
    rear_w_ctr = np.array([cx, cy], dtype=np.float32) + 0.18 * ch * v_long
    cv2.fillPoly(patch, [cv2.boxPoints(((float(front_w_ctr[0]), float(front_w_ctr[1])), (float(cw * 0.72), float(ch * 0.22)), float(angle_deg))).astype(np.int32)], win_col)
    cv2.fillPoly(patch, [cv2.boxPoints(((float(rear_w_ctr[0]), float(rear_w_ctr[1])), (float(cw * 0.68), float(ch * 0.24)), float(angle_deg))).astype(np.int32)], win_col)

    sock_ctr = np.array([cx, cy], dtype=np.float32) + random.uniform(0.05, 0.20) * ch * v_long
    sock_len = random.randint(24, 34)
    sock_thick = random.randint(6, 9)
    sock_left = sock_ctr - 0.5 * sock_len * v_lat
    sock_right = sock_ctr + 0.5 * sock_len * v_lat
    sock_col = (random.randint(15, 38), random.randint(15, 38), random.randint(15, 38))
    cv2.line(
        patch,
        (int(round(sock_left[0])), int(round(sock_left[1]))),
        (int(round(sock_right[0])), int(round(sock_right[1]))),
        sock_col, sock_thick, cv2.LINE_AA
    )

    if random.random() < 0.80:
        w_out = sock_right + random.uniform(10, 20) * v_lat + random.uniform(6, 16) * v_long
        cv2.line(
            patch,
            (int(round(sock_right[0])), int(round(sock_right[1]))),
            (int(round(w_out[0])), int(round(w_out[1]))),
            (210, 215, 220), random.randint(2, 3), cv2.LINE_AA
        )

    return {
        "cx": cx, "cy": cy, "cw": cw, "ch": ch,
        "v_long": v_long, "v_lat": v_lat,
        "sock_left": sock_left, "sock_right": sock_right,
        "sock_thick": sock_thick,
    }


def _draw_cable_scenario(patch: np.ndarray, car_info: dict, mode: str) -> None:
    """Vẽ chính xác các kịch bản dây sạc màu xanh + đầu giắc đực DuPont."""
    h, w = patch.shape[:2]
    cable_bgr = (random.randint(175, 245), random.randint(60, 125), random.randint(10, 58))
    plug_bgr = (random.randint(15, 40), random.randint(15, 40), random.randint(15, 40))
    pin_bgr = (165, 170, 175)
    wire_thick = random.randint(3, 5)

    v_lat = car_info["v_lat"]
    v_long = car_info["v_long"]
    sock_left = car_info["sock_left"]
    sock_right = car_info["sock_right"]
    sock_thick = car_info["sock_thick"]

    from_left = (random.random() < 0.78)
    port_entry = sock_left if from_left else sock_right
    out_dir = -v_lat if from_left else v_lat

    plug_len = random.randint(24, 34)

    if mode == "plugged":
        plug_head = port_entry - out_dir * 3.0
        plug_tail = port_entry + out_dir * plug_len
        cv2.line(
            patch,
            (int(round(plug_tail[0])), int(round(plug_tail[1]))),
            (int(round(plug_head[0])), int(round(plug_head[1]))),
            plug_bgr, max(5, sock_thick - 1), cv2.LINE_AA
        )
        if random.random() < 0.30:
            p_edge = np.array([w - 1 if from_left else 0, random.randint(int(h * 0.08), int(h * 0.45))], dtype=np.float32)
            p_top = np.array([car_info["cx"], max(6.0, car_info["cy"] - 0.45 * car_info["ch"])], dtype=np.float32)
            p_turn = plug_tail + out_dir * random.uniform(6, 14) - v_long * random.uniform(14, 26)
            pts_c = np.vstack([plug_tail, p_turn, p_top, p_edge]).astype(np.int32)
            cv2.polylines(patch, [pts_c], False, cable_bgr, wire_thick, cv2.LINE_AA)
        else:
            p_edge = np.array([0 if from_left else w - 1, random.randint(int(h * 0.25), h - 1)], dtype=np.float32)
            p_mid = plug_tail + out_dir * random.uniform(14, 28) + np.array([0, random.uniform(-14, 24)], dtype=np.float32)
            t = np.linspace(0.0, 1.0, 24)[:, None]
            curve = ((1 - t) ** 2) * p_edge + 2 * (1 - t) * t * p_mid + (t ** 2) * plug_tail
            cv2.polylines(patch, [np.round(curve).astype(np.int32)], False, cable_bgr, wire_thick, cv2.LINE_AA)

    elif mode == "near_with_pin_gap":
        gap = random.uniform(12.0, 32.0)
        dy_off = random.uniform(-34.0, 24.0)
        ang_err = np.deg2rad(random.uniform(-22.0, 22.0))
        ca, sa = float(np.cos(ang_err)), float(np.sin(ang_err))
        p_dir = np.array([out_dir[0] * ca - out_dir[1] * sa, out_dir[0] * sa + out_dir[1] * ca], dtype=np.float32)

        plug_head = port_entry + out_dir * gap + v_long * dy_off
        plug_tail = plug_head + p_dir * plug_len
        pin_tip = plug_head - p_dir * random.uniform(8.0, 13.0)

        cv2.line(
            patch,
            (int(round(plug_head[0])), int(round(plug_head[1]))),
            (int(round(pin_tip[0])), int(round(pin_tip[1]))),
            pin_bgr, 2, cv2.LINE_AA
        )
        cv2.line(
            patch,
            (int(round(plug_tail[0])), int(round(plug_tail[1]))),
            (int(round(plug_head[0])), int(round(plug_head[1]))),
            plug_bgr, max(5, sock_thick - 1), cv2.LINE_AA
        )
        p_edge = np.array([0 if from_left else w - 1, random.randint(int(h * 0.2), h - 1)], dtype=np.float32)
        p_mid = (p_edge + plug_tail) * 0.5 + np.array([0, random.uniform(-16, 20)], dtype=np.float32)
        t = np.linspace(0.0, 1.0, 24)[:, None]
        curve = ((1 - t) ** 2) * p_edge + 2 * (1 - t) * t * p_mid + (t ** 2) * plug_tail
        cv2.polylines(patch, [np.round(curve).astype(np.int32)], False, cable_bgr, wire_thick, cv2.LINE_AA)

    elif mode == "touch_side":
        cw, ch = car_info["cw"], car_info["ch"]
        car_ctr = np.array([car_info["cx"], car_info["cy"]], dtype=np.float32)
        y_shift = random.choice([random.uniform(-0.42 * ch, -0.14 * ch), random.uniform(0.32 * ch, 0.46 * ch)])
        touch_pt = car_ctr + out_dir * (0.48 * cw) + v_long * y_shift

        if random.random() < 0.55:
            ang_err = np.deg2rad(random.uniform(-45.0, 45.0))
            ca, sa = float(np.cos(ang_err)), float(np.sin(ang_err))
            p_dir = np.array([out_dir[0] * ca - out_dir[1] * sa, out_dir[0] * sa + out_dir[1] * ca], dtype=np.float32)
            plug_head = touch_pt
            plug_tail = plug_head + p_dir * plug_len
            cv2.line(
                patch,
                (int(round(plug_tail[0])), int(round(plug_tail[1]))),
                (int(round(plug_head[0])), int(round(plug_head[1]))),
                plug_bgr, max(5, sock_thick - 1), cv2.LINE_AA
            )
            p_edge = np.array([0 if from_left else w - 1, random.randint(int(h * 0.25), h - 1)], dtype=np.float32)
            p_mid = (p_edge + plug_tail) * 0.5
            t = np.linspace(0.0, 1.0, 20)[:, None]
            curve = ((1 - t) ** 2) * p_edge + 2 * (1 - t) * t * p_mid + (t ** 2) * plug_tail
            cv2.polylines(patch, [np.round(curve).astype(np.int32)], False, cable_bgr, wire_thick, cv2.LINE_AA)
        else:
            p1 = np.array([0 if from_left else w - 1, random.randint(int(h * 0.55), h - 1)], dtype=np.float32)
            p2 = touch_pt + out_dir * random.uniform(-2.0, 5.0)
            p3 = touch_pt + out_dir * random.uniform(12.0, 24.0) - v_long * random.uniform(22.0, 42.0)
            t = np.linspace(0.0, 1.0, 24)[:, None]
            curve = ((1 - t) ** 2) * p1 + 2 * (1 - t) * t * p2 + (t ** 2) * p3
            cv2.polylines(patch, [np.round(curve).astype(np.int32)], False, cable_bgr, wire_thick, cv2.LINE_AA)

    elif mode == "loose_in_slot":
        edge_x = random.randint(6, 22) if from_left else random.randint(w - 23, w - 7)
        y1 = random.randint(int(h * 0.65), h - 1)
        y2 = random.randint(int(h * 0.30), int(h * 0.68))
        cv2.line(patch, (edge_x, y1), (edge_x + random.randint(-8, 8), y2), cable_bgr, wire_thick, cv2.LINE_AA)
        cv2.line(patch, (edge_x, y2), (edge_x + (12 if from_left else -12), y2 - 10), plug_bgr, 5, cv2.LINE_AA)


def _augment_patch(bgr: np.ndarray) -> np.ndarray:
    out = bgr.copy()
    if random.random() < 0.5:
        out = cv2.flip(out, 1)
    alpha = random.uniform(0.72, 1.26)
    beta = random.uniform(-22, 22)
    out = np.clip(out.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
    if random.random() < 0.65:
        h, w = out.shape[:2]
        ang = random.uniform(-12.0, 12.0)
        dx = random.uniform(-0.08 * w, 0.08 * w)
        dy = random.uniform(-0.08 * h, 0.08 * h)
        M = cv2.getRotationMatrix2D((w * 0.5, h * 0.5), ang, random.uniform(0.88, 1.12))
        M[0, 2] += dx
        M[1, 2] += dy
        out = cv2.warpAffine(out, M, (w, h), borderMode=cv2.BORDER_REPLICATE)
    if random.random() < 0.25:
        out = cv2.GaussianBlur(out, (3, 3), 0)
    return out


def build_cable_dataset(extra_real_images=None):
    """Xây dựng bộ dữ liệu huấn luyện phân biệt ĐÃ CẮM KHÍT vs CHƯA CẮM (kể cả khi dây chạm xe)."""
    conn_dir = os.path.join(DATASET_DIR, "connected")
    noconn_dir = os.path.join(DATASET_DIR, "not_connected")
    os.makedirs(conn_dir, exist_ok=True)
    os.makedirs(noconn_dir, exist_ok=True)

    real_conn = []
    real_noconn = []
    empty_bgs = []

    snap_dir = os.path.join(_ROOT, "snapshots")
    for fname in ["live_raw_now.jpg", "camera_current_fresh_now.jpg", "live_clean_frame.jpg"]:
        fpath = os.path.join(snap_dir, fname)
        if os.path.exists(fpath):
            im = cv2.imread(fpath)
            if im is not None:
                for x0 in [540, 840, 1170, 1470]:
                    crop = im[560:840, x0:x0 + 280]
                    if crop.size > 0:
                        c160 = cv2.resize(crop, (160, 160))
                        empty_bgs.append(c160)
                        real_noconn.append(c160)

    if extra_real_images:
        for item in extra_real_images:
            im = cv2.imread(item["path"])
            if im is None:
                continue
            h_im, w_im = im.shape[:2]
            strip_osd = item.get("strip_osd", True)
            for rx1, ry1, rx2, ry2, label in item["rois"]:
                x1 = max(0, int(rx1 * w_im))
                y1 = max(0, int(ry1 * h_im))
                x2 = min(w_im, int(rx2 * w_im))
                y2 = min(h_im, int(ry2 * h_im))
                crop = im[y1:y2, x1:x2]
                if crop.size == 0:
                    continue
                crop160 = cv2.resize(crop, (160, 160), interpolation=cv2.INTER_AREA)
                if strip_osd:
                    crop160 = _strip_osd_lines(crop160)
                if label == 1:
                    real_conn.append(crop160)
                else:
                    real_noconn.append(crop160)

    if not empty_bgs:
        for bgr in [(148, 202, 214), (125, 175, 185), (130, 155, 180)]:
            bg = np.full((160, 160, 3), bgr, dtype=np.uint8)
            cv2.rectangle(bg, (16, 16), (144, 144), (65, 65, 65), 2)
            empty_bgs.append(bg)

    car_colors = [
        (170, 165, 172),
        (45, 42, 48),
        (195, 145, 40),
        (175, 120, 25),
        (40, 145, 175),
        (35, 85, 165),
        (65, 95, 55),
        (175, 155, 190),
    ]

    samples = []

    for idx, rc in enumerate(real_conn):
        cv2.imwrite(os.path.join(conn_dir, f"real_conn_{idx:03d}.jpg"), rc)
        samples.append((rc, 1))
        for _ in range(110):
            samples.append((_augment_patch(rc), 1))

    for idx, rn in enumerate(real_noconn):
        cv2.imwrite(os.path.join(noconn_dir, f"real_noconn_{idx:03d}.jpg"), rn)
        samples.append((rn, 0))
        for _ in range(40):
            samples.append((_augment_patch(rn), 0))

    for i in range(1600):
        bg = random.choice(empty_bgs).copy()
        car_col = random.choice(car_colors)
        c_info = _draw_synthetic_car_with_socket(bg, car_col, angle_deg=random.uniform(-15.0, 15.0))
        _draw_cable_scenario(bg, c_info, mode="plugged")
        aug = _augment_patch(bg)
        if i < 40:
            cv2.imwrite(os.path.join(conn_dir, f"syn_plugged_{i:04d}.jpg"), aug)
        samples.append((aug, 1))

    for i in range(1800):
        bg = random.choice(empty_bgs).copy()
        r = random.random()
        if r < 0.12:
            pass
        elif r < 0.34:
            car_col = random.choice([(195, 145, 40), (175, 120, 25)] + car_colors)
            _draw_synthetic_car_with_socket(bg, car_col, angle_deg=random.uniform(-15.0, 15.0))
        elif r < 0.62:
            car_col = random.choice(car_colors)
            c_info = _draw_synthetic_car_with_socket(bg, car_col, angle_deg=random.uniform(-15.0, 15.0))
            _draw_cable_scenario(bg, c_info, mode="touch_side")
        elif r < 0.88:
            car_col = random.choice(car_colors)
            c_info = _draw_synthetic_car_with_socket(bg, car_col, angle_deg=random.uniform(-15.0, 15.0))
            _draw_cable_scenario(bg, c_info, mode="near_with_pin_gap")
        else:
            car_col = random.choice(car_colors)
            c_info = _draw_synthetic_car_with_socket(bg, car_col, angle_deg=random.uniform(-12.0, 12.0))
            _draw_cable_scenario(bg, c_info, mode="loose_in_slot")

        aug = _augment_patch(bg)
        if i < 40:
            cv2.imwrite(os.path.join(noconn_dir, f"syn_unplugged_{i:04d}.jpg"), aug)
        samples.append((aug, 0))

    random.shuffle(samples)
    return samples


class CableTensorDataset(Dataset):
    def __init__(self, samples):
        self.samples = samples

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        bgr, label = self.samples[idx]
        resized = cv2.resize(bgr, (INPUT_SIZE, INPUT_SIZE), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        tensor = torch.from_numpy(rgb.transpose(2, 0, 1).astype(np.float32) * (1.0 / 255.0))
        return tensor, torch.tensor(label, dtype=torch.long)


def train_and_export(extra_real_images=None, epochs: int = 55, batch_size: int = 64):
    t0 = time.perf_counter()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"=== HUẤN LUYỆN MÔ HÌNH PHÂN BIỆT ĐÃ CẮM / CHƯA CẮM DÂY SẠC ({device}, 64x64) ===")

    samples = build_cable_dataset(extra_real_images=extra_real_images)
    n_pos = sum(1 for _, y in samples if y == 1)
    n_neg = sum(1 for _, y in samples if y == 0)
    print(f"Tổng số mẫu huấn luyện: {len(samples)} (Connected={n_pos}, NotConnected={n_neg})")

    split = int(len(samples) * 0.85)
    train_ds = CableTensorDataset(samples[:split])
    val_ds = CableTensorDataset(samples[split:])

    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, drop_last=False)
    val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False)

    model = EVCableCNN().to(device)
    criterion = nn.NLLLoss()
    optimizer = optim.AdamW(model.parameters(), lr=1.2e-3, weight_decay=2e-4)
    scheduler = optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    best_acc = 0.0
    best_state = None

    for ep in range(1, epochs + 1):
        model.train()
        for xb, yb in train_loader:
            xb, yb = xb.to(device), yb.to(device)
            optimizer.zero_grad()
            probs = model(xb)
            loss = criterion(torch.log(probs.clamp(min=1e-7)), yb)
            loss.backward()
            optimizer.step()
        scheduler.step()

        model.eval()
        correct = 0
        total = 0
        with torch.no_grad():
            for xb, yb in val_loader:
                xb, yb = xb.to(device), yb.to(device)
                preds = model(xb).argmax(dim=1)
                correct += int((preds == yb).sum().item())
                total += len(yb)
        val_acc = correct / max(1, total)
        if val_acc >= best_acc:
            best_acc = val_acc
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
        if ep in (1, 10, 20, 35, epochs):
            print(f"  Epoch {ep:02d}/{epochs} | Val Accuracy: {val_acc * 100:.2f}% (Best: {best_acc * 100:.2f}%)")

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval().cpu()

    os.makedirs(os.path.dirname(MODEL_OUT_PATH), exist_ok=True)
    dummy = torch.randn(1, 3, INPUT_SIZE, INPUT_SIZE)
    torch.onnx.export(
        model,
        dummy,
        MODEL_OUT_PATH,
        input_names=["input"],
        output_names=["output"],
        dynamic_axes={"input": {0: "batch_size"}, "output": {0: "batch_size"}},
        opset_version=14,
    )
    elapsed = time.perf_counter() - t0
    print(f"Đã xuất mô hình ONNX thành công: {MODEL_OUT_PATH}")
    print(f"Best Val Acc: {best_acc * 100:.2f}% | Thời gian huấn luyện: {elapsed:.1f}s")
    return best_acc

if __name__ == "__main__":
    extra_imgs = []
    u_closeup_unplugged = r"C:/Users/DuKien/.gemini/antigravity/brain/dfa0b697-7167-4a33-bbf4-0e152bd9f119/.user_uploaded/media_1795510323781_2d6d2728.jpg"
    if os.path.exists(u_closeup_unplugged):
        extra_imgs.append({
            "path": u_closeup_unplugged,
            "strip_osd": False,
            "rois": [
                (0.10, 0.14, 0.85, 0.88, 0),
                (0.18, 0.22, 0.78, 0.84, 0),
                (0.02, 0.18, 0.82, 0.90, 0),
            ],
        })

    u_closeup_plugged = r"C:/Users/DuKien/.gemini/antigravity/brain/dfa0b697-7167-4a33-bbf4-0e152bd9f119/.user_uploaded/media_1795510338043_56bade79.jpg"
    if os.path.exists(u_closeup_plugged):
        extra_imgs.append({
            "path": u_closeup_plugged,
            "strip_osd": False,
            "rois": [
                (0.16, 0.22, 0.82, 0.88, 1),
                (0.24, 0.25, 0.76, 0.85, 1),
                (0.08, 0.20, 0.84, 0.90, 1),
            ],
        })

    u_cable = r"C:/Users/DuKien/.gemini/antigravity/brain/dfa0b697-7167-4a33-bbf4-0e152bd9f119/.user_uploaded/media_1795508402416_74105c66.jpg"
    if os.path.exists(u_cable):
        extra_imgs.append({
            "path": u_cable,
            "strip_osd": True,
            "rois": [
                (0.09, 0.29, 0.30, 0.53, 1),
                (0.28, 0.29, 0.48, 0.55, 1),
                (0.48, 0.31, 0.67, 0.57, 0),
                (0.66, 0.33, 0.86, 0.59, 0),
            ],
        })

    u_nocable = r"C:/Users/DuKien/.gemini/antigravity/brain/dfa0b697-7167-4a33-bbf4-0e152bd9f119/.user_uploaded/media_1795507522351_29fe30de.jpg"
    if os.path.exists(u_nocable):
        extra_imgs.append({
            "path": u_nocable,
            "strip_osd": True,
            "rois": [
                (0.08, 0.16, 0.34, 0.57, 0),
                (0.30, 0.18, 0.55, 0.62, 0),
                (0.54, 0.20, 0.79, 0.66, 0),
                (0.75, 0.24, 0.99, 0.70, 0),
            ],
        })

    u_s4_unpl_1 = r"C:/Users/DuKien/.gemini/antigravity/brain/dfa0b697-7167-4a33-bbf4-0e152bd9f119/.user_uploaded/media_1795511707898_52135e42.jpg"
    if os.path.exists(u_s4_unpl_1):
        extra_imgs.append({
            "path": u_s4_unpl_1,
            "strip_osd": True,
            "rois": [
                (0.40, 0.26, 0.84, 0.78, 0),
            ],
        })

    u_s4_unpl_2 = r"C:/Users/DuKien/.gemini/antigravity/brain/dfa0b697-7167-4a33-bbf4-0e152bd9f119/.user_uploaded/media_1795518303422_88aa23b4.jpg"
    if os.path.exists(u_s4_unpl_2):
        extra_imgs.append({
            "path": u_s4_unpl_2,
            "strip_osd": True,
            "rois": [
                (0.15, 0.08, 0.62, 0.46, 0),
            ],
        })

    u_s4_plug_1 = r"C:/Users/DuKien/.gemini/antigravity/brain/dfa0b697-7167-4a33-bbf4-0e152bd9f119/.user_uploaded/media_1795511756929_71772c77.jpg"
    if os.path.exists(u_s4_plug_1):
        extra_imgs.append({
            "path": u_s4_plug_1,
            "strip_osd": True,
            "rois": [
                (0.28, 0.03, 0.94, 0.45, 1),
            ],
        })

    u_s4_plug_2 = r"C:/Users/DuKien/.gemini/antigravity/brain/dfa0b697-7167-4a33-bbf4-0e152bd9f119/.user_uploaded/media_1795518565730_5f8c18eb.jpg"
    if os.path.exists(u_s4_plug_2):
        extra_imgs.append({
            "path": u_s4_plug_2,
            "strip_osd": True,
            "rois": [
                (0.34, 0.16, 0.74, 0.56, 1),
                (0.38, 0.20, 0.70, 0.52, 1),
            ],
        })

    train_and_export(extra_real_images=extra_imgs, epochs=55)
