"""Kịch bản huấn luyện mô hình AI phân loại xe điện & vật thể sa bàn trên GPU NVIDIA."""

import os
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')
import glob
import random
import time
import json
import cv2
import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

try:
    site_pkg = os.path.join(os.path.dirname(os.__file__), 'site-packages')
    nvidia_dir = os.path.join(site_pkg, 'nvidia')
    if os.path.isdir(nvidia_dir):
        for root, dirs, files in os.walk(nvidia_dir):
            if any(f.endswith('.dll') for f in files):
                try:
                    os.add_dll_directory(root)
                except Exception:
                    pass
                os.environ['PATH'] = root + os.pathsep + os.environ.get('PATH', '')
except Exception:
    pass

import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import Dataset, DataLoader
import torchvision.transforms as T


class EVVisionCNN(nn.Module):
    """Mạng nơ-ron tích chập gọn nhẹ, chuẩn xác cao cho nhận diện vật thể/xe đỗ."""
    def __init__(self):
        super().__init__()
        self.conv1 = nn.Conv2d(3, 32, kernel_size=3, padding=1)
        self.bn1 = nn.BatchNorm2d(32)
        self.relu1 = nn.ReLU()
        self.pool1 = nn.MaxPool2d(2, 2)

        self.conv2 = nn.Conv2d(32, 64, kernel_size=3, padding=1)
        self.bn2 = nn.BatchNorm2d(64)
        self.relu2 = nn.ReLU()
        self.pool2 = nn.MaxPool2d(2, 2)

        self.conv3 = nn.Conv2d(64, 64, kernel_size=3, padding=1)
        self.bn3 = nn.BatchNorm2d(64)
        self.relu3 = nn.ReLU()
        self.pool3 = nn.MaxPool2d(2, 2)

        self.fc1 = nn.Linear(64 * 4 * 4, 64)
        self.relu_fc = nn.ReLU()
        self.drop = nn.Dropout(0.2)
        self.fc2 = nn.Linear(64, 2)
        self.softmax = nn.Softmax(dim=-1)

    def forward(self, x):
        x = self.pool1(self.relu1(self.bn1(self.conv1(x))))
        x = self.pool2(self.relu2(self.bn2(self.conv2(x))))
        x = self.pool3(self.relu3(self.bn3(self.conv3(x))))
        x = torch.flatten(x, 1)
        x = self.drop(self.relu_fc(self.fc1(x)))
        x = self.fc2(x)
        return self.softmax(x)


class ParkingDataset(Dataset):
    def __init__(self, samples, augment=False):
        self.samples = samples
        self.augment = augment

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        img_or_path, label = self.samples[idx]
        if isinstance(img_or_path, str):
            img = cv2.imread(img_or_path)
            if img is None:
                img = np.zeros((32, 32, 3), dtype=np.uint8)
        else:
            img = img_or_path.copy()

        img = cv2.resize(img, (32, 32))

        if self.augment:
            if random.random() > 0.5:
                img = cv2.flip(img, 1)
            if random.random() > 0.5:
                img = cv2.flip(img, 0)
            alpha = random.uniform(0.85, 1.15)
            beta = random.uniform(-15, 15)
            img = np.clip(img.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)

        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        tensor = torch.from_numpy(img_rgb.transpose(2, 0, 1).astype(np.float32) / 255.0)
        return tensor, torch.tensor(label, dtype=torch.long)


