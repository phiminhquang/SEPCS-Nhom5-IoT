"""22/12/2026: Phan doan THAN XE bang YOLO11-seg (khong dung nhan lop, chon mat na co DANG XE).
Ly do: xe XAM / BAC gan cung do sang san trang -> bo nhan dien mau chi bat duoc kinh + sung (khung xe sai).
Chay o LUONG NEN (khong chan luong camera). Ket qua dung de KHOA khung xe -> Port -> EVGun."""
import threading
import time

import cv2
import numpy as np

CAR_L = (230, 330)            # chieu dai than xe (px, anh 1080p)
CAR_W = (95, 165)             # be ngang than xe
GUN_OPEN_PX = 45              # mo hinh thai hoc cat sung / day dinh vao than xe
MIN_SCORE = 0.8               # (22/12: 1.0 -> 0.8) xe de vach co ti le trong o thap hon
INSIDE_MIN = 0.35             # xe de vach: >= 35% than xe nam trong o van tinh la xe cua o (truoc 0.6 -> bao TRONG)
SLOT_GROW_FRAC = 0.25         # cat mat na dinh theo vung o mo rong 25%               # diem dang xe toi thieu (o trong cho diem am)


def shape_of(c):
    (cx, cy), (a, b), ang = cv2.minAreaRect(np.asarray(c, np.float32).reshape(-1, 2))
    return max(a, b), min(a, b)


def plausible_car(c) -> bool:
    if c is None or len(c) < 3:
        return False
    L, W = shape_of(c)
    fill = cv2.contourArea(np.asarray(c, np.float32).reshape(-1, 1, 2)) / max(1.0, L * W)
    return CAR_L[0] <= L <= CAR_L[1] and CAR_W[0] <= W <= CAR_W[1] and fill >= 0.70


def _mask_of(c, shape):
    m = np.zeros(shape, np.uint8)
    cv2.drawContours(m, [np.asarray(c, np.int32).reshape(-1, 1, 2)], -1, 1, -1)
    return m


def _slot_region_crop(slot_pts, offset, crop_shape, grow=SLOT_GROW_FRAC):
    """Mat na vung o MO RONG (theo crop) - dung cat mat na AI bi dinh sang xe / bong ben canh."""
    sp = np.float32(slot_pts)
    c = sp.mean(axis=0)
    big = c + (sp - c) * (1.0 + grow)
    m = np.zeros(crop_shape, np.uint8)
    cv2.fillPoly(m, [(big - np.float32(offset)).astype(np.int32).reshape(-1, 1, 2)], 1)
    return m


def _candidates(mk, k, region):
    """Mat na goc + (neu qua to) mat na da cat theo vung o mo rong."""
    base = (mk > 0.5).astype(np.uint8)
    yield cv2.morphologyEx(base, cv2.MORPH_OPEN, k)
    if region is not None:
        yield cv2.morphologyEx(base & region, cv2.MORPH_OPEN, k)


def align_from_slot(car_c, slot_pts):
    """22/12: can chinh theo HINH HOC khung xe AI (dung quy tac he thong: cheo >= 30 do; lech tam > 0.78 nua be ngang o
    hoac nam trong o < 85% -> MISALIGNED). Tra ve (alignment, goc_lech, ti_le_trong_o)."""
    sp = np.float32(slot_pts)
    (scx, scy), (sa, sb), sang = cv2.minAreaRect(sp)
    s_th = np.deg2rad(sang if sa >= sb else sang + 90.0)
    s_u = np.array([np.cos(s_th), np.sin(s_th)], np.float32)
    s_n = np.array([-s_u[1], s_u[0]], np.float32)
    (cx, cy), (a, b), ang = cv2.minAreaRect(np.float32(car_c).reshape(-1, 2))
    c_th = np.deg2rad(ang if a >= b else ang + 90.0)
    c_u = np.array([np.cos(c_th), np.sin(c_th)], np.float32)
    d_ang = float(np.degrees(np.arccos(min(1.0, abs(float(np.dot(c_u, s_u)))))))
    d_perp = abs(float(np.dot(np.array([cx - scx, cy - scy], np.float32), s_n)))
    x0, y0 = np.floor(np.minimum(sp.min(0), np.float32(car_c).reshape(-1, 2).min(0))).astype(int) - 2
    x1, y1 = np.ceil(np.maximum(sp.max(0), np.float32(car_c).reshape(-1, 2).max(0))).astype(int) + 2
    shp = (int(y1 - y0), int(x1 - x0))
    mc, ms = np.zeros(shp, np.uint8), np.zeros(shp, np.uint8)
    cv2.drawContours(mc, [(np.int32(car_c).reshape(-1, 2) - [x0, y0]).reshape(-1, 1, 2)], -1, 1, -1)
    cv2.fillPoly(ms, [(np.int32(sp) - [x0, y0]).reshape(-1, 1, 2)], 1)
    cover = float((mc & ms).sum()) / max(1, int(mc.sum()))
    if d_perp > 0.78 * (min(sa, sb) * 0.5) or cover < 0.85:
        return "MISALIGNED", d_ang, cover
    if d_ang >= 30.0:
        return "TILTED", d_ang, cover
    return "ALIGNED", d_ang, cover


