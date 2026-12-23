"""22/12/2026 (sua theo phien chay that): CONG CHUYEN DONG theo tung o.

Tay dang thao tac / che mot phan camera / xe dang di chuyen -> khung do KHONG dung de cap nhat trang thai o
(co xe, can chinh, cam / rut). Chi cap nhat lai khi o DUNG YEN lien tuc >= STILL_SEC.
Phien chay that: rut tay khoi camera (che mot phan) lam 4 o bi bao "chua cam", A01 bao trong, ~25 s moi hoi phuc.
"""
import cv2
import numpy as np

REF_GAP_SEC = 0.4      # so voi khung cach ~0.4 s (khong phu thuoc toc do khung hinh)
DIFF_LEVEL = 20        # chenh muc xam > 20 -> diem thay doi
ACTIVE_FRAC = 0.02     # > 2% diem vung o thay doi -> o dang co chuyen dong
STILL_SEC = 1.0        # o phai dung yen lien tuc >= 1 s moi cap nhat lai
GUN_EXT_FRAC = 0.45    # vung o mo rong xuong duoi 45% chieu cao (vung sung / day)
SMALL = 64             # thu nho vung o ve canh 64 px (nhanh)


def slot_roi(pts, shape):
    p = np.asarray(pts, np.float32).reshape(-1, 2)
    x0, y0 = p.min(0)
    x1, y1 = p.max(0)
    h = y1 - y0
    H, W = shape[:2]
    return (int(max(0, x0 - 0.05 * (x1 - x0))), int(max(0, y0)),
            int(min(W, x1 + 0.05 * (x1 - x0))), int(min(H, y1 + GUN_EXT_FRAC * h)))


class MotionGate:
    def __init__(self):
        self._ref = {}        # slot -> (t, anh nho)
        self._last_move = {}  # slot -> t chuyen dong gan nhat
        self.frac = {}

    def update(self, frame, slots_pts, now):
        """Cap nhat va tra ve {slot: True neu o DANG BAN (chuyen dong / chua dung yen du STILL_SEC)}."""
        busy = {}
        if frame is None:
            return busy
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        for s, pts in (slots_pts or {}).items():
            x0, y0, x1, y1 = slot_roi(pts, gray.shape)
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            small = cv2.GaussianBlur(cv2.resize(gray[y0:y1, x0:x1], (SMALL, SMALL), interpolation=cv2.INTER_AREA),
                                     (3, 3), 0).astype(np.int16)
            ref = self._ref.get(s)
            if ref is None:
                self._ref[s] = (now, small)
                self._last_move[s] = now
                busy[s] = True
                continue
            if now - ref[0] >= REF_GAP_SEC:
                frac = float(np.mean(np.abs(small - ref[1]) > DIFF_LEVEL))
                self.frac[s] = frac
                if frac > ACTIVE_FRAC:
                    self._last_move[s] = now
                self._ref[s] = (now, small)
            busy[s] = (now - self._last_move.get(s, now)) < STILL_SEC
        return busy


def hold_busy_slots(committed, busy, stable):
    """O dang ban -> dung lai ket qua on dinh gan nhat cua o do; o dung yen -> cap nhat ket qua on dinh."""
    out = dict(committed or {})
    for s, res in (committed or {}).items():
        if busy.get(s) and s in stable:
            held = dict(stable[s])
            held["motion_hold"] = True
            out[s] = held
        else:
            stable[s] = res
    return out