def collect_training_samples():
    """Thu thập mẫu dữ liệu tổng hợp và mẫu ảnh thực tế từ sa bàn (bao gồm cả 4 ô Slot 1, 2, 3, 4)."""
    samples = []

    car_files = glob.glob('dataset/cls/car/*.jpg')
    empty_files = glob.glob('dataset/cls/empty/*.jpg')
    for f in car_files:
        samples.append((f, 1))
    for f in empty_files:
        samples.append((f, 0))

    print(f"[Dataset] Đã nạp {len(car_files)} ảnh xe, {len(empty_files)} ảnh ô trống có sẵn.")

    from core.ai_detector import auto_detect_parking_slots

    image_annotations = [
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793328648550_82c482f1.png",
         {"Slot 1": 0, "Slot 2": 0, "Slot 3": 0, "Slot 4": 1}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793328648573_f7a9868c.png",
         {"Slot 1": 0, "Slot 2": 1, "Slot 3": 0, "Slot 4": 0}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793285842646_05cda2fc.png",
         {"Slot 1": 0, "Slot 2": 0, "Slot 3": 0, "Slot 4": 0}),
        ("snapshots/live_debug_now.jpg",
         {"Slot 1": 0, "Slot 2": 0, "Slot 3": 0, "Slot 4": 0}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793272211075_5a929318.png",
         {"Slot 1": 1, "Slot 2": 0, "Slot 3": 0, "Slot 4": 0}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793271435985_57a64dfe.png",
         {"Slot 1": 0, "Slot 2": 1, "Slot 3": 0, "Slot 4": 0}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793271425307_a9b49d97.png",
         {"Slot 1": 0, "Slot 2": 0, "Slot 3": 1, "Slot 4": 0}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793269800340_c413384d.png",
         {"Slot 1": 1, "Slot 2": 1, "Slot 3": 0, "Slot 4": 0}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793247027415_ee919666.png",
         {"Slot 1": 0, "Slot 2": 1, "Slot 3": 0, "Slot 4": 0}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793204160864_c6eab6b1.png",
         {"Slot 1": 1, "Slot 4": 0}),
        (r"C:\Users\DuKien\.gemini\antigravity\brain\d8b61d1e-7095-4550-9878-a2d7d0da5110\.user_uploaded\media_1793202869261_05099f3f.jpg",
         {"Slot 4": 1})
    ]

    real_car_count = 0
    real_empty_count = 0

    for p, slot_ann in image_annotations:
        if not os.path.exists(p):
            continue
        frame = cv2.imread(p)
        if frame is None:
            continue
        h_f, w_f = frame.shape[:2]
        det = auto_detect_parking_slots(frame)

        for s_name, label in slot_ann.items():
            if s_name not in det:
                continue
            pts = np.array(det[s_name], dtype=np.int32)
            bx, by, bw, bh = cv2.boundingRect(pts)

            jitters = [(0, 0), (-6, -4), (6, 4), (-4, 6), (4, -6), (8, 0), (-8, 0)]
            for jx, jy in jitters:
                x1 = max(0, bx + jx)
                y1 = max(0, by + jy)
                x2 = min(w_f, bx + bw + jx)
                y2 = min(h_f, by + bh + jy)
                patch = frame[y1:y2, x1:x2]
                if patch.size > 0:
                    repeat = 8 if label == 1 else 4
                    for _ in range(repeat):
                        samples.append((patch.copy(), label))
                        if label == 1:
                            real_car_count += 1
                        else:
                            real_empty_count += 1

    print(f"[Dataset] Tích hợp thực tế sa bàn 4 ô: {real_car_count} mẫu xe/pin & {real_empty_count} mẫu ô trống chuẩn.")
    return samples