def pick_car_mask(boxes_conf, masks, offset, frame_shape, slot_pts):
    """Chon mat na DANG XE nhat trong o. masks: list mat na nhi phan theo crop; offset (X0, Y0).
    22/12: mat na qua to (dinh sang xe / bong ben canh) -> thu them ban da cat theo vung o mo rong;
    xe DE VACH (chi mot phan trong o) van nhan neu >= INSIDE_MIN nam trong o."""
    sm = _mask_of(np.int32(slot_pts), frame_shape)
    X0, Y0 = offset
    best = None
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (GUN_OPEN_PX, GUN_OPEN_PX))
    region = None
    if len(masks):
        region = _slot_region_crop(slot_pts, (X0, Y0), masks[0].shape)
    for s, mk in zip(boxes_conf, masks):
      for mo in _candidates(mk, k, region):
        cs, _ = cv2.findContours(mo, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not cs:
            continue
        c = max(cs, key=cv2.contourArea) + np.array([X0, Y0])
        L, W = shape_of(c)
        full = _mask_of(c, frame_shape)
        inside = float((full & sm).sum()) / max(1.0, float(full.sum()))
        if inside < INSIDE_MIN:
            continue
        dl = 0.0 if CAR_L[0] <= L <= CAR_L[1] else min(abs(L - CAR_L[0]), abs(L - CAR_L[1])) / 50.0
        dw = 0.0 if CAR_W[0] <= W <= CAR_W[1] else min(abs(W - CAR_W[0]), abs(W - CAR_W[1])) / 30.0
        fill = cv2.contourArea(c.astype(np.float32)) / max(1.0, L * W)
        score = 0.3 * float(s) + inside + fill - dl - dw
        if best is None or score > best[0]:
            best = (score, c.reshape(-1, 2))
    if best is None or best[0] < MIN_SCORE:
        return None
    # than xe la khoi LOI: lap cho khuyet (mat na hay hut goc duoi xe noi co khoi den Port) -> bao loi
    return cv2.convexHull(np.asarray(best[1], np.int32).reshape(-1, 1, 2)).reshape(-1, 2)


def _worker(weights, q_in, q_out):
    """TIEN TRINH RIENG: torch/YOLO cach ly khoi Camera AI (chung tien trinh voi OpenCV/onnxruntime -> treo ngau nhien)."""
    try:
        import os
        # car_detector chen cac thu muc site-packages/nvidia vao PATH (cuDNN khac) -> torch loi WinError 127: bo di
        os.environ["PATH"] = os.pathsep.join(
            d for d in os.environ.get("PATH", "").split(os.pathsep) if "site-packages\\nvidia" not in d.lower().replace("/", "\\"))
        from ultralytics import YOLO
        model = YOLO(weights)
        model.predict(np.zeros((320, 320, 3), np.uint8), verbose=False)
        q_out.put(("ready", None))
    except Exception as e:
        q_out.put(("error", str(e)))
        return
    while True:
        job = q_in.get()
        if job is None:
            return
        shape, items = job
        res = {}
        for s, crop, (X0, Y0), pts in items:
            try:
                r = model.predict(crop, conf=0.03, imgsz=640, verbose=False, retina_masks=True)[0]
                c = None
                if r.masks is not None and len(r.boxes):
                    c = pick_car_mask(r.boxes.conf.cpu().numpy(), r.masks.data.cpu().numpy(), (X0, Y0), shape, pts)
                res[s] = None if c is None else np.asarray(c, np.int32)
            except Exception:
                res[s] = None
        q_out.put(("result", res))


class CarSegmenter:
    """Gui crop tung o sang tien trinh YOLO rieng; nhan {slot: contour}. Khong chan luong camera."""

    def __init__(self, weights, period=1.0, pad=30):
        import multiprocessing as mp
        self.period, self.pad = period, pad
        ctx = mp.get_context("spawn")
        self._q_in, self._q_out = ctx.Queue(maxsize=1), ctx.Queue()
        self._proc = ctx.Process(target=_worker, args=(weights, self._q_in, self._q_out), daemon=True, name="CarSegWorker")
        self._proc.start()
        self._res = {}
        self._lock = threading.Lock()
        self._busy = False
        self._last_submit = 0.0
        self.ok = False
        self._dbg_t = 0.0
        self._rx = threading.Thread(target=self._recv, daemon=True, name="CarSegRecv")
        self._rx.start()

    def alive(self):
        return self._proc.is_alive()

    def _recv(self):
        while True:
            try:
                kind, data = self._q_out.get()
            except Exception:
                return
            if kind == "ready":
                self.ok = True
                print("[CarSeg] YOLO11-seg san sang (tien trinh rieng)")
            elif kind == "error":
                print(f"[CarSeg] Khong nap duoc YOLO: {data}")
                return
            elif kind == "result":
                now = time.monotonic()
                with self._lock:
                    for s, c in data.items():
                        self._res[s] = (c, now)
                    self._busy = False
                if now - self._dbg_t >= 30.0:
                    self._dbg_t = now
                    print("[CarSeg] " + str({s: ("none" if c is None else "%dx%d" % tuple(round(v) for v in shape_of(c)))
                                             for s, c in data.items()}))

    def submit(self, frame, slots_pts):
        if not self.ok or not self.alive():
            return
        now = time.monotonic()
        with self._lock:
            if self._busy and now - self._last_submit < 10.0:
                return
            self._busy, self._last_submit = True, now
        H, W = frame.shape[:2]
        items = []
        for s, pts in slots_pts.items():
            x, y, w, h = cv2.boundingRect(np.int32(pts))
            X0, Y0 = max(0, x - self.pad), max(0, y - self.pad)
            X1, Y1 = min(W, x + w + self.pad), min(H, y + h + 2 * self.pad)
            items.append((s, frame[Y0:Y1, X0:X1].copy(), (X0, Y0), [list(map(float, q)) for q in pts]))
        try:
            self._q_in.put_nowait(((H, W), items))
        except Exception:
            with self._lock:
                self._busy = False

    def get_with_t(self, slot):
        with self._lock:
            return self._res.get(slot)

    def get(self, slot, max_age=3.0):
        with self._lock:
            v = self._res.get(slot)
        if v is None or time.monotonic() - v[1] > max_age:
            return None
        return v[0]
