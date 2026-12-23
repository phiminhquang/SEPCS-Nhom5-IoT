"""Huấn luyện mạng AI nhận diện Cổng Sạc EV (EVPortNet: CoordConv + Spatial Soft-Argmax DSNT)"""

import json
import math
import os
import random
import time
import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import Dataset, DataLoader

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "dataset", "port")
LABELS_PATH = os.path.join(DATA_DIR, "labels.json")
ONNX_OUT_PATH = os.path.join(ROOT_DIR, "models", "ev_port_detector.onnx")
PT_OUT_PATH = os.path.join(ROOT_DIR, "models", "ev_port_detector.pt")


class ConvBNAct(nn.Module):
    def __init__(self, in_c: int, out_c: int, k: int = 3, s: int = 1, p: int = 1):
        super().__init__()
        self.block = nn.Sequential(
            nn.Conv2d(in_c, out_c, kernel_size=k, stride=s, padding=p, bias=False),
            nn.BatchNorm2d(out_c),
            nn.SiLU(inplace=True),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.block(x)


class ResBlock(nn.Module):
    def __init__(self, ch: int):
        super().__init__()
        self.c1 = ConvBNAct(ch, ch, 3, 1, 1)
        self.c2 = nn.Sequential(
            nn.Conv2d(ch, ch, 3, 1, 1, bias=False),
            nn.BatchNorm2d(ch),
        )
        self.act = nn.SiLU(inplace=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.act(x + self.c2(self.c1(x)))


class EVPortNet(nn.Module):
    """CoordConv + Residual Backbone + Spatial Soft-Argmax (DSNT) cho tọa độ cổng sạc siêu chính xác."""

    def __init__(self):
        super().__init__()
        ys_in = torch.linspace(-1.0, 1.0, 128).view(1, 1, 128, 1).expand(1, 1, 128, 128)
        xs_in = torch.linspace(-1.0, 1.0, 128).view(1, 1, 1, 128).expand(1, 1, 128, 128)
        self.register_buffer("coord_in", torch.cat([xs_in, ys_in], dim=1))

        ys_hm = (torch.arange(16, dtype=torch.float32) + 0.5) / 16.0
        xs_hm = (torch.arange(16, dtype=torch.float32) + 0.5) / 16.0
        self.register_buffer("hm_x", xs_hm.view(1, 1, 1, 16))
        self.register_buffer("hm_y", ys_hm.view(1, 1, 16, 1))

        self.stem = ConvBNAct(5, 32, 3, 2, 1)
        self.stage1 = nn.Sequential(
            ConvBNAct(32, 64, 3, 2, 1),
            ResBlock(64),
        )
        self.stage2 = nn.Sequential(
            ConvBNAct(64, 128, 3, 2, 1),
            ResBlock(128),
            ResBlock(128),
        )
        self.stage3 = nn.Sequential(
            ConvBNAct(128, 160, 3, 2, 1),
            ResBlock(160),
        )
        self.fpn_lat = ConvBNAct(160, 128, 1, 1, 0)
        self.fpn_fuse = nn.Sequential(
            ConvBNAct(256, 128, 3, 1, 1),
            ResBlock(128),
        )

        self.hm_head = nn.Conv2d(128, 1, kernel_size=1)
        self.wh_head = nn.Sequential(
            nn.Linear(128, 64),
            nn.SiLU(inplace=True),
            nn.Linear(64, 2),
        )
        self.tail_head = nn.Sequential(
            nn.Linear(160 + 128, 96),
            nn.SiLU(inplace=True),
            nn.Dropout(0.10),
            nn.Linear(96, 2),
        )

    def forward(self, x: torch.Tensor):
        b = x.shape[0]
        coords = self.coord_in.expand(b, -1, -1, -1)
        x_in = torch.cat([x, coords], dim=1)

        f0 = self.stem(x_in)
        f1 = self.stage1(f0)
        f2 = self.stage2(f1)
        f3 = self.stage3(f2)

        f3_up = F.interpolate(self.fpn_lat(f3), size=(16, 16), mode="bilinear", align_corners=False)
        f_sp = self.fpn_fuse(torch.cat([f2, f3_up], dim=1))

        hm_logits = self.hm_head(f_sp)
        hm_flat = hm_logits.view(b, -1)
        hm_prob = F.softmax(hm_flat, dim=-1).view(b, 1, 16, 16)

        cx = torch.sum(hm_prob * self.hm_x, dim=(2, 3))
        cy = torch.sum(hm_prob * self.hm_y, dim=(2, 3))

        attn_feat = torch.sum(f_sp * hm_prob, dim=(2, 3))
        wh = torch.sigmoid(self.wh_head(attn_feat))
        bw = 0.16 + 0.42 * wh[:, 0:1]
        bh = 0.05 + 0.14 * wh[:, 1:2]
        port_box = torch.cat([cx, cy, bw, bh], dim=1)

        g_f3 = F.adaptive_avg_pool2d(f3, 1).view(b, 160)
        g_sp = F.adaptive_avg_pool2d(f_sp, 1).view(b, 128)
        tail_logits = self.tail_head(torch.cat([g_f3, g_sp], dim=1))
        return tail_logits, port_box, hm_prob


class EVPortDataset(Dataset):
    """Dataset ảnh thực tế 4 xe với tăng cường mạnh (lật 180° lùi xe, lóa đèn trắng, bóng râm, dịch chuyển, dây vắt)."""

    def __init__(self, samples, data_dir: str, virtual_len: int = 384, augment: bool = True, heavy_aug: bool = True):
        self.data_dir = data_dir
        self.virtual_len = virtual_len
        self.augment = augment
        self.heavy_aug = heavy_aug
        self.yy, self.xx = np.mgrid[0:128, 0:128].astype(np.float32)
        self.items = []
        self.train_weights = []
        for s in samples:
            im = cv2.imread(os.path.join(data_dir, s["file"]))
            if im is None:
                continue
            im = cv2.resize(im, (128, 128), interpolation=cv2.INTER_AREA)
            self.items.append((im, float(s["cx"]), float(s["cy"]), float(s["bw"]), float(s["bh"])))
            src_tag = str(s.get("src", ""))
            if src_tag == "home_formex":
                self.train_weights.append(5.0)
            elif src_tag in ("formex_plugged", "formex_blue", "formex"):
                self.train_weights.append(3.5)
            else:
                self.train_weights.append(0.6)
        w_sum = sum(self.train_weights) or 1.0
        self.train_probs = [w / w_sum for w in self.train_weights]

    def __len__(self) -> int:
        return self.virtual_len if self.augment else len(self.items) * 4

    def _add_lamp_glare(self, img: np.ndarray, cx: float, cy: float) -> np.ndarray:
        """Mô phỏng đốm lóa đèn bàn trắng/xanh chiếu ngay kính hậu, cổng sạc hoặc kính lái (đặc trị lỗi xe xanh!)."""
        out = img.astype(np.float32)
        h, w = 128, 128
        n_spots = random.randint(1, 2)
        yy, xx = self.yy, self.xx
        for _ in range(n_spots):
            if random.random() < 0.65:
                gx = cx * w + random.uniform(-22, 22)
                gy = cy * h + random.uniform(-24, 10)
            else:
                gx = random.uniform(0.22 * w, 0.78 * w)
                gy = random.uniform(0.15 * h, 0.85 * h)
            rad = random.uniform(6.0, 22.0)
            strength = random.uniform(55.0, 165.0)
            g = np.exp(-0.5 * (((xx - gx) ** 2 + (yy - gy) ** 2) / (rad ** 2)))
            tint = np.array([
                random.uniform(0.95, 1.05),
                random.uniform(0.95, 1.02),
                random.uniform(0.88, 1.00),
            ], dtype=np.float32)
            out += g[:, :, None] * strength * tint[None, None, :]
        return np.clip(out, 0, 255).astype(np.uint8)

    def _add_lens_haze_veil(self, img: np.ndarray) -> np.ndarray:
        """Mô phỏng sương mù / lóa ống kính giảm tương phản cục bộ ở các ô biên (Slot 3/4)."""
        veil_val = random.uniform(145.0, 215.0)
        alpha = random.uniform(0.10, 0.34)
        out = img.astype(np.float32) * (1.0 - alpha) + veil_val * alpha
        out_u8 = np.clip(out, 0, 255).astype(np.uint8)
        if random.random() < 0.65:
            out_u8 = cv2.GaussianBlur(out_u8, (3, 3), 0)
        return out_u8

    def _add_shadow_gradient(self, img: np.ndarray) -> np.ndarray:
        out = img.astype(np.float32)
        ang = random.uniform(0, 2 * math.pi)
        proj = ((self.xx - 64.0) * math.cos(ang) + (self.yy - 64.0) * math.sin(ang)) * (1.0 / 128.0)
        delta = random.uniform(-0.35, 0.35)
        gain = np.clip(1.0 + delta * proj * 2.0, 0.65, 1.35)
        out *= gain[:, :, None]
        return np.clip(out, 0, 255).astype(np.uint8)

    def _add_crossing_wire(self, img: np.ndarray) -> np.ndarray:
        """Mô phỏng dây sạc màu xanh/đỏ/đen vắt ngang qua thân xe."""
        out = img.copy()
        h, w = out.shape[:2]
        p1 = (random.randint(0, w - 1), random.randint(0, h - 1))
        p2 = (random.randint(0, w - 1), random.randint(0, h - 1))
        col = random.choice([(210, 90, 25), (30, 30, 35), (40, 80, 210), (190, 190, 195)])
        thk = random.randint(2, 5)
        cv2.line(out, p1, p2, col, thk, cv2.LINE_AA)
        return out

    def _add_plugged_gun_and_port_glare(
        self, img: np.ndarray, cx: float, cy: float, bw: float, bh: float
    ) -> np.ndarray:
        """Mô phỏng trực tiếp súng sạc đen + dây xanh cắm ngang vào mép trái/phải cổng sạc"""
        out = img.copy()
        h, w = out.shape[:2]
        pcx, pcy = cx * w, cy * h
        pbw, pbh = max(10.0, bw * w), max(6.0, bh * h)
        side = -1.0 if random.random() < 0.72 else 1.0
        edge_x = pcx + side * (0.48 * pbw)
        gun_len = random.uniform(14.0, 28.0)
        gun_end_x = edge_x + side * gun_len
        gun_end_y = pcy + random.uniform(-3.0, 4.0)

        wire_end_x = 0 if side < 0 else (w - 1)
        wire_end_y = int(np.clip(gun_end_y + random.uniform(-10.0, 22.0), 0, h - 1))
        blue_col = (random.randint(155, 225), random.randint(55, 105), random.randint(12, 42))
        cv2.line(
            out,
            (int(round(gun_end_x)), int(round(gun_end_y))),
            (int(wire_end_x), int(wire_end_y)),
            blue_col,
            random.randint(2, 4),
            cv2.LINE_AA,
        )
        gun_col = (random.randint(18, 46), random.randint(18, 46), random.randint(20, 50))
        cv2.line(
            out,
            (int(round(edge_x - side * 2.0)), int(round(pcy))),
            (int(round(gun_end_x)), int(round(gun_end_y))),
            gun_col,
            max(4, int(round(pbh * random.uniform(0.55, 0.85)))),
            cv2.LINE_AA,
        )
        if random.random() < 0.45:
            gx1 = int(np.clip(pcx - 0.35 * pbw, 0, w - 2))
            gx2 = int(np.clip(pcx + 0.35 * pbw, gx1 + 1, w - 1))
            gy1 = int(np.clip(pcy - 0.35 * pbh, 0, h - 2))
            gy2 = int(np.clip(pcy + 0.35 * pbh, gy1 + 1, h - 1))
            roi = out[gy1:gy2, gx1:gx2].astype(np.float32)
            out[gy1:gy2, gx1:gx2] = np.clip(roi + random.uniform(22.0, 62.0), 0, 255).astype(np.uint8)
        return out

    def __getitem__(self, idx: int):
        if not self.augment:
            base_i = idx // 4
            sym = idx % 4
            im, cx, cy, bw, bh = self.items[base_i]
            im = im.copy()
            tail_cls = 0
            if sym in (1, 3):
                im = cv2.flip(im, 1)
                cx = 1.0 - cx
            if sym in (2, 3):
                im = cv2.rotate(im, cv2.ROTATE_180)
                cx, cy = 1.0 - cx, 1.0 - cy
                tail_cls = 1
        else:
            im, cx, cy, bw, bh = random.choices(self.items, weights=self.train_weights, k=1)[0]
            im = im.copy()
            tail_cls = 0

            if random.random() < 0.5:
                im = cv2.flip(im, 1)
                cx = 1.0 - cx
            if random.random() < 0.5:
                im = cv2.rotate(im, cv2.ROTATE_180)
                cx, cy = 1.0 - cx, 1.0 - cy
                tail_cls = 1

            if self.heavy_aug:
                tx = random.uniform(-0.10, 0.10) * 128.0
                ty = random.uniform(-0.13, 0.13) * 128.0
                sc = random.uniform(0.86, 1.14)
                ang = random.uniform(-7.0, 7.0)
            else:
                tx = random.uniform(-0.05, 0.05) * 128.0
                ty = random.uniform(-0.06, 0.06) * 128.0
                sc = random.uniform(0.94, 1.06)
                ang = random.uniform(-3.0, 3.0)

            M = cv2.getRotationMatrix2D((64.0, 64.0), ang, sc)
            M[0, 2] += tx
            M[1, 2] += ty
            im_aug = cv2.warpAffine(im, M, (128, 128), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            pt_new = M @ np.array([cx * 128.0, cy * 128.0, 1.0], dtype=np.float32)
            nx, ny = float(pt_new[0]) / 128.0, float(pt_new[1]) / 128.0
            nbw, nbh = bw * sc, bh * sc
            if 0.05 <= nx <= 0.95 and 0.05 <= ny <= 0.95:
                im = im_aug
                cx, cy = nx, ny
                bw = float(np.clip(nbw, 0.16, 0.58))
                bh = float(np.clip(nbh, 0.05, 0.19))

            if random.random() < (0.52 if self.heavy_aug else 0.30):
                im = self._add_plugged_gun_and_port_glare(im, cx, cy, bw, bh)
            if random.random() < (0.38 if self.heavy_aug else 0.18):
                im = self._add_lens_haze_veil(im)
            if random.random() < (0.55 if self.heavy_aug else 0.25):
                im = self._add_lamp_glare(im, cx, cy)
            if random.random() < (0.50 if self.heavy_aug else 0.22):
                im = self._add_shadow_gradient(im)
            if self.heavy_aug and random.random() < 0.22:
                im = self._add_crossing_wire(im)

            alpha = random.uniform(0.75, 1.28) if self.heavy_aug else random.uniform(0.88, 1.12)
            beta = random.uniform(-22, 22) if self.heavy_aug else random.uniform(-10, 10)
            im = np.clip(im.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
            if random.random() < 0.45:
                hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV).astype(np.float32)
                hsv[:, :, 0] = (hsv[:, :, 0] + random.uniform(-5, 5)) % 180.0
                hsv[:, :, 1] = np.clip(hsv[:, :, 1] * random.uniform(0.75, 1.25), 0, 255)
                im = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
            if random.random() < 0.25:
                im = cv2.GaussianBlur(im, (3, 3), 0)

        rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB).transpose(2, 0, 1).astype(np.float32) * (1.0 / 255.0)
        box = np.array([cx, cy, bw, bh], dtype=np.float32)
        return torch.from_numpy(rgb), torch.tensor(tail_cls, dtype=torch.long), torch.from_numpy(box)


def make_gaussian_target(cx: torch.Tensor, cy: torch.Tensor, size: int = 16, sigma: float = 0.075) -> torch.Tensor:
    b = cx.shape[0]
    dev = cx.device
    ys = (torch.arange(size, device=dev, dtype=torch.float32) + 0.5) / float(size)
    xs = (torch.arange(size, device=dev, dtype=torch.float32) + 0.5) / float(size)
    gy = ys.view(1, 1, size, 1)
    gx = xs.view(1, 1, 1, size)
    dist2 = (gx - cx.view(b, 1, 1, 1)) ** 2 + (gy - cy.view(b, 1, 1, 1)) ** 2
    hm = torch.exp(-0.5 * dist2 / (sigma ** 2))
    hm = hm / (torch.sum(hm, dim=(2, 3), keepdim=True) + 1e-8)
    return hm


def train():
    random.seed(42)
    np.random.seed(42)
    torch.manual_seed(42)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"=== EVPortNet Training on: {device} ({torch.cuda.get_device_name(0) if device.type == 'cuda' else 'CPU'}) ===")

    with open(LABELS_PATH, "r", encoding="utf-8") as f:
        samples = json.load(f)
    print(f"Loaded {len(samples)} verified real car crops (x4 exact symmetries = {len(samples)*4} base templates)")

    ds_heavy = EVPortDataset(samples, DATA_DIR, virtual_len=640, augment=True, heavy_aug=True)
    ds_fine = EVPortDataset(samples, DATA_DIR, virtual_len=640, augment=True, heavy_aug=False)
    ds_eval = EVPortDataset(samples, DATA_DIR, augment=False)

    dl_heavy = DataLoader(ds_heavy, batch_size=64, shuffle=True, num_workers=0, pin_memory=(device.type == "cuda"))
    dl_fine = DataLoader(ds_fine, batch_size=64, shuffle=True, num_workers=0, pin_memory=(device.type == "cuda"))
    dl_eval = DataLoader(ds_eval, batch_size=64, shuffle=False, num_workers=0)

    model = EVPortNet().to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"Model parameters: {n_params:,}", flush=True)

    total_epochs = 300
    optimizer = torch.optim.AdamW(model.parameters(), lr=2.5e-3, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=total_epochs, eta_min=1e-5)

    t0 = time.time()
    best_eval_loss = 1e9
    best_state = None
    ys_grid = ((torch.arange(16, device=device, dtype=torch.float32) + 0.5) / 16.0).view(1, 1, 16, 1)
    top_half_mask = (ys_grid < 0.48).float()
    bot_half_mask = (ys_grid > 0.52).float()

    for epoch in range(1, total_epochs + 1):
        model.train()
        dl = dl_heavy if epoch <= 220 else dl_fine
        tr_loss = 0.0
        tr_cls = 0.0
        tr_box = 0.0
        n_b = 0

        for x, y_tail, y_box in dl:
            x = x.to(device, non_blocking=True)
            y_tail = y_tail.to(device, non_blocking=True)
            y_box = y_box.to(device, non_blocking=True)

            optimizer.zero_grad(set_to_none=True)
            tail_logits, pred_box, hm_prob = model(x)

            loss_cls = F.cross_entropy(tail_logits, y_tail)
            loss_box = F.smooth_l1_loss(pred_box, y_box, beta=0.015) * 20.0 + F.l1_loss(pred_box[:, :2], y_box[:, :2]) * 8.0
            hm_gt = make_gaussian_target(y_box[:, 0], y_box[:, 1], size=16, sigma=0.055)
            loss_hm = F.kl_div(torch.log(hm_prob.clamp_min(1e-7)), hm_gt, reduction="batchmean") * 0.45
            wrong_mask = torch.where(
                y_tail.view(-1, 1, 1, 1) == 0,
                top_half_mask.expand(x.shape[0], 1, 16, 16),
                bot_half_mask.expand(x.shape[0], 1, 16, 16),
            )
            loss_wrong_half = torch.mean(torch.sum(hm_prob * wrong_mask, dim=(1, 2, 3))) * 4.5
            loss = loss_cls + loss_box + loss_hm + loss_wrong_half

            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            optimizer.step()

            tr_loss += float(loss.item())
            tr_cls += float(loss_cls.item())
            tr_box += float(loss_box.item())
            n_b += 1

        scheduler.step()

        if epoch % 20 == 0 or epoch == 1 or epoch == total_epochs:
            model.eval()
            ev_loss = 0.0
            correct = 0
            total = 0
            err_px_list = []
            with torch.no_grad():
                for x, y_tail, y_box in dl_eval:
                    x, y_tail, y_box = x.to(device), y_tail.to(device), y_box.to(device)
                    tail_logits, pred_box, hm_prob = model(x)
                    l_cls = F.cross_entropy(tail_logits, y_tail)
                    l_box = F.smooth_l1_loss(pred_box, y_box, beta=0.02) * 18.0 + F.l1_loss(pred_box[:, :2], y_box[:, :2]) * 6.0
                    ev_loss += float((l_cls + l_box).item()) * x.shape[0]
                    pred_cls = torch.argmax(tail_logits, dim=1)
                    correct += int((pred_cls == y_tail).sum().item())
                    total += x.shape[0]
                    dx = (pred_box[:, 0] - y_box[:, 0]) * 180.0
                    dy = (pred_box[:, 1] - y_box[:, 1]) * 200.0
                    err_px_list.extend(torch.hypot(dx, dy).cpu().tolist())

            ev_loss /= max(1, total)
            acc = 100.0 * correct / max(1, total)
            mean_err = float(np.mean(err_px_list))
            max_err = float(np.max(err_px_list))
            print(
                f"Epoch {epoch:3d}/{total_epochs} | train_loss={tr_loss/n_b:.5f} (cls={tr_cls/n_b:.5f}, box={tr_box/n_b:.5f}) "
                f"| eval_loss={ev_loss:.5f} | tail_acc={acc:.1f}% | center_err={mean_err:.2f}px (max {max_err:.2f}px) | {time.time()-t0:.1f}s"
            )
            if ev_loss < best_eval_loss:
                best_eval_loss = ev_loss
                best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    torch.save(model.state_dict(), PT_OUT_PATH)

    class EVPortExportWrapper(nn.Module):
        def __init__(self, net: EVPortNet):
            super().__init__()
            self.net = net

        def forward(self, x: torch.Tensor):
            tail_logits, port_box, _ = self.net(x)
            return tail_logits, port_box

    wrapper = EVPortExportWrapper(model).cpu().eval()
    dummy = torch.randn(1, 3, 128, 128, dtype=torch.float32)
    torch.onnx.export(
        wrapper,
        dummy,
        ONNX_OUT_PATH,
        export_params=True,
        opset_version=17,
        do_constant_folding=True,
        input_names=["input"],
        output_names=["tail_logits", "port_box"],
        dynamic_axes={"input": {0: "batch"}, "tail_logits": {0: "batch"}, "port_box": {0: "batch"}},
    )
    size_mb = os.path.getsize(ONNX_OUT_PATH) / (1024 * 1024)
    print(f"Exported ONNX: {ONNX_OUT_PATH} ({size_mb:.2f} MB)")

    import onnxruntime as ort
    sess = ort.InferenceSession(ONNX_OUT_PATH, providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    with torch.no_grad():
        pt_t, pt_b = wrapper(dummy)
    ort_t, ort_b = sess.run(None, {"input": dummy.numpy()})
    diff = max(float(np.max(np.abs(pt_t.numpy() - ort_t))), float(np.max(np.abs(pt_b.numpy() - ort_b))))
    t_s = time.perf_counter()
    for _ in range(50):
        sess.run(None, {"input": dummy.numpy()})
    lat_ms = (time.perf_counter() - t_s) * 1000.0 / 50.0
    print(f"ONNX Parity max_diff={diff:.2e} | Providers={sess.get_providers()[:2]} | Latency={lat_ms:.2f} ms/car")

if __name__ == "__main__":
    train()