def train_gpu(output_onnx="models/ev_car_classifier.onnx", epochs=1000, lr=0.001, batch_size=64):
    """Thực thi huấn luyện trên GPU NVIDIA RTX 3060 và xuất ONNX."""
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print("=" * 70)
    print("BẮT ĐẦU HUẤN LUYỆN MÔ HÌNH VISION TRÊN PHẦN CỨNG:")
    print(f"  * Thiết bị: {device.type.upper()}")
    if device.type == 'cuda':
        gpu_name = torch.cuda.get_device_name(0)
        vram = torch.cuda.get_device_properties(0).total_memory / (1024**2)
        print(f"  * GPU Tên: {gpu_name}")
        print(f"  * Tổng VRAM: {vram:.0f} MB")
    print(f"  * Số Epochs mục tiêu: {epochs}")
    print(f"  * Kích thước Batch: {batch_size}")
    print("=" * 70)

    samples = collect_training_samples()
    random.seed(42)
    random.shuffle(samples)

    split_idx = int(len(samples) * 0.85)
    train_data = samples[:split_idx]
    test_data = samples[split_idx:]

    train_loader = DataLoader(ParkingDataset(train_data, augment=True), batch_size=batch_size, shuffle=True)
    test_loader = DataLoader(ParkingDataset(test_data, augment=False), batch_size=batch_size, shuffle=False)

    model = EVVisionCNN().to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scheduler = optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    start_time = time.time()
    best_acc = 0.0

    for epoch in range(1, epochs + 1):
        model.train()
        running_loss = 0.0
        correct = 0
        total = 0

        for inputs, targets in train_loader:
            inputs, targets = inputs.to(device), targets.to(device)
            optimizer.zero_grad()
            outputs = model(inputs)
            loss = criterion(outputs, targets)
            loss.backward()
            optimizer.step()

            running_loss += loss.item() * inputs.size(0)
            preds = torch.argmax(outputs, dim=-1)
            correct += (preds == targets).sum().item()
            total += targets.size(0)

        scheduler.step()
        train_loss = running_loss / total
        train_acc = (correct / total) * 100.0

        if epoch % 100 == 0 or epoch == epochs or epoch == 1:
            model.eval()
            val_correct = 0
            val_total = 0
            with torch.no_grad():
                for inputs, targets in test_loader:
                    inputs, targets = inputs.to(device), targets.to(device)
                    outputs = model(inputs)
                    preds = torch.argmax(outputs, dim=-1)
                    val_correct += (preds == targets).sum().item()
                    val_total += targets.size(0)
            val_acc = (val_correct / val_total) * 100.0 if val_total > 0 else 100.0

            vram_used = torch.cuda.memory_allocated(0) / (1024**2) if device.type == 'cuda' else 0.0
            print(f"Epoch [{epoch:4d}/{epochs}] | Loss: {train_loss:.5f} | Train Acc: {train_acc:.2f}% | Test Acc: {val_acc:.2f}% | VRAM: {vram_used:.1f} MB", flush=True)

    elapsed = time.time() - start_time
    print("-" * 70)
    print(f"HOÀN THÀNH HUẤN LUYỆN 1000 EPOCHS TRONG {elapsed:.2f} GIÂY!")

    # XUẤT MÔ HÌNH SANG ONNX
    os.makedirs(os.path.dirname(output_onnx), exist_ok=True)
    model.eval()
    dummy_input = torch.randn(1, 3, 32, 32, device=device)
    print(f"Đang xuất mô hình tối ưu sang ONNX: {output_onnx}...")
    torch.onnx.export(
        model,
        dummy_input,
        output_onnx,
        export_params=True,
        opset_version=14,
        do_constant_folding=True,
        input_names=['input'],
        output_names=['output'],
        dynamic_axes={'input': {0: 'batch_size'}, 'output': {0: 'batch_size'}}
    )
    print(f"Đã xuất thành công: {output_onnx} (Kích thước: {os.path.getsize(output_onnx)/1024:.1f} KB)")

    # KIỂM THỬ XÁC NHẬN ONNX RUNTIME GPU
    import onnxruntime as ort
    sess = ort.InferenceSession(output_onnx, providers=['CUDAExecutionProvider', 'CPUExecutionProvider'])
    active_prov = sess.get_providers()
    print(f"Xác thực kiểm thử ONNX Runtime: Nhà cung cấp hoạt động = {active_prov}")
    test_inp = np.random.randn(1, 3, 32, 32).astype(np.float32)
    test_out = sess.run(None, {'input': test_inp})[0]
    print(f"Inference mẫu qua GPU ONNX: Xác suất [Empty, Car] = {test_out[0]}")
    print("=" * 70)

if __name__ == "__main__":
    train_gpu(epochs=1000)
