# -*- coding: utf-8 -*-
"""Dinh vi Port (cong sac, khung tim) o duoi xe va EVGun (sung sac, khung vang, gom dau kim) tren khung hinh 1080p.
Hai khung CHAM NHAU LIEN TUC >= TOUCH_HOLD_SEC -> DA CAM DAY (khung xanh la bao ca hai).
DANG SAC chi khi ESP32 bao co xung PWM (chargePower > 0) - khong suy ra tu hinh anh.
"""
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

# Nguong mau (HSV OpenCV) do tren sa ban thuc 18/12/2026
# Nguong TUONG DOI theo do sang nen san cuc bo (nen 212 ben trai -> 121 ben phai mo cua camera)
GUN_V_REL = 0.45         # Sung (ong co nhiet den): V <= 45% nen (58/212)
DARK_V_MAX_ABS = 95
DARK_S_MAX = 90
PORT_V_REL = 0.62        # Khoi cong (header DuPont): V <= 62% nen (75/212, 87/156, ~12/121)
PORT_S_MAX = 110
WARM_H_LO, WARM_H_HI = 35, 160   # Vach mau nong do/cam/vang: H <= 35 hoac >= 160
WARM_S_MIN = 55
WARM_V_MIN = 60
PORT_MIN_HOT = 120       # Diem mau nong vung duoi toi thieu (co cong: 465-1114; khong cong: 0-63)
PORT_EDGE_FRAC = 0.35    # >= 35% diem khoi nam sat mep duoi (5% L) -> khong phai kinh sau
PORT_MIN_SPAN_FRAC = 0.30  # Khoi cong trai >= 30% be rong xe
PORT_ATTACH_FRAC = 0.30  # >= 30% khoi Port nam trong than xe (EVGun nam roi sat duoi -> 0%)
PORT_MERGE_FRAC = 0.08   # Du phong (21/12): noi cac manh khoi cong cach nhau <= 8% be rong xe theo truc ngang xe
PIN_DARKER = 45          # Kim kim loai xam (V 100-150 tren nen ~220): toi hon nen >= 45 -> loai bong mo duoi xe (V 170-190)

REAR_IN_FRAC = 0.10      # Vung duoi xe: tu 10% chieu dai vao trong (tranh kinh sau mau toi) ...
REAR_OUT_FRAC = 0.18     # ... toi 18% ra ngoai
PORT_LAT_FRAC = 0.62     # Cong nam trong +-62% nua be rong xe
PORT_MIN_AREA = 90       # px (1080p)
GUN_SEARCH_FRAC = 1.25   # Ban kinh tim sung quanh cong = 1.25 x be rong xe
GUN_MIN_AREA = 120
GUN_MAX_LAT_FRAC = 1.5   # Dau sung lech ngang toi da 1.5 x be rong xe
GUN_MAX_BEYOND_FRAC = 0.15  # Dau sung vuot mep sau o/duoi xe toi da 15% chieu dai xe
GUN_MIN_LEN = 22.0
GUN_SLOT_LAT_MARGIN = 0.20  # 22/12: dau EVGun phai nam trong be ngang O DO (+-20% be rong o), khong theo truc xe dang nghieng
GUN_MIN_ASPECT = 1.6      # Than EVGun dai >= 1.6 x rong (anh BT3: 41x23 = 1.78 bi loai o nguong 1.8)
GUN_STUB_ASPECT = 1.3    # Doan EVGun dinh sat Port (dau da cam vao): chi can dai >= 1.3 x rong
GUN_GROW_S_MAX = 80      # Noi rong than EVGun: chi lay diem it mau (loai day xanh S cao)
GUN_GROW_LAT = 0.75     # Noi rong: lech ngang khoi truc than sung <= 0.75 x be ngang than goc
GUN_GROW_LONG = 1.0     # ... va doc truc toi da them 1 x chieu dai than goc moi phia
GUN_GROW_MAX = 3.0       # Vung noi rong toi da 3 x than goc (tranh tran sang bong / vach san)
PIN_MAX_LEN = 60         # Kim tho ra toi da (px) tinh tu dau sung
INLINE_MAX_DEG = 45.0    # Truc EVGun lech truc dai Port <= 45 do (anh chuan 18/12 xe nghieng: 38 do)
INLINE_STRAIGHT_DEG = 20.0  # Lech <= 20 do: thang hang, khong can xet dau kim
INLINE_END_S = 0.70      # Tia trung Port o mat dau: |s| >= 70% nua chieu dai Port (cheo vao suon: 0.04-0.29)
INLINE_BODY_S = 1.20     # Than EVGun nam ngoai dau Port theo truc dai
INLINE_BODY_T = 1.60     # ... va lech ngang <= 1.6 be rong Port (cung hang)
INLINE_NEAR_PX = 45      # Huong dau sung do tren than trong 45px gan dau (day cong phia sau khong anh huong)
INLINE_RAY_MAX = 40      # Ban tia toi da 40px tu dau sung
INLINE_HIT_MAX = 16      # Tia phai trung Port trong 16px (kim da vao trong Port)
PORT_RUN_STRIP = 0.9     # Dai do khoi den: lech ngang <= 0.9 x be ngang Port
PORT_RUN_MAX_MULT = 3.0  # Do toi da 3 x chieu dai Port tinh tu tam Port
PLUG_RUN_RATIO = 1.3     # Khoi den o Port dai >= 1.3 x luc chua cam -> sung da cam (ke ca khi bi che).
                         # Do thuc 19/12: chua cam 111-112px (1.0x), da cam 156-166px (1.4-1.5x; khoi den duoi xe dai hon ban than cong)
PLUG_RUN_BASE_MAX = 1.15 # Chi hoc moc "chua cam" khi khoi den <= 1.15 x moc hien tai
TOUCH_GAP_PX = 6.0       # Khoang ho giua 2 khung <= 6px -> coi la cham
TOUCH_HOLD_SEC = 1.5     # Cham lien tuc >= 1.5s -> DA CAM DAY
RELEASE_HOLD_SEC = 1.0   # (che do cu) Mat cham lien tuc >= 1s -> bo trang thai da cam
TOUCH_DROP_TOL_SEC = 0.6 # Mat cham ngan <= 0.6s khi dang dem 1.5s khong reset bo dem
UNPLUG_GAP_PX = 8.0      # Khe ho THAT giua EVGun va Port >= 8px moi la bang chung da rut
RUN_UNPLUG_FRAC = 0.5    # Khoi den ngan con <= moc chua cam + 50% phan dai them -> bang chung da rut
UNPLUG_HOLD_SEC = 3.0    # Bang chung rut lien tuc >= 3s moi nha DA CAM (chong nhay trang thai khi dang sac)


# Day sac tu tru: luon 2 soi (xanh la + xanh duong) noi duoi EVGun ve tru EV -> bang chung bat buoc truoc khi xac nhan
WIRE_BLUE_H = (95, 130)     # Day xanh duong (do 20/12: H 103-117, S >= 90)
WIRE_GREEN_H = (40, 92)     # Day xanh la (H 45-90, S >= 70)
WIRE_BLUE_S, WIRE_GREEN_S, WIRE_V_MIN = 60, 60, 40   # 22/12: camera gan den trang - day xanh that chi S 72-80 (truoc 90/70)
CABLE_SEED_FRAC = 0.9       # Day phai bat dau trong ban kinh 0.9 x be rong xe quanh duoi EVGun (doan sat sung thuong toi mau)
CABLE_REACH_FRAC = 4.0      # Lan theo day toi 4 x be rong xe (huong ve tru)
CABLE_FULL_LEN_FRAC = 1.5   # Day dai >= 1.5 x be rong xe -> du diem do dai
CABLE_MAX_THICK_FRAC = 0.30  # Khoi mau day day > 30% be rong xe (than xe xanh) -> khong phai day
CABLE_MIN_COLOR_PX = 15
GUN_MIN_CABLE = 0.25        # EVGun khong co day (< 25%) -> vet toi tren nen / than xe, khong phai sung
CONFIRM_CONF = 0.60         # Do tin cay cam >= 60% moi xac nhan; < 60% -> CHUA XAC DINH
RUN_EXT_MIN_FRAC = 0.25     # Suy tu do dai Port: phan nho ra NGOAI khung Port >= 25% moc chua cam


BODY_OPEN_FRAC = 0.38    # Kernel mo = 38% be rong xe (toi thieu BODY_OPEN_PX)
BODY_CLOSE_FRAC = 0.30  # Kernel dong = 30% be rong xe: lap vet khuyet loa sang (sau khi da cat co EVGun)
BODY_FILL_MIN = 0.70    # Than sau khi mo < 70% dien tich bao loi -> than bi khuyet nang, dong truoc khi mo
BODY_OPEN_PX = 31       # Cat phan nho manh dinh vao vien xe (sung ~22px) khi tach than xe


NECK_WIDTH_FRAC = 0.45   # Day hep < 45% be rong trung vi -> "co" noi than xe voi EVGun nam sat duoi (do 19/12: 35/111)
NECK_ZONE_FRAC = 0.35    # Chi tim co o 35% ngoai cung moi dau (kinh lom giua xe ~45-52% -> khong cat)
NECK_REGROW_FRAC = 0.60  # Sau co phai phinh lai >= 60% (than EVGun nam ngang) moi cat


def slot_lateral_range(slot_pts: Optional[Any]):
    """(goc, truc ngang don vi, lo, hi) cua o do theo canh tren (TL->TR), mo rong GUN_SLOT_LAT_MARGIN be rong o."""
    if slot_pts is None:
        return None
    sp = np.asarray(slot_pts, np.float32).reshape(-1, 2)
    if len(sp) != 4:
        return None
    c = sp.mean(axis=0)
    top = sp[np.argsort(sp[:, 1])[:2]]
    top = top[np.argsort(top[:, 0])]
    ax = top[1] - top[0]
    nrm = float(np.linalg.norm(ax))
    if nrm < 1e-3:
        return None
    ax = ax / nrm
    proj = (sp - c) @ ax
    w = float(proj.max() - proj.min())
    return c, ax, float(proj.min()) - GUN_SLOT_LAT_MARGIN * w, float(proj.max()) + GUN_SLOT_LAT_MARGIN * w


def _within_slot_lateral(pt, rng) -> bool:
    c, ax, lo, hi = rng
    t = float((np.asarray(pt, np.float32) - c) @ ax)
    return lo <= t <= hi


def _cut_neck(contour: np.ndarray) -> np.ndarray:
    """Cat EVGun dinh vao vien xe qua 1 'co' hep: do be rong theo truc doc, tu tam ra 2 dau gap hang hep thi cat."""
    cnt = contour.reshape(-1, 2).astype(np.int32)
    x, y, w, h = cv2.boundingRect(cnt)
    m = np.zeros((h + 2, w + 2), np.uint8)
    cv2.drawContours(m, [(cnt - [x - 1, y - 1]).reshape(-1, 1, 2)], -1, 1, -1)
    (cx, cy), (rw, rh), ang = cv2.minAreaRect(cnt.astype(np.float32))
    box = cv2.boxPoints(((cx, cy), (rw, rh), ang))
    e1, e2 = box[1] - box[0], box[2] - box[1]
    u = e1 if np.linalg.norm(e1) >= np.linalg.norm(e2) else e2
    L = float(np.linalg.norm(u))
    u = u / (L + 1e-6)
    ys, xs = np.nonzero(m)
    a = np.rint((xs + x - 1 - cx) * u[0] + (ys + y - 1 - cy) * u[1]).astype(np.int32)
    lo = int(a.min())
    cnts = np.bincount(a - lo)
    mid = cnts[int(0.25 * cnts.size):int(0.75 * cnts.size) + 1]
    med = float(np.median(mid)) if mid.size else 0.0
    if med <= 0:
        return cnt
    sm = np.convolve(cnts.astype(np.float32), np.ones(3, np.float32) / 3.0, mode="same")
    nb = sm.size
    keep_lo, keep_hi = 0, nb - 1
    # Hai dau xe (35% ngoai cung): tim day hep < NECK_WIDTH_FRAC*med ma phia ngoai lai PHINH ra >= 60% (than sung nam ngang)
    zone = int(NECK_ZONE_FRAC * nb)
    thr = NECK_WIDTH_FRAC * med
    for outer, order in (("hi", range(nb - zone, nb - 3)), ("lo", range(zone - 1, 2, -1))):
        # Quet tu trong ra: day hep dau tien ma phia ngoai PHINH lai (dau nhon EVGun cung hep nhung ngoai no khong phinh)
        for j in order:
            if sm[j] >= thr:
                continue
            beyond = sm[j + 1:] if outer == "hi" else sm[:j]
            if beyond.size == 0 or float(beyond.max()) < NECK_REGROW_FRAC * med:
                continue
            k = j
            step = 1 if outer == "hi" else -1
            while 0 <= k + step < nb and sm[k + step] < sm[k] and sm[k + step] < thr:
                k += step   # truot toi day hep nhat cua co
            if outer == "hi":
                keep_hi = k - 1
            else:
                keep_lo = k + 1
            break
    if keep_lo == 0 and keep_hi == cnts.size - 1:
        return cnt
    ab = a - lo
    m2 = np.zeros_like(m)
    sel = (ab >= keep_lo) & (ab <= keep_hi)
    m2[ys[sel], xs[sel]] = 1
    cs, _ = cv2.findContours(m2, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return cnt
    big = max(cs, key=cv2.contourArea)
    if cv2.contourArea(big) < 0.5 * cv2.contourArea(cnt.reshape(-1, 1, 2)):
        return cnt
    return (big.reshape(-1, 2) + [x - 1, y - 1]).astype(np.int32)


def _clean_body_contour(contour: np.ndarray) -> np.ndarray:
    """Bo sung / day dinh sat vien xe: cat 'co' hep, mo hinh thai roi giu khoi lon nhat (than xe ~110px)."""
    cnt = _cut_neck(contour)
    x, y, w, h = cv2.boundingRect(cnt)
    sc = 4  # Lam tren mat na thu nho 4 lan cho nhanh (kernel 31px -> 8px)
    short_side = float(min(cv2.minAreaRect(cnt.astype(np.float32))[1]))
    pad = max(BODY_OPEN_PX, int(BODY_CLOSE_FRAC * short_side) + 8)
    m = np.zeros(((h + 2 * pad) // sc + 1, (w + 2 * pad) // sc + 1), np.uint8)
    cv2.drawContours(m, [((cnt - [x - pad, y - pad]) / sc).astype(np.int32).reshape(-1, 1, 2)], -1, 255, -1)
    # Kernel theo be rong xe (~38%): cat ca sung nam sat duoi xe bi Camera gop vao vien xe (sung ~28px, xe ~120px)
    ks = max(3, int(max(BODY_OPEN_PX, BODY_OPEN_FRAC * short_side)) // sc)
    k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ks, ks))
    mo = cv2.morphologyEx(m, cv2.MORPH_OPEN, k_open)
    cs, _ = cv2.findContours(mo, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    hull_a = cv2.contourArea(cv2.convexHull(cnt.reshape(-1, 1, 2))) / float(sc * sc)
    if not cs or cv2.contourArea(max(cs, key=cv2.contourArea)) < BODY_FILL_MIN * hull_a:
        # Than xe bi khuyet nang (loa sang / mat na day khoet) -> dong lap vet khuyet roi moi mo
        kc = max(3, int(BODY_CLOSE_FRAC * short_side) // sc)
        mc = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kc, kc)))
        mo = cv2.morphologyEx(mc, cv2.MORPH_OPEN, k_open)
        cs, _ = cv2.findContours(mo, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return cnt
    big = max(cs, key=cv2.contourArea)
    if cv2.contourArea(big) * sc * sc < 0.5 * cv2.contourArea(cnt.reshape(-1, 1, 2)):
        return cnt
    return (big.reshape(-1, 2) * sc + [x - pad, y - pad]).astype(np.int32)


def _car_axes(contour: np.ndarray, toward_xy: Tuple[float, float]):
    """Truc doc xe (u) huong ve phia tru sac (duoi xe), truc ngang (n), tam, chieu dai, be rong."""
    rect = cv2.minAreaRect(contour.astype(np.float32))
    (cx, cy), (w, h), ang = rect
    box = cv2.boxPoints(rect)
    e1 = box[1] - box[0]
    e2 = box[2] - box[1]
    if np.linalg.norm(e1) >= np.linalg.norm(e2):
        u = e1 / (np.linalg.norm(e1) + 1e-6); L = float(np.linalg.norm(e1)); W = float(np.linalg.norm(e2))
    else:
        u = e2 / (np.linalg.norm(e2) + 1e-6); L = float(np.linalg.norm(e2)); W = float(np.linalg.norm(e1))
    c = np.array([cx, cy], np.float32)
    if np.dot(np.array(toward_xy, np.float32) - c, u) < 0:
        u = -u
    n = np.array([-u[1], u[0]], np.float32)
    return c, u, n, L, W


def _rot_box_pts(c: np.ndarray, u: np.ndarray, n: np.ndarray, a0: float, a1: float, b0: float, b1: float) -> np.ndarray:
    """4 dinh hinh chu nhat xoay theo truc (u, n): doc tu a0..a1, ngang b0..b1 (tinh tu tam c)."""
    return np.array([c + u * a0 + n * b0, c + u * a1 + n * b0, c + u * a1 + n * b1, c + u * a0 + n * b1], np.float32)


def _poly_gap(p1: np.ndarray, p2: np.ndarray) -> float:
    """Khoang cach nho nhat giua 2 da giac loi (0 neu chong lan)."""
    p1 = p1.astype(np.float32).reshape(-1, 2)
    p2 = p2.astype(np.float32).reshape(-1, 2)
    inter, _ = cv2.intersectConvexConvex(p1, p2)
    if inter > 0:
        return 0.0
    best = 1e9
    for a, b in ((p1, p2), (p2, p1)):
        cnt = b.reshape(-1, 1, 2)
        for pt in a:
            best = min(best, abs(cv2.pointPolygonTest(cnt, (float(pt[0]), float(pt[1])), True)))
    return float(best)


def _inline_insert(gun_pts: np.ndarray, head: np.ndarray, port_ref: np.ndarray, port_poly: np.ndarray,
                   tip: Optional[np.ndarray] = None):
    """Tra ve (ok, goc lech do, khoang tia trung Port px). Huong dau sung = fitLine cac diem than gan dau (<= 45px)."""
    near = gun_pts[np.hypot(gun_pts[:, 0] - head[0], gun_pts[:, 1] - head[1]) <= INLINE_NEAR_PX]
    if len(near) < 10:
        near = gun_pts
    vx, vy, _, _ = cv2.fitLine(near.astype(np.float32).reshape(-1, 1, 2), cv2.DIST_L2, 0, 0.01, 0.01).ravel()
    d = np.array([vx, vy], np.float32)
    pc = port_ref.reshape(-1, 2).mean(axis=0)
    if float(np.dot(pc - head, d)) < 0:
        d = -d
    (_, (pw, ph), _) = cv2.minAreaRect(port_poly.astype(np.float32))
    box = cv2.boxPoints(cv2.minAreaRect(port_poly.astype(np.float32)))
    e1, e2 = box[1] - box[0], box[2] - box[1]
    pa = e1 if np.linalg.norm(e1) >= np.linalg.norm(e2) else e2
    pa = pa / (np.linalg.norm(pa) + 1e-6)
    deg = float(np.degrees(np.arccos(min(1.0, abs(float(np.dot(d, pa)))))))
    hull = port_ref.reshape(-1, 1, 2).astype(np.float32)
    # Khung EVGun CHONG LEN khung Port va sung thang hang (<= 20 do) -> tinh da cam (dau sung da vao trong Port)
    g_hull = cv2.convexHull(gun_pts.reshape(-1, 1, 2).astype(np.float32)).reshape(-1, 2)
    ov, _ = cv2.intersectConvexConvex(g_hull, port_ref.reshape(-1, 2).astype(np.float32))
    if ov > 0 and deg <= INLINE_STRAIGHT_DEG:
        pc_o = np.array(cv2.minAreaRect(port_poly.astype(np.float32))[0], np.float32)
        t_o = float(np.dot(gun_pts.reshape(-1, 2).mean(axis=0) - pc_o, np.array([-pa[1], pa[0]], np.float32))) / (min(pw, ph) + 1e-6)
        if abs(t_o) <= INLINE_BODY_T:
            return True, deg, 0.0
    nrm = np.array([-d[1], d[0]], np.float32)
    hit = None
    for t in range(0, INLINE_RAY_MAX + 1):
        for lat in (-2.0, 0.0, 2.0):
            q = head + d * t + nrm * lat
            if cv2.pointPolygonTest(hull, (float(q[0]), float(q[1])), True) >= -1.0:
                hit = float(t)
                break
        if hit is not None:
            break
    if hit is None or hit > INLINE_HIT_MAX or deg > INLINE_MAX_DEG:
        return False, deg, hit
    # CUNG HANG: diem tia trung phai o MAT DAU Port (|s| >= 0.7 nua chieu dai) - cham sat suon Port (s ~ 0..0.3) = cheo;
    # than EVGun nam ngoai dau Port (|s| >= 1.2) va lech ngang <= 1.6 be rong Port
    pc_r = np.array(cv2.minAreaRect(port_poly.astype(np.float32))[0], np.float32)
    pn = np.array([-pa[1], pa[0]], np.float32)
    half_l, pw_s = max(pw, ph) * 0.5 + 1e-6, min(pw, ph) + 1e-6
    q = head + d * hit
    s_hit = float(np.dot(q - pc_r, pa)) / half_l
    gc = gun_pts.reshape(-1, 2).mean(axis=0)
    s_g = float(np.dot(gc - pc_r, pa)) / half_l
    t_g = float(np.dot(gc - pc_r, pn)) / pw_s
    ok = abs(s_hit) >= INLINE_END_S and abs(s_g) >= INLINE_BODY_S and abs(t_g) <= INLINE_BODY_T and s_hit * s_g > 0
    if ok and tip is not None and deg > INLINE_STRAIGHT_DEG:
        # Sung nghieng > 20 do: kim lo ra nam vat DOC tren Port toi gan giua (cam cheo, kim chua vao lo) -> chua cam.
        # Sung thang hang (3-7 do) khong xet kim: kim do duoc co the chay sau vao khoi Port toi (s 0.46-0.63) khi da cam that
        s_tip = float(np.dot(np.asarray(tip, np.float32) - pc_r, pa)) / half_l
        ok = abs(s_tip) >= INLINE_END_S and s_tip * s_g > 0
    return ok, deg, hit


def wire_mask(hsv: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Mat na day xanh duong / xanh la (bool) tren vung HSV cho truoc."""
    h, sat, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    blue = (h >= WIRE_BLUE_H[0]) & (h <= WIRE_BLUE_H[1]) & (sat >= WIRE_BLUE_S) & (v >= WIRE_V_MIN)
    green = (h >= WIRE_GREEN_H[0]) & (h <= WIRE_GREEN_H[1]) & (sat >= WIRE_GREEN_S) & (v >= WIRE_V_MIN)
    return blue, green


CABLE_DS = 2   # 22/12 tang toc: tim day o nua do phan giai (day sac day >= 6px -> van ro), ~4x nhanh hon


def cable_evidence(hsv: np.ndarray, anchor_xy, car_contour: Optional[np.ndarray], car_w: float,
                   pillar_xy=None) -> Dict[str, Any]:
    """Tim day sac 2 mau xuat phat gan anchor (duoi EVGun) va chay ve tru EV.
    score = 0.55 x do dai (/ 1.5W) + 0.15 x tien ve tru + 0.30 x mau (2 mau = 1, 1 mau = 0.6: soi xanh la hay bi nhat)."""
    res = {"score": 0.0, "len_px": 0.0, "progress": 0.0, "blue_px": 0, "green_px": 0}
    H, Wf = hsv.shape[:2]
    ax, ay = float(anchor_xy[0]), float(anchor_xy[1])
    R = max(40.0, CABLE_REACH_FRAC * car_w)
    x0, y0, x1, y1 = max(0, int(ax - R)), max(0, int(ay - R)), min(Wf, int(ax + R)), min(H, int(ay + R))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return res
    ds = CABLE_DS
    blue, green = wire_mask(hsv[y0:y1:ds, x0:x1:ds])
    m = (blue | green).astype(np.uint8)
    if car_contour is not None and len(car_contour) >= 3:
        hull = np.zeros_like(m)
        cv2.fillConvexPoly(hull, cv2.convexHull(((np.asarray(car_contour).reshape(-1, 2) - [x0, y0]) / ds).astype(np.int32)), 1)
        hull = cv2.dilate(hull, np.ones((5, 5), np.uint8))
        m[hull > 0] = 0
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    if n <= 1:
        return res
    seed = np.zeros_like(m)
    cv2.circle(seed, (int(round((ax - x0) / ds)), int(round((ay - y0) / ds))),
               max(2, int(round(max(12.0, CABLE_SEED_FRAC * car_w) / ds))), 1, -1)
    ids = [k for k in np.unique(lab[(seed > 0) & (m > 0)]) if k > 0]
    keep = np.zeros(m.shape, bool)
    for k in ids:
        bx, by, bw, bh = st[k, 0], st[k, 1], st[k, 2], st[k, 3]
        sub = lab[by:by + bh, bx:bx + bw] == k
        pts = np.column_stack(np.nonzero(sub))[:, ::-1].astype(np.float32)
        rect = cv2.minAreaRect(pts)
        long_side = max(1.0, max(rect[1]) * ds)
        if st[k, cv2.CC_STAT_AREA] * ds * ds / long_side > CABLE_MAX_THICK_FRAC * car_w:
            continue   # khoi day dac (than xe xanh, vat mau) -> khong phai day
        keep[by:by + bh, bx:bx + bw] |= sub
    if not keep.any():
        return res
    py, px = np.nonzero(keep)
    px, py = px * ds + x0, py * ds + y0
    length = float(np.max(np.hypot(px - ax, py - ay)))
    prog = 0.5
    if pillar_xy is not None:
        d0 = float(np.hypot(pillar_xy[0] - ax, pillar_xy[1] - ay))
        if d0 > 1.0:
            prog = float(np.clip((d0 - float(np.min(np.hypot(px - pillar_xy[0], py - pillar_xy[1])))) / d0, 0.0, 1.0))
    nb = int(np.count_nonzero(keep & blue)) * ds * ds
    ng = int(np.count_nonzero(keep & green)) * ds * ds
    col = 1.0 if (nb >= CABLE_MIN_COLOR_PX and ng >= CABLE_MIN_COLOR_PX) else (0.6 if max(nb, ng) >= CABLE_MIN_COLOR_PX else 0.0)
    score = 0.55 * min(1.0, length / (CABLE_FULL_LEN_FRAC * car_w)) + 0.15 * prog + 0.30 * col
    res.update(score=float(score), len_px=length, progress=prog, blue_px=nb, green_px=ng)
    return res


def plug_confidence(linked: bool, align_deg: Optional[float], cable_score: float) -> float:
    """Do tin cay DA CAM tu hinh hoc (lien thong + cung hang) va day sac: 0.60 x hinh hoc + 0.40 x day."""
    if not linked:
        return 0.0
    geo = 0.6 + 0.4 * max(0.0, 1.0 - float(align_deg or 0.0) / INLINE_MAX_DEG)
    return float(0.60 * geo + 0.40 * cable_score)


def _locate_slot_core(frame: np.ndarray, car_contour: np.ndarray, toward_xy: Tuple[float, float],
                hsv: Optional[np.ndarray] = None, slot_pts: Optional[Any] = None) -> Dict[str, Any]:
    """Tra ve dict: port_poly / port_conf, gun_poly / pin_tip, touching, gap_px (toa do anh goc)."""
    out: Dict[str, Any] = {"port_poly": None, "port_conf": 0.0, "port_marker": False, "gun_poly": None, "pin_tip": None,
                           "touching": False, "gap_px": None}
    if car_contour is None or len(car_contour) < 3:
        return out
    H, Wf = frame.shape[:2]
    if hsv is None:
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    raw_contour = car_contour.reshape(-1, 2)
    car_contour = _clean_body_contour(car_contour)
    out["body_contour"] = car_contour
    c, u, n, L, W = _car_axes(car_contour, toward_xy)
    if L < 40 or W < 20:
        return out

    # ---- Vung lam viec quanh duoi xe ----
    reach = W * GUN_SEARCH_FRAC
    rear_c = c + u * (L * 0.5)
    pad = int(reach + L * REAR_OUT_FRAC + 10)
    x0, y0 = max(0, int(rear_c[0] - pad)), max(0, int(rear_c[1] - pad))
    x1, y1 = min(Wf, int(rear_c[0] + pad)), min(H, int(rear_c[1] + pad))
    if x1 - x0 < 10 or y1 - y0 < 10:
        return out
    roi = hsv[y0:y1, x0:x1]
    hch, sch, vch = roi[..., 0], roi[..., 1], roi[..., 2]
    off = np.array([x0, y0], np.float32)
    # Than xe trong ROI (dung de lay nen san va loai tru khi tim sung)
    car_mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
    cv2.drawContours(car_mask, [(car_contour.reshape(-1, 2) - off).astype(np.int32)], -1, 255, -1)
    # Nen san cuc bo (phan camera mo -> nen toi hon): nguong TUONG DOI thay vi tuyet doi
    bg_px = vch[(car_mask == 0)]
    bg_v = float(np.percentile(bg_px, 80)) if bg_px.size > 50 else 200.0
    dark = ((vch <= min(DARK_V_MAX_ABS, bg_v * GUN_V_REL)) & (sch <= DARK_S_MAX)).astype(np.uint8) * 255
    dark_port = ((vch <= bg_v * PORT_V_REL) & (sch <= PORT_S_MAX)).astype(np.uint8) * 255
    hot = (((hch <= WARM_H_LO) | (hch >= WARM_H_HI)) & (sch >= WARM_S_MIN) & (vch >= WARM_V_MIN)).astype(np.uint8) * 255
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))

    # Toa do (a, b) moi diem ROI theo truc xe
    yy = np.arange(y0, y1, dtype=np.float32)[:, None]
    xx = np.arange(x0, x1, dtype=np.float32)[None, :]
    rel_x, rel_y = xx - c[0], yy - c[1]
    a = rel_x * u[0] + rel_y * u[1]
    b = rel_x * n[0] + rel_y * n[1]

    # ---- Port: khoi toi CHAM / NHO RA mep duoi xe (kinh sau nam sau ben trong -> loai); vach mau nong chi la diem cong ----
    lat_lim = W * 0.5 * PORT_LAT_FRAC * 1.6
    rear_edge = L * 0.5
    rear_band = (a >= rear_edge - L * REAR_IN_FRAC) & (a <= rear_edge + L * REAR_OUT_FRAC) & (np.abs(b) <= lat_lim)
    cand = cv2.bitwise_and(dark_port, rear_band.astype(np.uint8) * 255)
    # Mo 5x5: bo kim manh cua cong (~3px) de khung tim chi bao KHOI cong -> "da cam" = kim sung cham khoi cong
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    hot_near = cv2.dilate(hot, np.ones((15, 15), np.uint8))
    hot_rear = (hot > 0) & (a >= rear_edge - L * 0.15) & (a <= rear_edge + L * 0.2) & (np.abs(b) <= W * 0.6)
    hot_total = int(np.count_nonzero(hot_rear))
    out["hot_px"] = hot_total
    def _scan_port(cand_img):
        """Duyet cac khoi toi ung vien Port; tra ve (port_pix, best_score, best_hot, tent_pix, tent_area)."""
        nlab, lab, stats, _ = cv2.connectedComponentsWithStats(cand_img, 8)
        port_pix = None
        tent_pix, tent_area = None, 0
        best_score = 0.0
        best_hot = 0
        for k in range(1, nlab):
            area = stats[k, cv2.CC_STAT_AREA]
            if area < PORT_MIN_AREA:
                continue
            m = lab == k
            am = a[m]
            # Khoi phai chay toi mep duoi (hoac nho ra ngoai) va phan lon nam sat mep -> khong phai kinh sau
            # Port gan tren xe: >= 30% khoi phai nam TRONG than xe (a <= mep duoi + 3% L); EVGun nam roi ngoai -> loai
            if float(np.count_nonzero(am <= rear_edge + L * 0.03)) / float(am.size) < PORT_ATTACH_FRAC:
                continue
            n_hot = int(np.count_nonzero(hot_near[m]))
            marker_ok = hot_total >= PORT_MIN_HOT and n_hot >= 25
            # Khoi toi cham mep duoi KHONG can vach mau: ung vien cong "chua xac nhan" (chi xac nhan neu sung cam vao)
            if float(am.max()) >= rear_edge - L * 0.03 and area > tent_area and float(b[m].max() - b[m].min()) >= W * PORT_MIN_SPAN_FRAC:
                tent_area, tent_pix = area, m
            span_b = float(b[m].max() - b[m].min())
            if span_b < W * PORT_MIN_SPAN_FRAC:
                continue
            edge_frac = float(np.count_nonzero(am >= rear_edge - L * 0.05)) / float(am.size)
            strict_ok = float(am.max()) >= rear_edge - L * 0.03 and edge_frac >= PORT_EDGE_FRAC
            # Vien xe co the bao ca bong do sau duoi -> mep duoi tinh lui ra sau khoi cong ~11px (xe vang 19/12).
            # Da co vach mau xac nhan thi noi: khoi chi can toi gan mep (<= 8% L) va >= 30% diem trong dai 10% L sat mep.
            edge_frac2 = float(np.count_nonzero(am >= rear_edge - L * 0.10)) / float(am.size)
            loose_ok = marker_ok and float(am.max()) >= rear_edge - L * 0.08 and edge_frac2 >= 0.30
            if not (strict_ok or loose_ok):
                continue
            # Bat buoc co vach mau nong (do/cam/vang) sat khoi; xe khong co cong chi co den hau nho (<= 63 px) -> loai
            if not marker_ok:
                continue
            score = area * (0.5 + edge_frac)
            if score > best_score:
                best_score, port_pix, best_hot = score, m, n_hot
        return port_pix, best_score, best_hot, tent_pix, tent_area

    port_pix, best_score, best_hot, tent_pix, tent_area = _scan_port(cand)
    out["port_merged"] = False
    if port_pix is None and tent_pix is None:
        # Du phong (21/12/2026, o A02 xe vang): phan quang dau sung / den xe cat khoi cong thanh nhieu manh hep
        # (moi manh < 30% be rong xe) -> noi cac manh THANG HANG theo truc ngang xe (n), khe <= 8% W, roi xet lai bang dung dieu kien cu.
        k_len = max(5, int(round(W * PORT_MERGE_FRAC)) | 1)
        ker = np.zeros((k_len, k_len), np.uint8)
        hc = k_len // 2
        cv2.line(ker, (int(round(hc - n[0] * hc)), int(round(hc - n[1] * hc))),
                 (int(round(hc + n[0] * hc)), int(round(hc + n[1] * hc))), 1, 1)
        cand_m = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, ker)
        port_pix, best_score, best_hot, tent_pix, tent_area = _scan_port(cand_m)
        out["port_merged"] = port_pix is not None or tent_pix is not None
    if port_pix is not None:
        pm = port_pix
        if best_hot >= 25:
            # Gom vach mau nong lien ke (do / cam / vang) vao khung cong
            near = cv2.dilate(port_pix.astype(np.uint8) * 255, np.ones((21, 21), np.uint8)) > 0
            pm = port_pix | ((hot > 0) & rear_band & near)
        ys_p, xs_p = np.nonzero(pm & (np.abs(b) <= lat_lim))
        p_pts = np.column_stack([xs_p + x0, ys_p + y0]).astype(np.float32)
        # Khung tim om sat KHOI cong theo huong rieng cua khoi; khoang ho tinh toi bao loi that cua khoi
        out["port_poly"] = cv2.boxPoints(cv2.minAreaRect(p_pts)).astype(np.float32)
        out["port_hull"] = cv2.convexHull(p_pts).reshape(-1, 2).astype(np.float32)
        out["port_conf"] = float(min(1.0, 0.45 + best_score / 3000.0 + min(0.3, hot_total / 2000.0)))
        out["port_marker"] = bool(hot_total >= PORT_MIN_HOT and best_hot >= 25)
    elif tent_pix is not None:
        # Cong khong thay vach mau (vung mo / vach bi che): dung tam lam dich cho sung, CHI giu neu kim sung lien thong vao
        ys_p, xs_p = np.nonzero(tent_pix & (np.abs(b) <= lat_lim) & (a >= rear_edge - L * 0.10))
        if xs_p.size >= 20:
            p_pts = np.column_stack([xs_p + x0, ys_p + y0]).astype(np.float32)
            out["port_poly"] = cv2.boxPoints(cv2.minAreaRect(p_pts)).astype(np.float32)
            out["port_hull"] = cv2.convexHull(p_pts).reshape(-1, 2).astype(np.float32)
            out["port_conf"] = 0.4
            out["port_tentative"] = True
            out["port_marker"] = False

    # ---- Do dai khoi den chay LIEN qua Port theo truc dai Port (khong gioi han be rong xe) ----
    # Dau sung va cong thiet ke dai bang nhau: khi sung cam (ke ca bi tay/day che), khoi den o Port dai ra ~2 lan.
    if out["port_poly"] is not None:
        (pcx, pcy), (pw_, ph_), _ = cv2.minAreaRect(out["port_poly"].astype(np.float32))
        pb = cv2.boxPoints(cv2.minAreaRect(out["port_poly"].astype(np.float32)))
        e1, e2 = pb[1] - pb[0], pb[2] - pb[1]
        pa = e1 if np.linalg.norm(e1) >= np.linalg.norm(e2) else e2
        pa = (pa / (np.linalg.norm(pa) + 1e-6)).astype(np.float32)
        p_long, p_short = float(max(pw_, ph_)), float(min(pw_, ph_))
        dm = ((dark_port > 0) | (dark > 0)).astype(np.uint8)
        nl_r, lb_r = cv2.connectedComponents(dm, connectivity=8)
        pm_roi = np.zeros_like(dm)
        cv2.fillPoly(pm_roi, [(out["port_poly"] - off).astype(np.int32)], 1)
        ids_r = np.unique(lb_r[(pm_roi > 0) & (dm > 0)])
        ids_r = ids_r[ids_r > 0]
        if ids_r.size:
            rs = (xx - pcx) * pa[0] + (yy - pcy) * pa[1]
            rt = (xx - pcx) * (-pa[1]) + (yy - pcy) * pa[0]
            sel = np.isin(lb_r, ids_r) & (np.abs(rt) <= max(4.0, PORT_RUN_STRIP * p_short)) & (np.abs(rs) <= PORT_RUN_MAX_MULT * p_long)
            if np.count_nonzero(sel) >= 20:
                sv = rs[sel]
                s_lo, s_hi = float(np.percentile(sv, 1)), float(np.percentile(sv, 99))
                pc_g = np.array([pcx, pcy], np.float32)
                end_lo, end_hi = pc_g + pa * s_lo, pc_g + pa * s_hi
                out_sign = 1.0 if np.linalg.norm(end_hi - c) >= np.linalg.norm(end_lo - c) else -1.0
                out["port_len"] = p_long
                out["port_run_len"] = s_hi - s_lo
                # Diem ngoai cung cua khoi den (phia xa than xe): neu sung bi che, day sac phai xuat phat quanh day
                s_out_g = s_hi if out_sign > 0 else s_lo
                out["port_run_ext"] = float(abs(s_out_g) - p_long * 0.5)
                out["run_cable_conf"] = round(cable_evidence(hsv, pc_g + pa * s_out_g, car_contour, W, toward_xy)["score"], 3)
                out["port_run"] = {"pc": pc_g, "pa": pa, "s_lo": s_lo, "s_hi": s_hi, "w": p_short, "out_sign": out_sign}

    # Thu tu uu tien: o (do bao) -> Port -> EVGun. Chua thay Port thi KHONG tim EVGun (tranh nhan vet toi tren than xe la sung)
    if out["port_poly"] is None:
        return out

    # ---- EVGun: than den thon dai NGOAI than xe, gan duoi xe; keo dai them dau kim kim loai ----
    # Loai tru theo BAO LOI than xe: vet toi suon xe (cho kinh lom bi cat) khong bi nham la EVGun
    excl = np.zeros_like(car_mask)
    cv2.fillConvexPoly(excl, cv2.convexHull((car_contour.reshape(-1, 2) - off).astype(np.int32)), 255)
    excl = cv2.dilate(excl, np.ones((5, 5), np.uint8))
    port_zone = np.zeros_like(car_mask)
    if out["port_poly"] is not None:
        cv2.fillPoly(excl, [(out["port_poly"] - off).astype(np.int32)], 255)
        excl = cv2.dilate(excl, np.ones((5, 5), np.uint8))
        cv2.fillPoly(port_zone, [(out["port_poly"] - off).astype(np.int32)], 255)
        port_zone = cv2.dilate(port_zone, np.ones((13, 13), np.uint8)) > 0
    dist_rear = np.hypot(xx - rear_c[0], yy - rear_c[1])
    gun_cand = cv2.bitwise_and(dark, cv2.bitwise_not(excl))
    gun_cand[dist_rear > reach] = 0
    nlab, lab, stats, _ = cv2.connectedComponentsWithStats(gun_cand, 8)
    target = out["port_poly"].mean(axis=0) if out["port_poly"] is not None else rear_c
    rear_lim = L * 0.5
    if slot_pts is not None:
        sp = np.asarray(slot_pts, np.float32).reshape(-1, 2)
        rear_lim = max(rear_lim, float(np.max((sp[:, 0] - c[0]) * u[0] + (sp[:, 1] - c[1]) * u[1])))
    rear_lim += GUN_MAX_BEYOND_FRAC * L
    slot_lat = slot_lateral_range(slot_pts)
    best = None
    for k in range(1, nlab):
        if stats[k, cv2.CC_STAT_AREA] < GUN_MIN_AREA:
            continue
        mk = lab == k
        pts = np.column_stack(np.nonzero(mk))[:, ::-1].astype(np.float32) + off
        (rc, (rw, rh), ra) = cv2.minAreaRect(pts)
        ln, wd = max(rw, rh), max(1.0, min(rw, rh))
        # EVGun da cam: dau sung nam trong khung Port -> phan than con lai ngan (45x29) -> noi ti le khi dinh sat Port
        stub = out["port_poly"] is not None and bool(np.any(port_zone & mk))
        if ln < GUN_MIN_LEN or ln / wd < (GUN_STUB_ASPECT if stub else GUN_MIN_ASPECT):
            continue
        # Dau gan cong nhat phai nam: ngang trong +-1.5 be rong xe (khong lay sung cua o ben canh),
        # doc khong qua mep sau o do / duoi xe + 15% chieu dai (khong lay bo cam bien / mach ben duoi)
        dd = np.hypot(pts[:, 0] - target[0], pts[:, 1] - target[1])
        hp = pts[int(np.argmin(dd))]
        ha = float((hp[0] - c[0]) * u[0] + (hp[1] - c[1]) * u[1])
        hb = float((hp[0] - c[0]) * n[0] + (hp[1] - c[1]) * n[1])
        if abs(hb) > GUN_MAX_LAT_FRAC * W or ha > rear_lim:
            continue
        if slot_lat is not None and not _within_slot_lateral(hp, slot_lat):
            continue   # vd dau day dupont module ben canh o khi xe do lech/nghieng
        d = float(dd.min())
        if best is None or d < best[0]:
            best = (d, pts, (rc, (rw, rh), ra), k)
    if best is not None and best[0] <= reach:
        _, pts, rect, kb = best
        # Do phu EVGun: noi rong tu than sung (nguong toi chat) sang vung toi vua (than nhua xam, mat ben) LIEN THONG
        loose = (dark_port > 0) & (excl == 0) & (dist_rear <= reach) & (sch <= GUN_GROW_S_MAX)
        seed = lab == kb
        nl2, lab2 = cv2.connectedComponents((loose | seed).astype(np.uint8), connectivity=8)
        ids = np.unique(lab2[seed])
        grown = np.isin(lab2, ids[ids > 0])
        # Chi noi rong DOC truc than sung (lech ngang <= GUN_GROW_LAT x be ngang than goc): tranh an lan sang bong / suon xe
        (scx, scy), (sw_, sh_), _ = rect
        sb = cv2.boxPoints(rect)
        se1, se2 = sb[1] - sb[0], sb[2] - sb[1]
        sax = se1 if np.linalg.norm(se1) >= np.linalg.norm(se2) else se2
        sax = sax / (np.linalg.norm(sax) + 1e-6)
        s_short, s_long = float(min(sw_, sh_)), float(max(sw_, sh_))
        gs = (xx - scx) * sax[0] + (yy - scy) * sax[1]
        gt = (xx - scx) * (-sax[1]) + (yy - scy) * sax[0]
        grown = grown & (np.abs(gt) <= max(6.0, GUN_GROW_LAT * s_short)) & (np.abs(gs) <= s_long * 0.5 + GUN_GROW_LONG * s_long)
        grown |= seed
        if np.count_nonzero(grown) <= GUN_GROW_MAX * np.count_nonzero(seed):
            pts = np.column_stack(np.nonzero(grown))[:, ::-1].astype(np.float32) + off
            rect = cv2.minAreaRect(pts)
        box = cv2.boxPoints(rect).astype(np.float32)
        # Dau sung = diem cua than gan CONG nhat (theo khoang cach toi da giac cong, khong phai tam)
        if out["port_poly"] is not None:
            pc = out.get("port_hull", out["port_poly"]).reshape(-1, 1, 2)
            d_all = np.array([abs(cv2.pointPolygonTest(pc, (float(q[0]), float(q[1])), True)) for q in pts[::2]])
            head = pts[::2][int(np.argmin(d_all))]
        else:
            d_all = np.hypot(pts[:, 0] - target[0], pts[:, 1] - target[1])
            head = pts[int(np.argmin(d_all))]
        aim = target if out["port_poly"] is None else out["port_poly"].mean(axis=0)
        # Kim kim loai xam: do theo TIA THANG tu dau sung trong non +-40 do huong ve cong (nét but chi ke o vuong goc -> bi loai),
        # cho phep 1 lan gap khuc (kim bi cong). Diem kim: toi hon nen trang lan can >= PIN_DARKER.
        R = PIN_MAX_LEN
        hx0, hy0 = int(max(0, head[0] - R - 2)), int(max(0, head[1] - R - 2))
        hx1, hy1 = int(min(Wf, head[0] + R + 3)), int(min(H, head[1] + R + 3))
        vsub = hsv[hy0:hy1, hx0:hx1, 2].astype(np.int16)
        bg_pin = float(np.percentile(vsub, 85)) if vsub.size else 220.0
        thr = bg_pin - PIN_DARKER
        block = np.zeros(vsub.shape, np.uint8)
        cv2.drawContours(block, [(car_contour.reshape(-1, 2) - np.array([hx0, hy0])).astype(np.int32)], -1, 1, -1)
        port_ref = out.get("port_hull", out["port_poly"]) if out["port_poly"] is not None else None
        if port_ref is not None:
            cv2.fillPoly(block, [(port_ref - np.array([hx0, hy0])).astype(np.int32)], 1)
        aim = target if port_ref is None else port_ref.mean(axis=0)

        # Than sung khong phai kim: chan cac diem cua than sung (gian 1px) de kim chi tinh tu NGOAI than sung tro di
        gun_blk = np.zeros(vsub.shape, np.uint8)
        gp = (pts - np.array([hx0, hy0], np.float32)).astype(np.int32)
        inside = (gp[:, 0] >= 0) & (gp[:, 0] < gun_blk.shape[1]) & (gp[:, 1] >= 0) & (gp[:, 1] < gun_blk.shape[0])
        gun_blk[gp[inside, 1], gp[inside, 0]] = 1
        gun_blk = cv2.dilate(gun_blk, np.ones((3, 3), np.uint8))
        okmap = (block == 0) & (gun_blk == 0) & (vsub <= thr)

        def _fan_many(starts: np.ndarray, centers: np.ndarray, max_len: int):
            """Do tia vector hoa: moi diem xuat phat x 21 goc (+-40 do) x max_len buoc, lech ngang +-1px, cho phep ho <= 2px.
            Tra ve (tip, run, start) cua tia dai nhat."""
            if max_len < 1 or len(starts) == 0:
                return None
            degs = np.radians(np.arange(-40, 41, 4, dtype=np.float32))
            ang = centers[:, None] + degs[None, :]
            d = np.stack([np.cos(ang), np.sin(ang)], -1)
            prp = np.stack([-d[..., 1], d[..., 0]], -1)
            steps = np.arange(1, max_len + 1, dtype=np.float32)
            base_p = starts[:, None, None, :] + d[:, :, None, :] * steps[None, None, :, None]
            ok = np.zeros(base_p.shape[:3], bool)
            for lat in (-1.0, 0.0, 1.0):
                q = base_p + prp[:, :, None, :] * lat
                xi = np.rint(q[..., 0]).astype(np.int32) - hx0
                yi = np.rint(q[..., 1]).astype(np.int32) - hy0
                inb = (xi >= 0) & (xi < okmap.shape[1]) & (yi >= 0) & (yi < okmap.shape[0])
                xi = np.clip(xi, 0, okmap.shape[1] - 1)
                yi = np.clip(yi, 0, okmap.shape[0] - 1)
                ok |= inb & okmap[yi, xi]
            nf = ~ok
            br = nf.copy()
            br[..., 1:] &= nf[..., :-1]
            br[..., 2:] &= nf[..., :-2]
            br[..., :2] = False
            rr = ok.shape[-1]
            first_br = np.where(br.any(-1), br.argmax(-1), rr)
            valid = ok & (np.arange(rr)[None, None, :] < first_br[..., None])
            run = np.where(valid.any(-1), rr - np.argmax(valid[..., ::-1], -1), 0)
            k = np.unravel_index(int(np.argmax(run)), run.shape)
            r_best = int(run[k])
            if r_best <= 0:
                return None
            return (starts[k[0]] + d[k[0], k[1]] * r_best).astype(np.float32), r_best, starts[k[0]]

        # Diem xuat phat: moi diem tren MAT CAT DAU SUNG (6px cuoi than sung ve phia cong), lay mau thua
        dir_aim = (aim - head) / (np.linalg.norm(aim - head) + 1e-6)
        proj = (pts[:, 0] - head[0]) * dir_aim[0] + (pts[:, 1] - head[1]) * dir_aim[1]
        cap = pts[proj >= proj.max() - 6.0]
        if len(cap) > 16:
            cap = cap[np.linspace(0, len(cap) - 1, 16).astype(int)]
        centers = np.arctan2(aim[1] - cap[:, 1], aim[0] - cap[:, 0]).astype(np.float32)
        tip, run1 = head.copy(), 0
        r1 = _fan_many(cap.astype(np.float32), centers, R)
        if r1 is not None:
            tip, run1, _ = r1
        if 3 <= run1 < R:
            # Doan 2 (kim gap khuc): tiep tuc tu diem gap, non +-40 do quanh huong ve cong
            c2 = np.array([np.arctan2(aim[1] - tip[1], aim[0] - tip[0])], np.float32)
            r2 = _fan_many(tip.reshape(1, 2).astype(np.float32), c2, R - run1)
            if r2 is not None and r2[1] >= 3:
                tip = r2[0]
        linked = False
        if port_ref is not None:
            # CHAM = than sung + kim + khoi cong LIEN THONG (8 huong) trong hanh lang giua sung va cong.
            # Khe trang du chi vai px giua kim sung va kim cong -> 2 vung tach roi -> CHUA CAM.
            conn = okmap.astype(np.uint8)
            conn[gun_blk > 0] = 1
            port_m = np.zeros_like(conn)
            cv2.fillPoly(port_m, [(port_ref - np.array([hx0, hy0])).astype(np.int32)], 1)
            conn[port_m > 0] = 1
            hp = port_ref[np.argmin(np.hypot(port_ref[:, 0] - head[0], port_ref[:, 1] - head[1]))]
            mid = (head + hp) * 0.5
            rad = float(np.hypot(*(hp - head))) * 0.5 + 12.0
            gy = np.arange(hy0, hy1, dtype=np.float32)[:, None]
            gx = np.arange(hx0, hx1, dtype=np.float32)[None, :]
            corridor = (np.hypot(gx - mid[0], gy - mid[1]) <= rad) | (gun_blk > 0) | (port_m > 0)
            conn[~corridor] = 0
            # Dong 3x3: noi khe <= 2px do diem loe sang kim loai ngay cho tiep xuc; khe ~4px giua 2 kim (chua cam) van tach
            conn = cv2.morphologyEx(conn, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
            _, lb = cv2.connectedComponents(conn, connectivity=8)
            g_ids = set(np.unique(lb[gun_blk > 0]).tolist()) - {0}
            p_ids = set(np.unique(lb[port_m > 0]).tolist()) - {0}
            linked = bool(g_ids & p_ids)
            # CUNG HANG + BAN TIA: truc dau EVGun gan song song truc dai Port va tia ban tu dau sung trung Port ngay
            # -> cham cheo vao goc Port (chua cam that) khong tinh
            al_ok, al_deg, hit = _inline_insert(pts, head, port_ref, out["port_poly"], tip)
            out["align_deg"], out["ray_hit_px"] = al_deg, hit
            linked = linked and al_ok
            if linked:
                # Dau kim = diem cham mep cong
                tip = hp.astype(np.float32) if np.hypot(*(tip - hp)) > 8 else tip
        allp = np.vstack([box, tip.reshape(1, 2)])
        gun_poly = cv2.boxPoints(cv2.minAreaRect(allp.astype(np.float32))).astype(np.float32)
        # Day sac: 2 soi xanh la / xanh duong noi DUOI EVGun (diem xa dau sung nhat) ve tru EV
        tail = pts[int(np.argmax(np.hypot(pts[:, 0] - head[0], pts[:, 1] - head[1])))]
        cab = cable_evidence(hsv, tail, car_contour, W, toward_xy)
        out["cable_conf"] = round(cab["score"], 3)
        out["cable_info"] = cab
        if cab["score"] < GUN_MIN_CABLE:
            out["gun_rejected"] = "khong co day sac"   # vet toi tren nen / than xe: khong phai EVGun
        else:
            out["gun_poly"] = gun_poly
            out["pin_tip"] = (float(tip[0]), float(tip[1]))
            out["plug_conf"] = round(plug_confidence(linked, out.get("align_deg"), cab["score"]), 3)
            out["uncertain"] = bool(linked and out["plug_conf"] < CONFIRM_CONF)
            out["linked"] = linked and out["plug_conf"] >= CONFIRM_CONF
    # Cong khong thay vach (vung mo): VAN hien (moi xe tren sa ban deu gan cong), danh dau de ve nhan rieng
    if out["port_poly"] is not None and out["gun_poly"] is not None:
        gap = _poly_gap(out["gun_poly"], out.get("port_hull", out["port_poly"]))
        out["gap_raw"] = 0.0 if out.get("linked") else float(gap)   # khe ho THAT (dung de nha trang thai da cam)
        out["gap_px"] = 0.0 if out.get("linked") else max(gap, TOUCH_GAP_PX + 0.5)
        out["touching"] = bool(out.get("linked"))
    return out



POLY_SMOOTH_KEEP = 0.65  # Giu 65% vi tri khung cu moi khung hinh (chong giat khung tim/vang)
POLY_JUMP_PX = 25.0      # Dich trung binh >= 25px -> coi la di chuyen that, khong lam muot
VOTE_WINDOW = 5          # Bo phieu theo thoi gian: hien cong / sung khi thay >= VOTE_MIN trong VOTE_WINDOW khung gan nhat
VOTE_MIN = 3


def _smooth_poly(prev: Optional[np.ndarray], new: Optional[np.ndarray]) -> Optional[np.ndarray]:
    """Tron khung moi voi khung truoc (khop thu tu dinh); dich >= POLY_JUMP_PX coi la di chuyen that -> lay khung moi."""
    if new is None:
        return prev
    n = np.asarray(new, np.float32).reshape(-1, 2)
    if prev is None:
        return n
    p = np.asarray(prev, np.float32).reshape(-1, 2)
    if p.shape != n.shape:
        return n
    best, best_d = n, 1e9
    for cand in (n, n[::-1]):
        for k in range(len(cand)):
            c = np.roll(cand, k, axis=0)
            d = float(np.mean(np.hypot(*(c - p).T)))
            if d < best_d:
                best, best_d = c, d
    if best_d >= POLY_JUMP_PX:
        return n
    return (POLY_SMOOTH_KEEP * p + (1.0 - POLY_SMOOTH_KEEP) * best).astype(np.float32)


class PlugPortTracker:
    """On dinh ket qua theo thoi gian (bo phieu 3/5 khung chong chap chon vung camera mo) va
    chot DA CAM DAY khi sung va cong cham nhau lien tuc >= TOUCH_HOLD_SEC; bo khi mat cham >= RELEASE_HOLD_SEC."""

    def __init__(self) -> None:
        self._touch_since: Dict[str, float] = {}
        self._miss_since: Dict[str, float] = {}
        self._connected: Dict[str, bool] = {}
        self._votes: Dict[str, Dict[str, List[bool]]] = {}
        self._last: Dict[str, Dict[str, Any]] = {}
        self._run_base: Dict[str, float] = {}
        self._last_touch: Dict[str, float] = {}
        self._run_plug: Dict[str, float] = {}   # Do dai khoi den o Port luc DA cam   # Do dai khoi den o Port luc CHUA cam (hoc theo tung o / tung xe)

    def stabilize(self, slot: str, loc: Dict[str, Any]) -> Dict[str, Any]:
        """Tra ve ban sao loc da on dinh: cong / sung chi hien khi du phieu; thieu 1 khung thi giu khung truoc."""
        v = self._votes.setdefault(slot, {"port": [], "gun": []})
        last = self._last.setdefault(slot, {})
        res = dict(loc)
        for key, poly_key in (("port", "port_poly"), ("gun", "gun_poly")):
            seen = loc.get(poly_key) is not None
            v[key] = (v[key] + [seen])[-VOTE_WINDOW:]
            ok = sum(v[key]) >= min(VOTE_MIN, len(v[key])) if len(v[key]) >= VOTE_MIN else False
            if seen:
                # Lam muot vi tri khung giua cac khung hinh (chong giat): dich nho -> tron 65% cu + 35% moi
                last[poly_key] = _smooth_poly(last.get(poly_key), loc.get(poly_key))
                res[poly_key] = last[poly_key]
                if key == "port":
                    last["port_hull"] = loc.get("port_hull")
                if key == "gun":
                    last["pin_tip"] = loc.get("pin_tip")
            if not ok:
                res[poly_key] = None
                if key == "port":
                    res["port_hull"] = None
                if key == "gun":
                    res["pin_tip"] = None
            elif not seen:
                res[poly_key] = last.get(poly_key)
                if key == "port":
                    res["port_hull"] = last.get("port_hull")
                if key == "gun":
                    res["pin_tip"] = last.get("pin_tip")
        if res.get("port_poly") is not None and res.get("gun_poly") is not None:
            if loc.get("gun_poly") is not None and loc.get("port_poly") is not None:
                res["gap_px"], res["touching"] = loc.get("gap_px"), bool(loc.get("touching"))
            else:   # khung nay thieu 1 ben -> giu ket luan cham cua khung truoc
                res["gap_px"], res["touching"] = last.get("gap_px"), bool(last.get("touching", False))
            last["gap_px"], last["touching"] = res["gap_px"], res["touching"]
        else:
            res["gap_px"], res["touching"] = None, False
        self._infer_plug_by_run(slot, loc, res)
        return res

    def run_unplug_evidence(self, slot: str, loc: Dict[str, Any]) -> bool:
        """Cong thuc nguoc: dang da cam ma khoi den o Port ngan lai qua NUA phan dai them luc cam -> bang chung da rut."""
        base, plug = self._run_base.get(slot), self._run_plug.get(slot)
        run_len = loc.get("port_run_len")
        if not (base and plug and run_len) or plug <= base * 1.1:
            return False
        return run_len <= base + RUN_UNPLUG_FRAC * (plug - base)

    def _infer_plug_by_run(self, slot: str, loc: Dict[str, Any], res: Dict[str, Any]) -> None:
        """Sung bi che / dinh lien voi Port: khoi den o Port dai ra >= PLUG_RUN_RATIO x moc chua cam -> da cam.
        Phan dai them (phia ngoai xe) chinh la dau sung -> ve khung EVGun o do."""
        run_len = loc.get("port_run_len")
        run = loc.get("port_run")
        if res.get("port_poly") is None or not run_len or run is None:
            return
        if res.get("touching") or self._connected.get(slot):
            self._run_plug[slot] = max(self._run_plug.get(slot, 0.0) * 0.98, run_len)   # nho do dai luc da cam
        base = self._run_base.get(slot)
        gun_seen = loc.get("gun_poly") is not None
        ratio = (run_len / base) if base else None
        if not res.get("touching") and (base is None or ratio <= PLUG_RUN_BASE_MAX) and (not gun_seen or not loc.get("touching")):
            self._run_base[slot] = run_len if base is None else 0.8 * base + 0.2 * run_len
            return
        res["run_ratio"] = ratio
        conf = 0.0
        if base and ratio >= PLUG_RUN_RATIO and float(loc.get("port_run_ext") or 0.0) >= RUN_EXT_MIN_FRAC * base:
            # 0.4 x khoi den dai ra + 0.6 x day sac o dau ngoai: khung Port phinh to (bao them bong/kinh) khong co day -> < 60%
            conf = 0.4 * min(1.0, (ratio - 1.0) / (PLUG_RUN_RATIO - 1.0)) + 0.6 * float(loc.get("run_cable_conf") or 0.0)
        if not res.get("touching"):
            res["plug_conf"] = round(conf, 3)
            if base and ratio >= PLUG_RUN_RATIO and conf < CONFIRM_CONF:
                res["uncertain"] = True
        if base and conf >= CONFIRM_CONF and not res.get("touching") and not (gun_seen and not loc.get("touching")):
            ext = run_len - base
            pa, pc, w = np.asarray(run["pa"], np.float32), np.asarray(run["pc"], np.float32), float(run["w"])
            s_out = run["s_hi"] if run["out_sign"] > 0 else run["s_lo"]
            s_in = s_out - run["out_sign"] * ext
            n = np.array([-pa[1], pa[0]], np.float32)
            a0, a1 = pc + pa * s_in, pc + pa * s_out
            res["gun_poly"] = np.array([a0 - n * w / 2, a1 - n * w / 2, a1 + n * w / 2, a0 + n * w / 2], np.float32)
            res["pin_tip"] = (float(a0[0]), float(a0[1]))
            res["touching"], res["gap_px"], res["plug_inferred"] = True, 0.0, True
            self._run_plug[slot] = max(self._run_plug.get(slot, 0.0), run_len)

    def update(self, slot: str, touching: bool, now: float, unplug_evidence: Optional[bool] = None) -> Dict[str, Any]:
        """Chot DA CAM sau TOUCH_HOLD_SEC cham (bo qua mat cham ngan <= TOUCH_DROP_TOL_SEC).
        Da cam roi thi CHI nha khi co bang chung rut ro rang (unplug_evidence=True: thay ca EVGun lan Port va khe ho that
        >= UNPLUG_GAP_PX) lien tuc >= UNPLUG_HOLD_SEC. Mat dau sung / bi che / nhieu 1-2 khung -> GIU nguyen da cam.
        unplug_evidence=None: hanh vi cu (nha sau RELEASE_HOLD_SEC mat cham)."""
        if touching:
            self._miss_since.pop(slot, None)
            self._last_touch[slot] = now
            t0 = self._touch_since.setdefault(slot, now)
            if now - t0 >= TOUCH_HOLD_SEC:
                self._connected[slot] = True
        else:
            if now - self._last_touch.get(slot, -1e9) > TOUCH_DROP_TOL_SEC:
                self._touch_since.pop(slot, None)
            if self._connected.get(slot, False):
                if unplug_evidence is None:
                    m0 = self._miss_since.setdefault(slot, now)
                    if now - m0 >= RELEASE_HOLD_SEC:
                        self._connected[slot] = False
                        self._miss_since.pop(slot, None)
                elif unplug_evidence:
                    m0 = self._miss_since.setdefault(slot, now)
                    if now - m0 >= UNPLUG_HOLD_SEC:
                        self._connected[slot] = False
                        self._miss_since.pop(slot, None)
                else:
                    self._miss_since.pop(slot, None)
        held = (now - self._touch_since[slot]) if slot in self._touch_since else 0.0
        return {"connected": self._connected.get(slot, False), "touch_held_sec": held}

    def reset(self, slot: Optional[str] = None) -> None:
        for d in (self._touch_since, self._miss_since, self._connected, self._votes, self._last, self._run_base, self._last_touch,
                  self._run_plug):
            if slot is None:
                d.clear()
            else:
                d.pop(slot, None)


YELLOW = (0, 200, 255)
PURPLE = (200, 30, 150)
GREEN = (60, 220, 60)


def draw_plug_port(frame: np.ndarray, loc: Dict[str, Any], connected: bool, charging: bool,
                   label_prefix: str = "", none_anchor: Optional[Tuple[float, float]] = None,
                   show_port: bool = True, show_gun: bool = True) -> None:
    """Ve khung tim (Port), vang (EVGun + dau kim), xanh la (da cam). Khong ve chu (nhan trang thai nam o nhan o).
    show_port / show_gun: chi an lop ve tuong ung (cong tac tren Camera)."""
    port, gun = loc.get("port_poly"), loc.get("gun_poly")
    port = None if port is None else np.asarray(port, np.float32).reshape(-1, 2)
    gun = None if gun is None else np.asarray(gun, np.float32).reshape(-1, 2)
    if port is None and gun is None and none_anchor is None:
        return   # Bo phieu tam an ca 2 khung (van giu trang thai cam) -> khong co cho neo nhan
    drawn = [p for p, on in ((port, show_port), (gun, show_gun)) if p is not None and on]
    if port is not None and show_port:
        cv2.polylines(frame, [port.astype(np.int32)], True, PURPLE, 3, cv2.LINE_AA)
    if gun is not None and show_gun:
        cv2.polylines(frame, [gun.astype(np.int32)], True, YELLOW, 3, cv2.LINE_AA)
    tip = loc.get("pin_tip") if show_gun else None
    if tip is not None:
        cv2.circle(frame, (int(tip[0]), int(tip[1])), 5, YELLOW, -1, cv2.LINE_AA)
        cv2.circle(frame, (int(tip[0]), int(tip[1])), 6, (0, 0, 0), 1, cv2.LINE_AA)
    if connected and drawn:
        # Khung xanh "da cam" ve SAU CUNG (nam tren khung tim/vang) -> trang thai PLUGGED luon nhin ro (khong con chu)
        g = cv2.boxPoints(cv2.minAreaRect(np.vstack(drawn).astype(np.float32))).astype(np.int32)
        cv2.polylines(frame, [g], True, GREEN, 4, cv2.LINE_AA)
    # Quy tac nhan toi gian (chot 21/12): KHONG ve chu canh EVGun / Port. Trang thai PLUGGED / UNPLUGGED / CHARGING
    # chi hien 1 lan o nhan o "A01 <TRANG THAI>"; do tin cay / khe ho / "chua xac dinh" chi giu trong du lieu.
    return


# ---------------------------------------------------------------------------
# 22/12/2026: Bang chung thu 2 - EVGun co DAY XANH noi lien, cham DUOI XE (khong phu thuoc huong cam)
# Truong hop that: sung cam NGANG tu ben trai, nam doc duoi xe, che gan het Port -> vien xe nuot than sung,
# _locate_slot_core khong thay ca Port lan EVGun -> bao UNPLUGGED du da cam.
# ---------------------------------------------------------------------------
WIRED_GUN_MIN_LEN_FRAC = 0.45   # than sung dai >= 45% be rong xe
WIRED_GUN_MIN_ASPECT = 2.5      # dai >= 2.5 x day
WIRED_GUN_REAR_FRAC = 0.22      # phan duoi xe = 22% chieu dai cuoi (phia tru sac)
WIRED_GUN_TOUCH_PX = 8          # cham duoi xe trong 8 px
WIRED_GUN_WIRE_PX = 18          # day xanh nam trong 18 px quanh dau ngoai cua than sung
WIRED_GUN_MIN_WIRE = 25         # >= 25 diem day xanh
WIRED_GUN_CORE_ERODE = 15       # loi than xe = vien xe co vao 15 px
WIRED_WIRE_S_MIN = 45           # do thuc 22/12: day xanh sat dau sung S 72-80 (nguong chung 90 qua chat)


def infer_wired_gun(frame: np.ndarray, car_contour: np.ndarray, toward_xy: Tuple[float, float],
                    hsv: Optional[np.ndarray] = None) -> Optional[Dict[str, Any]]:
    """Tim khoi den thon dai CHAM duoi xe va NOI voi day xanh -> sung da cam. Tra ve dict hoac None."""
    if frame is None or car_contour is None or len(car_contour) < 3:
        return None
    if hsv is None:
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    H, Wf = hsv.shape[:2]
    body = _clean_body_contour(car_contour.reshape(-1, 2))
    c, u, n, L, W = _car_axes(body, toward_xy)
    if L < 40 or W < 20:
        return None
    pad = int(0.9 * L)
    bx, by, bw, bh = cv2.boundingRect(body.reshape(-1, 1, 2).astype(np.int32))
    x0, y0 = max(0, bx - pad), max(0, by - pad)
    x1, y1 = min(Wf, bx + bw + pad), min(H, by + bh + pad)
    roi = hsv[y0:y1, x0:x1]
    sch, vch = roi[..., 1], roi[..., 2]
    bg_v = float(np.percentile(vch, 80))
    dark = ((vch <= min(DARK_V_MAX_ABS, bg_v * GUN_V_REL)) & (sch <= DARK_S_MAX)).astype(np.uint8)
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    # Day xanh trong anh nhat mau (camera gan den trang): S chi 72-80 -> nguong noi WIRED_WIRE_S_MIN
    hch = roi[..., 0]
    wire = (((hch >= WIRE_BLUE_H[0]) & (hch <= WIRE_BLUE_H[1]) & (sch >= WIRED_WIRE_S_MIN) & (vch >= WIRE_V_MIN))
            | ((hch >= WIRE_GREEN_H[0]) & (hch <= WIRE_GREEN_H[1]) & (sch >= WIRED_WIRE_S_MIN) & (vch >= WIRE_V_MIN))).astype(np.uint8)
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    along = (xx - c[0]) * u[0] + (yy - c[1]) * u[1]
    car_m = np.zeros(dark.shape, np.uint8)
    cv2.drawContours(car_m, [(body.reshape(-1, 2) - [x0, y0]).reshape(-1, 1, 2).astype(np.int32)], -1, 1, -1)
    # Bo LOI than xe (kinh sau den nam trong) -> than sung nam sat mep / loi ra ngoai khong dinh voi kinh sau
    core_m = cv2.erode(car_m, np.ones((2 * WIRED_GUN_CORE_ERODE + 1,) * 2, np.uint8))
    dark[core_m > 0] = 0
    rear = (car_m > 0) & (along >= L * (0.5 - WIRED_GUN_REAR_FRAC))
    rear_d = cv2.dilate(rear.astype(np.uint8), np.ones((2 * WIRED_GUN_TOUCH_PX + 1,) * 2, np.uint8)) > 0
    nlab, lab, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    best = None
    for k in range(1, nlab):
        if stats[k, cv2.CC_STAT_AREA] < GUN_MIN_AREA:
            continue
        mk = lab == k
        if not np.any(mk & rear_d):
            continue
        pts = np.column_stack(np.nonzero(mk))[:, ::-1].astype(np.float32)
        (rc, (rw, rh), ra) = cv2.minAreaRect(pts)
        ln, wd = max(rw, rh), max(1.0, min(rw, rh))
        if ln < WIRED_GUN_MIN_LEN_FRAC * W or ln / wd < WIRED_GUN_MIN_ASPECT:
            continue
        # dau NGOAI (xa than xe nhat) phai co day xanh
        far = pts[int(np.argmax(np.hypot(pts[:, 0] + x0 - c[0], pts[:, 1] + y0 - c[1])))]
        fx, fy = int(far[0]), int(far[1])
        r = int(max(WIRED_GUN_WIRE_PX, 0.5 * ln))   # dau nhua xam cua sung khong du toi -> dau ngoai tinh hut vao trong
        wcount = int(wire[max(0, fy - r):fy + r + 1, max(0, fx - r):fx + r + 1].sum())
        if wcount < WIRED_GUN_MIN_WIRE:
            continue
        score = ln + 0.2 * wcount
        if best is None or score > best[0]:
            box = cv2.boxPoints((rc, (rw, rh), ra)) + [x0, y0]
            best = (score, box, wcount, ln)
    if best is None:
        return None
    return {"gun_poly": best[1].astype(np.float32), "wire_px": best[2], "gun_len": float(best[3])}


GUN_SEARCH_FRAC = 0.9     # vung tim EVGun: mo rong 0.9 x be ngang xe quanh khoi den duoi xe
GUN_THICK_FRAC = 0.15     # EVGun day >= ~15% be ngang xe (bong duoi xe mong ~8-12px -> loai)
DARK_GUN_GRAY = 70
REAR_EXT_FRAC = 0.12      # keo dai vung xe ve phia duoi 12% chieu dai (bu can sau bi mat na AI cat)
DARK_SPLIT_GRAY = 75     # diem "den" cua Port / than sung (san ~140, xe bac/xanh > 90)
PORT_W_MAX_FRAC = 0.28   # do day dai Port <= 28% be ngang xe (truoc: lay ca vung den do -> khung Port 71px)
GUN_LEFT_ONLY = True      # sung sac mac dinh luon cam ben TRAI xe (phia trai anh)
GUN_SCAN_MAX_FRAC = 0.9   # quet phan den tho ra toi da 0.9 x be ngang xe
GUN_GAP_PX = 10.0         # cho phep dut den ngan <= 10px (loa / vach tren than sung)
REAR_BAND_FRAC = 0.20     # vung duoi xe dung do mep trai / phai that (20% cuoi chieu dai xe)
GUN_OUT_MIN_FRAC = 0.12   # 23/12: ha 0.15 -> 0.12 (bu buoc roi rac 2px tai A04: 0.14 vs 0.16; mau chua cam <= 0.115)
GUN_DARK_MEAN = 95.0      # doan ngoai xe phai den: sung that xam 52-83; den hau cam / mep can sang hon


def _seg_rect(pc, pa, s0, s1, w):
    n = np.array([-pa[1], pa[0]], np.float32)
    a0, a1 = pc + pa * s0, pc + pa * s1
    return np.array([a0 - n * w / 2, a1 - n * w / 2, a1 + n * w / 2, a0 + n * w / 2], np.float32)


def _split_by_line(out, car_contour, frame=None):
    """Tach theo DUONG GIUA khoi den: doan trong khung xe = Port, doan tho ra ngoai = EVGun. None neu duong giua
    khong cat qua xe (vd sung nam ngang ngay duoi mep duoi xe)."""
    run = out["port_run"]
    pc, pa = np.asarray(run["pc"], np.float32), np.asarray(run["pa"], np.float32)
    pa = pa / max(1e-6, float(np.hypot(*pa)))
    s_lo, s_hi = float(run["s_lo"]), float(run["s_hi"])
    cw = max(float(out.get("car_w") or 0.0), 60.0)
    w = min(max(6.0, float(run["w"])), PORT_W_MAX_FRAC * cw)
    # 22/12 (hinh nguoi dung ve): Port = doan dai den NAM TRONG BE NGANG XE (chieu ngang than xe), EVGun = doan VUOT
    # ra ngoai CANH BEN xe. Dung toa do ngang theo truc xe (khong dung mat na - mat na hay cat mat can sau).
    cpts = np.asarray(car_contour, np.float32).reshape(-1, 2)
    (ccx, ccy), (ra, rb), rang = cv2.minAreaRect(cpts)
    Lc = max(ra, rb)
    th = np.deg2rad(rang if ra >= rb else rang + 90.0)
    ax_u = np.array([np.cos(th), np.sin(th)], np.float32)     # truc DOC xe
    nrm = np.array([-np.sin(th), np.cos(th)], np.float32)      # truc NGANG xe
    c0 = np.array([ccx, ccy], np.float32)
    if float(np.dot(pc - c0, ax_u)) < 0:
        ax_u = -ax_u                                           # huong ve phia DUOI xe (noi co Port)
    # 22/12 (yeu cau nguoi dung): MEP TRAI / PHAI THAT cua xe o VUNG DUOI (20% cuoi chieu dai) - khong dung +-W/2 cua hinh
    # chu nhat xoay (xe nghieng / duoi hep -> khung thua ben trai nuot mat doan sung). Ngoai mep that = EVGun.
    rel = cpts - c0
    along, lat = rel @ ax_u, rel @ nrm
    rear = along >= along.max() - REAR_BAND_FRAC * Lc
    lat_r = lat[rear] if int(rear.sum()) >= 3 else lat
    lat_lo, lat_hi = float(lat_r.min()) - 2.0, float(lat_r.max()) + 2.0
    ss = np.linspace(s_lo, s_hi, 80)
    t_lat = ((pc + pa * ss[:, None]) - c0) @ nrm
    ins = (t_lat >= lat_lo) & (t_lat <= lat_hi)
    if not ins.any():
        return None
    idx = np.where(ins)[0]
    p0, p1 = ss[idx[0]], ss[idx[-1]]
    out = dict(out)
    out["port_poly"] = _seg_rect(pc, pa, p0, p1, w)
    nvec = np.array([-pa[1], pa[0]], np.float32)

    def gray_at(q):
        if frame is None:
            return 0.0
        x, y = int(round(q[0])), int(round(q[1]))
        if 0 <= x < frame.shape[1] and 0 <= y < frame.shape[0]:
            b, g, r = frame[y, x][:3]
            return 0.114 * float(b) + 0.587 * float(g) + 0.299 * float(r)
        return 255.0

    def dark_extent(edge_s, sign):
        """22/12 (yeu cau nguoi dung): DO PHAN DEN THO RA NGOAI mep xe that: di tu mep ra ngoai theo duong giua dai den,
        moi buoc lay TRUNG VI xam theo be day dai; dem den LIEN TUC (< GUN_DARK_MEAN, cho dut ngan <= GUN_GAP_PX do loa)."""
        if frame is None:
            return 0.0
        offs = np.linspace(-0.5 * w, 0.5 * w, 7)   # toan be day dai: than sung hay nam LECH duong giua
        ext, gap, step = 0.0, 0.0, 2.0
        max_len = GUN_SCAN_MAX_FRAC * cw
        d = step
        while d <= max_len:
            c = pc + pa * (edge_s + sign * d)
            g = float(np.percentile([gray_at(c + nvec * o) for o in offs], 25))
            if g < GUN_DARK_MEAN:
                ext, gap = d, 0.0
            else:
                gap += step
                if gap > GUN_GAP_PX:
                    break
            d += step
        return ext

    best = None
    for edge, sign in ((p0, -1.0), (p1, 1.0)):
        # 22/12 (quy tac nguoi dung): EVGun LUON cam o BEN TRAI xe (phia trai anh camera) -> chi do phia co x giam
        if GUN_LEFT_ONLY and float(pa[0]) * sign >= 0.0:
            continue
        ext = dark_extent(edge, sign)
        if best is None or ext > best[1]:
            best = (edge, ext, sign)
    out["gun_out_px"] = float(best[1]) if best else 0.0
    out["gun_out_ratio"] = round(out["gun_out_px"] / max(cw, 1.0), 3)   # ti le THO RA / be ngang xe
    if best is not None and out["gun_out_ratio"] >= GUN_OUT_MIN_FRAC:
        edge, ext, sign = best
        best = (min(edge, edge + sign * ext), max(edge, edge + sign * ext), edge)
    else:
        best = None
    if best is not None:
        out["gun_poly"] = _seg_rect(pc, pa, best[0], best[1], w)
        t = pc + pa * best[2]
        out["pin_tip"] = (float(t[0]), float(t[1]))
        out["gun_from_run"] = True
    elif out.get("gun_poly") is not None:
        out["gun_poly"], out["pin_tip"] = None, None
    return out


def _split_by_area(out, car_contour, frame):
    """Du phong: tach theo VUNG diem den trong khoi den - den TRONG xe = Port, den NGOAI xe giap xe = EVGun."""
    run = out["port_run"]
    pc, pa = np.asarray(run["pc"], np.float32), np.asarray(run["pa"], np.float32)
    pa = pa / max(1e-6, float(np.hypot(*pa)))
    s_lo, s_hi, w = float(run["s_lo"]), float(run["s_hi"]), max(8.0, float(run["w"]))
    H, W = frame.shape[:2]
    rect = _seg_rect(pc, pa, s_lo - 4, s_hi + 4, w + 8)
    x0, y0 = np.floor(rect.min(0)).astype(int); x1, y1 = np.ceil(rect.max(0)).astype(int)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1 + 1), min(H, y1 + 1)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return out
    off = np.array([x0, y0], np.float32)
    rm = np.zeros((y1 - y0, x1 - x0), np.uint8); cv2.fillPoly(rm, [(rect - off).astype(np.int32)], 1)
    cm = np.zeros_like(rm)
    cv2.drawContours(cm, [(np.asarray(car_contour, np.float32).reshape(-1, 2) - off).astype(np.int32).reshape(-1, 1, 2)], -1, 1, -1)
    # Mat na AI hay CAT MAT can sau (sung cam sat can) -> vung xe = them dai BE NGANG xe keo dai ve phia duoi
    (ccx, ccy), (ra, rb), rang = cv2.minAreaRect(np.asarray(car_contour, np.float32).reshape(-1, 2))
    Lc, Wc = max(ra, rb), min(ra, rb)
    th = np.deg2rad(rang if ra >= rb else rang + 90.0)
    u = np.array([np.cos(th), np.sin(th)], np.float32)
    if float(np.dot(pc - np.array([ccx, ccy], np.float32), u)) < 0:
        u = -u                                      # u huong ve phia DUOI xe (noi co khoi den)
    n = np.array([-u[1], u[0]], np.float32)
    c0 = np.array([ccx, ccy], np.float32)
    ext = [c0 + u * (Lc / 2 - 0.10 * Lc) + n * Wc / 2, c0 + u * (Lc / 2 + REAR_EXT_FRAC * Lc) + n * Wc / 2,
           c0 + u * (Lc / 2 + REAR_EXT_FRAC * Lc) - n * Wc / 2, c0 + u * (Lc / 2 - 0.10 * Lc) - n * Wc / 2]
    cv2.fillPoly(cm, [(np.array(ext, np.float32) - off).astype(np.int32)], 1)
    g = cv2.GaussianBlur(cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), (3, 3), 0)
    dark = (g < DARK_SPLIT_GRAY).astype(np.uint8) & rm
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cw = max(float(out.get("car_w") or 0.0), 60.0)
    port_m = dark & cm
    gun_m = cv2.morphologyEx(dark & (1 - cm), cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))   # bo ria bong mong

    def big(mk, min_area):
        n, lab, st, _ = cv2.connectedComponentsWithStats(mk)
        if n <= 1:
            return None
        k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
        return (lab == k).astype(np.uint8) if st[k, cv2.CC_STAT_AREA] >= min_area else None

    pm, gm = big(port_m, 0.01 * cw * cw), big(gun_m, GUN_OUT_MIN_FRAC * cw * 8.0)
    out = dict(out)
    if pm is not None:
        out["port_poly"] = cv2.boxPoints(cv2.minAreaRect(cv2.findNonZero(pm).astype(np.float32))) + off
    if gm is not None:
        touch = cv2.dilate(gm, np.ones((11, 11), np.uint8)) & cm
        if touch.any():
            out["gun_poly"] = cv2.boxPoints(cv2.minAreaRect(cv2.findNonZero(gm).astype(np.float32))) + off
            ty, tx = np.nonzero(touch)
            out["pin_tip"] = (float(tx.mean() + x0), float(ty.mean() + y0))
            out["gun_from_run"] = True
            return out
    if out.get("gun_poly") is not None:
        out["gun_poly"], out["pin_tip"] = None, None
    return out


def split_run_by_body(out, car_contour, frame=None):
    """22/12/2026 (quy tac nguoi dung): khoi den duoi xe = Port (phan TRONG khung xe da khoa) + EVGun (phan THO RA NGOAI
    khung xe khi cam). Uu tien tach theo duong giua; duong giua khong cat qua xe -> tach theo vung diem den."""
    if out.get("port_run") is None or car_contour is None or out.get("port_poly") is None:
        return out
    try:
        r = _split_by_line(out, car_contour, frame)
        if r is not None:
            return r
        if frame is not None:
            return _split_by_area(out, car_contour, frame)
    except Exception:
        pass
    return out


def smooth_display_poly(prev, new, alpha=0.25, dead_px=3.0, jump_px=30.0):
    """Lam muot khung hien thi (viền xanh xac nhan khong rung): lech < dead_px giu nguyen; > jump_px nhay theo."""
    if new is None:
        return None
    n = np.asarray(new, np.float32).reshape(-1, 2)
    if prev is None:
        return n
    p = np.asarray(prev, np.float32).reshape(-1, 2)
    if p.shape != n.shape:
        return n
    best, bd = n, 1e9
    for cand in (n, n[::-1]):
        for k in range(len(cand)):
            c = np.roll(cand, k, axis=0)
            d = float(np.mean(np.hypot(*(c - p).T)))
            if d < bd:
                best, bd = c, d
    if bd < dead_px:
        return p
    if bd > jump_px:
        return best
    return (1 - alpha) * p + alpha * best


GUN_ON_BODY_MAX = 0.50   # khung EVGun >= 50% nam TRONG than xe (khung da khoa) -> nhieu (kinh / duoi xe), bo: sung that nam NGOAI xe


def _drop_gun_on_body(out, car_contour):
    g = out.get("gun_poly")
    if g is None or car_contour is None:
        return out
    try:
        gp = np.asarray(g, np.float32).reshape(-1, 2)
        cc = np.asarray(car_contour, np.float32).reshape(-1, 1, 2)
        # lay mau luoi diem trong khung sung, dem ti le nam trong than xe (co lui 4px de dau sung cam vao duoi xe van hop le)
        x0, y0 = gp.min(0); x1, y1 = gp.max(0)
        xs, ys = np.meshgrid(np.linspace(x0, x1, 9), np.linspace(y0, y1, 9))
        pts = np.stack([xs.ravel(), ys.ravel()], 1)
        inside_g = [cv2.pointPolygonTest(gp.reshape(-1, 1, 2), (float(px), float(py)), False) >= 0 for px, py in pts]
        on_body = [cv2.pointPolygonTest(cc, (float(px), float(py)), True) > 0.0 for px, py in pts]
        n = sum(inside_g)
        if n and sum(a and b for a, b in zip(inside_g, on_body)) / n >= GUN_ON_BODY_MAX:
            out = dict(out)
            out["gun_poly"], out["pin_tip"], out["gun_on_body"] = None, None, True
            if out.get("touching") and not out.get("plug_inferred"):
                out["touching"] = False
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# 23/12/2026: Ho tro bo tro dau sac dan bang mau vang chanh (ban demo truc tiep).
# Giu nguyen 100% duong nhan dien dai toi goc cho dau sac den; khi phat hien
# bang vang chanh (H 26..44, S 38..165, V 115..250 — tach biet han than xe vang
# dong H~23, S~183) kem dau co nhiet den ben trai o vung duoi-trai xe, kiem tra
# cau tiep xuc toi lien mach sang cong sac de chot CAM / RUT on dinh ca vung mo.
TAPE_HSV_LO = (26, 38, 115)
TAPE_HSV_HI = (44, 165, 250)
TAPE_W_RANGE = (20, 95)
TAPE_H_RANGE = (11, 52)
TAPE_AREA_RANGE = (200, 3200)
TAPE_FERRULE_DARK_DELTA = 32.0   # dau co nhiet den ben trai bang vang toi hon nen >= 32
TAPE_PORT_DARK_DELTA = 32.0      # cau cong sac den ben phai bang vang toi hon nen >= 32
TAPE_BRIDGE_BINS = 8             # 8 o x 4px = 32px ben phai bang vang
TAPE_BRIDGE_MIN_DARK = 6         # >= 6/8 o toi lien tuc (va >= 2/3 o sat mep) -> DA CAM
TAPE_CAR_DX_MAX = 34.0           # mep phai bang vang cach mep trai duoi xe <= 34px


def _apply_yellow_tape_plug(
    out: Dict[str, Any],
    frame: np.ndarray,
    car_contour: np.ndarray,
    hsv: Optional[np.ndarray],
    slot_pts: Optional[Any],
) -> Dict[str, Any]:
    """Ho tro bo tro dau sac dan bang vang chanh (khong anh huong dau sac den goc)."""
    if frame is None or car_contour is None or frame.size == 0:
        return out
    H, Wf = frame.shape[:2]
    if H < 200 or Wf < 300:
        return out
    cpts = np.asarray(car_contour, np.float32).reshape(-1, 2)
    if len(cpts) < 3:
        return out

    cx_car = float(0.5 * (cpts[:, 0].min() + cpts[:, 0].max()))
    cy_min_car, cy_max_car = float(cpts[:, 1].min()), float(cpts[:, 1].max())
    car_h = max(1.0, cy_max_car - cy_min_car)
    cw = max(float(out.get("car_w") or 0.0), float(cpts[:, 0].max() - cpts[:, 0].min()), 60.0)

    # Vung tim kiem hep quanh nua duoi va ben trai o do / xe (chay rat nhanh, < 1 ms/o)
    if slot_pts is not None:
        sp = np.asarray(slot_pts, np.float32).reshape(-1, 2)
        sx0, sy0 = float(sp[:, 0].min()), float(sp[:, 1].min())
        sx1, sy1 = float(sp[:, 0].max()), float(sp[:, 1].max())
        sw, sh = max(1.0, sx1 - sx0), max(1.0, sy1 - sy0)
        rx0 = int(max(0, np.floor(sx0 - 0.45 * sw)))
        rx1 = int(min(Wf, np.ceil(cx_car + 0.35 * cw)))
        ry0 = int(max(0, np.floor(sy0 + 0.38 * sh)))
        ry1 = int(min(H, np.ceil(max(sy1 + 0.25 * sh, cy_max_car + 50.0))))
    else:
        rx0 = int(max(0, np.floor(cpts[:, 0].min() - 1.5 * cw)))
        rx1 = int(min(Wf, np.ceil(cx_car + 0.35 * cw)))
        ry0 = int(max(0, np.floor(cy_max_car - max(90.0, 0.45 * car_h))))
        ry1 = int(min(H, np.ceil(cy_max_car + 60.0)))
    if rx1 - rx0 < 30 or ry1 - ry0 < 24:
        return out

    hsv_roi = hsv[ry0:ry1, rx0:rx1] if hsv is not None else cv2.cvtColor(frame[ry0:ry1, rx0:rx1], cv2.COLOR_BGR2HSV)
    gray_full = None
    ym = cv2.inRange(hsv_roi, TAPE_HSV_LO, TAPE_HSV_HI)
    if int(np.count_nonzero(ym)) < TAPE_AREA_RANGE[0]:
        # Kiem tra nhanh: vung duoi-trai xe co phai nen san trang sach (khong bi tay che) khong
        if out.get("port_poly") is None and out.get("run_car_ratio") is None:
            rear_y = int(round(cy_max_car - min(45.0, 0.22 * car_h)))
            cl_pts = cpts[np.abs(cpts[:, 1] - rear_y) <= 40.0]
            car_left = int(round(float(cl_pts[:, 0].min()))) if len(cl_pts) else int(round(float(cpts[:, 0].min())))
            qx0, qx1 = max(0, car_left - 65), max(1, car_left - 8)
            qy0, qy1 = max(0, rear_y - 25), min(H, rear_y + 25)
            if qx1 - qx0 >= 15 and qy1 - qy0 >= 15:
                q_hsv = hsv[qy0:qy1, qx0:qx1] if hsv is not None else cv2.cvtColor(frame[qy0:qy1, qx0:qx1], cv2.COLOR_BGR2HSV)
                if float(np.median(q_hsv[..., 1])) <= 24.0 and float(np.median(q_hsv[..., 2])) >= 120.0:
                    out = dict(out)
                    out["rear_left_clear"] = True
        return out

    ym = cv2.morphologyEx(ym, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    ym = cv2.morphologyEx(ym, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    nlab, _, stats, _ = cv2.connectedComponentsWithStats(ym, 8)
    if nlab <= 1:
        return out

    # Chi xam hoa dai quanh ROI de tiet kiem CPU
    gx0, gy0 = max(0, rx0 - 80), max(0, ry0 - 80)
    gx1, gy1 = min(Wf, rx1 + 120), min(H, ry1 + 80)
    gray_sub = cv2.cvtColor(frame[gy0:gy1, gx0:gx1], cv2.COLOR_BGR2GRAY)

    best = None
    for k in range(1, nlab):
        bx, by, bw, bh, area = [int(v) for v in stats[k]]
        if not (TAPE_W_RANGE[0] <= bw <= TAPE_W_RANGE[1] and TAPE_H_RANGE[0] <= bh <= TAPE_H_RANGE[1]):
            continue
        if not (TAPE_AREA_RANGE[0] <= area <= TAPE_AREA_RANGE[1]):
            continue
        asp = bw / float(max(1, bh))
        fill = area / float(max(1, bw * bh))
        if not (1.05 <= asp <= 3.0 and fill >= 0.42):
            continue
        x, y = bx + rx0, by + ry0
        cx_t, cy_t = x + 0.5 * bw, y + 0.5 * bh
        x_right = x + bw

        # Bang vang phai o vung duoi xe & nam ben TRAI truc giua xe (khong lay than xe o Slot 1)
        if car_h >= 180.0:
            if not (cy_max_car - 0.38 * car_h <= cy_t <= cy_max_car + 40.0):
                continue
        else:
            if not (cy_min_car - 15.0 <= cy_t <= cy_max_car + 40.0):
                continue
        if cx_t >= cx_car - 0.12 * cw:
            continue

        near_y = cpts[np.abs(cpts[:, 1] - cy_t) <= 40.0]
        car_left = float(near_y[:, 0].min()) if len(near_y) else float(cpts[:, 0].min())
        car_right = float(near_y[:, 0].max()) if len(near_y) else float(cpts[:, 0].max())
        # Dau trai bang vang phai tho ra ngoai / sat mep trai xe (tranh vet phan quang ben trong than xe)
        if x > car_left + 12.0:
            continue
        dx_car = car_left - float(x_right)
        # Bang vang o o ke ben se co dx_car < -cw hoac > 2.2*cw -> loai
        if dx_car < -0.55 * cw or dx_car > 2.0 * cw:
            continue

        # Nen sang cuc bo quanh bang vang
        ly0, ly1 = max(0, int(cy_t) - 70 - gy0), min(gray_sub.shape[0], int(cy_t) + 70 - gy0)
        lx0, lx1 = max(0, x - 70 - gx0), min(gray_sub.shape[1], x_right + 90 - gx0)
        bg_patch = gray_sub[ly0:ly1, lx0:lx1]
        if bg_patch.size < 100:
            continue
        bg_g = float(np.percentile(bg_patch, 85))
        if bg_g < 100.0:
            continue

        # 1) Kiem tra bat buoc: dau co nhiet DEN ben TRAI bang vang (phia day sac)
        fy0, fy1 = max(0, int(cy_t) - 6 - gy0), min(gray_sub.shape[0], int(cy_t) + 7 - gy0)
        fx0, fx1 = max(0, x - 18 - gx0), max(1, x - 2 - gx0)
        if fx1 - fx0 < 4 or fy1 - fy0 < 4:
            continue
        left_med = float(np.median(gray_sub[fy0:fy1, fx0:fx1]))
        if left_med > bg_g - TAPE_FERRULE_DARK_DELTA:
            continue

        # 2) Kiem tra cau tiep xuc DEN lien tuc ben PHAI bang vang (cong sac DuPont o duoi xe)
        r_dark = 0
        first_dark = 0
        for idx_b in range(TAPE_BRIDGE_BINS):
            bx0 = x_right + 2 + idx_b * 4 - gx0
            bx1 = bx0 + 4
            if bx0 < 0 or bx1 > gray_sub.shape[1]:
                break
            b_med = float(np.median(gray_sub[fy0:fy1, bx0:bx1]))
            if b_med <= bg_g - TAPE_PORT_DARK_DELTA:
                r_dark += 1
                if idx_b < 3:
                    first_dark += 1

        plugged = (
            (-0.48 * cw <= dx_car <= TAPE_CAR_DX_MAX)
            and r_dark >= TAPE_BRIDGE_MIN_DARK
            and first_dark >= 2
        )
        # Uu tien bang vang da cam va gan mep trai xe nhat
        score = (1000.0 if plugged else 0.0) - abs(dx_car) + 0.05 * area
        if best is None or score > best[0]:
            best = (score, x, y, bw, bh, cy_t, dx_car, car_left, car_right, plugged, r_dark, bg_g)

    if best is None:
        return out

    _, x, y, bw, bh, cy_t, dx_car, car_left, car_right, plugged, r_dark, _ = best
    x_right = x + bw
    gun_x0 = max(0.0, float(x - 16))
    gun_poly = np.array(
        [[gun_x0, float(y)], [float(x_right), float(y)], [float(x_right), float(y + bh)], [gun_x0, float(y + bh)]],
        dtype=np.float32,
    )
    out = dict(out)
    out["yellow_tape_plug"] = True
    out["yellow_tape_bridge"] = int(r_dark)
    out["gun_poly"] = gun_poly
    out["pin_tip"] = (float(x_right), float(cy_t))

    if plugged:
        # Giu port_poly goc neu nam dung hang; nguoc lai (vd vung mo A03) tao port_poly om sat cong sac
        keep_port = False
        if out.get("port_poly") is not None:
            pp = np.asarray(out["port_poly"], np.float32).reshape(-1, 2)
            if abs(float(pp[:, 1].mean()) - cy_t) <= 35.0:
                keep_port = True
        if not keep_port:
            px0 = float(x_right)
            px1 = float(min(Wf - 1.0, max(car_right, px0 + max(48.0, 0.72 * cw))))
            out["port_poly"] = np.array(
                [[px0, float(y)], [px1, float(y)], [px1, float(y + bh)], [px0, float(y + bh)]],
                dtype=np.float32,
            )
            out["port_conf"] = max(float(out.get("port_conf") or 0.0), 0.75)
        port_right = float(np.asarray(out["port_poly"], np.float32).reshape(-1, 2)[:, 0].max())
        total_span = max(port_right - gun_x0, 1.25 * cw)
        out["port_run_len"] = float(total_span)
        out["run_car_ratio"] = float(max(1.25, total_span / max(cw, 60.0)))
        out["gun_out_px"] = float(max(0.0, float(x_right) - gun_x0))
        out["gun_out_ratio"] = round(out["gun_out_px"] / max(cw, 60.0), 3)
        out["gun_from_run"] = True
        out["touching"] = True
        out["gap_px"] = 0.0
        out["gap_raw"] = 0.0
        out["plug_inferred"] = True
        out["plug_conf"] = max(float(out.get("plug_conf") or 0.0), 0.85)
    else:
        gap = float(max(12.0, dx_car))
        out["touching"] = False
        out["plug_inferred"] = False
        out["gun_from_run"] = False
        out["gap_raw"] = gap
        out["gap_px"] = gap
        cur_rcr = out.get("run_car_ratio")
        out["run_car_ratio"] = float(min(float(cur_rcr), 0.55)) if cur_rcr is not None else 0.50
    return out


def locate_slot(frame: np.ndarray, car_contour: np.ndarray, toward_xy: Tuple[float, float],
                hsv: Optional[np.ndarray] = None, slot_pts: Optional[Any] = None) -> Dict[str, Any]:
    """Tra ve dict: port_poly / port_conf, gun_poly / pin_tip, touching, gap_px (toa do anh goc).
    22/12/2026: neu khong thay Port/EVGun cham nhau -> bo sung bang chung 'sung co day xanh cham duoi xe'."""
    out = _locate_slot_core(frame, car_contour, toward_xy, hsv, slot_pts=slot_pts)
    out = _restrict_to_slot_zone(out, slot_pts)
    out = _drop_gun_on_body(out, car_contour)
    # 22/12/2026 (quy tac nguoi dung): do dai khoi den o Port so voi BE NGANG XE (moc co dinh, khong can hoc)
    try:
        _b = _clean_body_contour(np.asarray(car_contour).reshape(-1, 2))
        _c, _u, _n, _L, _W = _car_axes(_b, toward_xy)
        out["car_w"] = float(_W)
    except Exception:
        out["car_w"], _L = None, None
    # Trinh tu nguoi dung: khung xe (da khoa) -> Port PHAI nam o phan DUOI xe (phia tru sac) -> roi moi xet EVGun
    if out.get("port_poly") is not None and _L:
        pc = np.mean(np.asarray(out["port_poly"], np.float32).reshape(-1, 2), axis=0)
        out["port_along"] = float(np.dot(pc - _c, _u)) / (_L / 2.0)
        if out["port_along"] < PORT_REAR_MIN:
            for k in ("port_poly", "port_run_len", "port_run"):
                out[k] = None
            out["touching"], out["port_not_rear"] = False, True
    out = split_run_by_body(out, car_contour, frame)
    rl, cw = out.get("port_run_len"), out.get("car_w")
    if rl and cw and out.get("port_poly") is not None:
        out["run_car_ratio"] = float(rl) / cw
        if out["run_car_ratio"] >= RUN_PLUG_CAR_FRAC:
            # khoi den Port noi dai LIEN MACH >= be ngang xe = sung thang hang dang cam (uu tien hon kiem tra goc)
            out["touching"], out["gap_px"], out["plug_inferred"] = True, 0.0, True
    # 23/12/2026: bo tro dau sac dan bang vang chanh (khong tac dong mau dau sac den goc)
    out = _apply_yellow_tape_plug(out, frame, car_contour, hsv, slot_pts)
    # 22/12/2026 (quy tac nguoi dung): CHAM thoi chua du - khoi den sung phai THANG HANG noi dai khoi den Port
    if out.get("touching") and not out.get("plug_inferred") and out.get("gun_poly") is not None and out.get("port_poly") is not None:
        if not gun_port_inline(out["gun_poly"], out["port_poly"]):
            out["touching"] = False
            out["not_inline"] = True
    if out.get("touching"):
        return out
    if out.get("run_car_ratio") is not None:
        return out   # da do duoc dai den o Port -> quyet dinh theo ti le; bo du phong "sung co day" (~18 ms/o)
    wg = infer_wired_gun(frame, car_contour, toward_xy, hsv)
    if wg is not None and out.get("port_poly") is not None and not gun_port_inline(wg["gun_poly"], out["port_poly"]):
        wg = None   # sung co day nhung KHONG thang hang voi Port -> chua cam
    if wg is not None and in_slot_zone(np.asarray(wg["gun_poly"]).mean(axis=0), slot_pts):
        out["gun_poly"] = wg["gun_poly"]
        out["touching"] = True
        out["gap_px"] = 0.0
        out["plug_inferred"] = True
        out["plug_conf"] = max(float(out.get("plug_conf") or 0.0), 0.75)
        out["wired_gun"] = True
    return out


SLOT_ZONE_LAT = 0.20     # Port/EVGun: tam phai nam trong o +-20% be rong ...
SLOT_ZONE_TOP = 0.10     # ... tren toi da 10% chieu cao o
SLOT_ZONE_BOTTOM = 0.35  # ... duoi (phia tru sac) toi da 35% chieu cao o


def in_slot_zone(pt, slot_pts) -> bool:
    """22/12/2026: Port / EVGun chi o GAN o dang xet (khong keo ra module / day ngoai o)."""
    if slot_pts is None or pt is None:
        return True
    sp = np.asarray(slot_pts, np.float32).reshape(-1, 2)
    if len(sp) != 4:
        return True
    x0, y0 = sp.min(axis=0); x1, y1 = sp.max(axis=0)
    w, h = float(x1 - x0), float(y1 - y0)
    x, y = float(pt[0]), float(pt[1])
    return (x0 - SLOT_ZONE_LAT * w <= x <= x1 + SLOT_ZONE_LAT * w) and (y0 - SLOT_ZONE_TOP * h <= y <= y1 + SLOT_ZONE_BOTTOM * h)


def _restrict_to_slot_zone(out: Dict[str, Any], slot_pts) -> Dict[str, Any]:
    if slot_pts is None:
        return out
    for key in ("gun_poly", "port_poly"):
        poly = out.get(key)
        if poly is not None and not in_slot_zone(np.asarray(poly, np.float32).reshape(-1, 2).mean(axis=0), slot_pts):
            out[key] = None
            if key == "gun_poly":
                out["pin_tip"] = None
            out["touching"] = False
            out["gap_px"] = None
    return out


INLINE_STRICT_DEG = 15.0      # truc khoi den sung lech truc Port <= 15 do
INLINE_STRICT_LAT = 0.60      # tam sung lech ngang khoi truc Port <= 60% be day Port
INLINE_SQUARE_PORT_ASPECT = 1.6   # Port dai/rong < 1.6 = gan vuong -> dung truc sung


def gun_port_inline(gun_poly, port_poly) -> bool:
    """22/12/2026: hai khoi den THANG HANG (cung truc, tam sung nam tren truc Port keo dai) -> moi la cam that."""
    g = np.asarray(gun_poly, np.float32).reshape(-1, 2)
    pt = np.asarray(port_poly, np.float32).reshape(-1, 2)
    if len(g) < 3 or len(pt) < 3:
        return False
    (gc, (gw, gh), _) = cv2.minAreaRect(g)
    (pc, (pw, ph), _) = cv2.minAreaRect(pt)

    def _axis(poly):
        box = cv2.boxPoints(cv2.minAreaRect(poly))
        e1, e2 = box[1] - box[0], box[2] - box[1]
        v = e1 if np.linalg.norm(e1) >= np.linalg.norm(e2) else e2
        return v / (np.linalg.norm(v) + 1e-6)

    ga, pa = _axis(g), _axis(pt)
    if max(pw, ph) < INLINE_SQUARE_PORT_ASPECT * max(1.0, min(pw, ph)):
        # Port gan VUONG -> truc Port khong xac dinh: chi xet tam Port nam tren truc keo dai cua sung
        ng = np.array([-ga[1], ga[0]], np.float32)
        lat_p = abs(float(np.dot(np.asarray(pc, np.float32) - np.asarray(gc, np.float32), ng)))
        return lat_p <= INLINE_STRICT_LAT * max(1.0, min(gw, gh), min(pw, ph))
    ang = float(np.degrees(np.arccos(min(1.0, abs(float(np.dot(ga, pa)))))))
    if ang > INLINE_STRICT_DEG:
        return False
    n = np.array([-pa[1], pa[0]], np.float32)
    lat = abs(float(np.dot(np.asarray(gc, np.float32) - np.asarray(pc, np.float32), n)))
    return lat <= INLINE_STRICT_LAT * max(1.0, min(pw, ph))


PORT_REAR_MIN = 0.50        # Port phai o nua DUOI xe (>= 50% nua chieu dai tinh tu tam ve phia tru sac)
RUN_PLUG_CAR_FRAC = 0.95     # khung than xe AI: dang cam 1.12-1.25, chua cam 0.68-0.74 (do thuc 22/12)
RUN_UNPLUG_CAR_FRAC = 0.82   # <= 82% be ngang xe -> DA RUT


# ---------------------------------------------------------------------------
# 22/12/2026: KHOA KHUNG XE theo o. Xe vao o, dung yen -> khoa vien than xe lam MOC CO DINH:
# Port tim theo khung khoa, ti le khoi den / be ngang xe tinh theo be ngang KHOA -> sung/day/tay
# che khong lam khung xe nhay. Chi mo khoa khi o trong, hoac xe DI CHUYEN THAT (lech on dinh >= RELOCK_SEC).
LOCK_STABLE_N = 3            # so mau vien lien tiep on dinh de khoa
LOCK_CENTER_TOL = 0.05       # lech tam <= 5% be ngang xe giua cac mau
LOCK_SIZE_TOL = 0.06         # lech kich thuoc <= 6%
RELOCK_SHIFT = 0.15          # da khoa: tam dich > 15% be ngang (~17px) on dinh >= RELOCK_SEC -> xe doi vi tri that
RELOCK_ANG_DEG = 6.0         # 23/12: goc xe xoay > 6 do on dinh >= RELOCK_SEC -> xoay khung khoa theo goc xe
RELOCK_SIZE = 10.0           # da khoa tai cho: bo qua phinh/co mat na AI (chi xet tam & goc)
RELOCK_SEC = 3.0             # lech phai keo dai va tu on dinh >= 3s moi cap nhat (tay che / dang nhac xe khong tinh)


def _rect_of(cnt):
    (cx, cy), (w, h), _ = cv2.minAreaRect(np.asarray(cnt, np.float32).reshape(-1, 2))
    return np.array([cx, cy], np.float32), max(w, h), min(w, h)


def _rect_pose(cnt):
    """Tra ve (tam, L, W, goc_truc_dai_deg trong [0, 180))."""
    (cx, cy), (w, h), ang = cv2.minAreaRect(np.asarray(cnt, np.float32).reshape(-1, 2))
    if w >= h:
        L, W, th = float(w), float(h), float(ang) % 180.0
    else:
        L, W, th = float(h), float(w), float(ang + 90.0) % 180.0
    return np.array([cx, cy], np.float32), L, W, th


def _ang_signed_diff(new_deg: float, old_deg: float) -> float:
    """Do lech goc truc co dau ngan nhat trong [-90, 90) (truc xe doi xung 180 do)."""
    return float(((new_deg - old_deg + 90.0) % 180.0) - 90.0)


def _avg_axial_deg(degs) -> float:
    """Trung binh vong cho goc truc chu ky 180 do."""
    r = np.deg2rad(np.asarray(degs, np.float32) * 2.0)
    return float((np.rad2deg(np.arctan2(np.mean(np.sin(r)), np.mean(np.cos(r)))) * 0.5) % 180.0)


def _rotate_shift_poly(pts, old_c, new_c, delta_deg: float) -> np.ndarray:
    """Xoay da giac quanh tam cu old_c them delta_deg va tinh tien toi new_c (giu nguyen kich thuoc LxW)."""
    rad = np.deg2rad(delta_deg)
    ca, sa = float(np.cos(rad)), float(np.sin(rad))
    R = np.array([[ca, -sa], [sa, ca]], np.float32)
    return (((np.asarray(pts, np.float32).reshape(-1, 2) - np.asarray(old_c, np.float32)) @ R.T)
            + np.asarray(new_c, np.float32)).astype(np.float32)


def _rect_close(a, b, center_tol, size_tol):
    (ca, la, wa), (cb, lb, wb) = a, b
    ref = max(1.0, min(wa, wb))
    return (float(np.hypot(*(ca - cb))) <= center_tol * ref
            and abs(la - lb) <= size_tol * max(la, lb) and abs(wa - wb) <= size_tol * max(wa, wb))


class CarFrameLock:
    def __init__(self):
        self._s = {}

    def reset(self, slot):
        self._s.pop(slot, None)

    def is_locked(self, slot):
        return (self._s.get(slot) or {}).get("locked") is not None

    def locked_contour(self, slot):
        return (self._s.get(slot) or {}).get("locked")

    def occluded(self, slot):
        """Da khoa nhung mau vien moi nhat lech han khung khoa (tay / vat che) -> giu trang thai cu."""
        st = self._s.get(slot) or {}
        return st.get("locked") is not None and bool(st.get("dev_hist"))

    def update(self, slot, cnt, now):
        """Nhan vien than xe moi (co the None) -> tra vien dung de dinh vi Port (khoa neu da on dinh).
        23/12:
        - Dung yen tai cho (tam <= 15%, goc <= 6 do): GIU TUYET DOI khung & kich thuoc (L, W) da khoa.
        - Xoay goc tai cho (tam <= 15%, goc > 6 do, on dinh >= 3s): GIU NGUYEN (L, W), xoay + bam tam moi.
        - Nhac dat sang vi tri moi (tam > 15%, tu on dinh voi nhau >= 3s): hieu chuan lai (tam, goc, L, W)
          theo goc nhin phoi canh moi roi khoa cung lai (khong tron khung co tay dang di chuyen)."""
        st = self._s.setdefault(slot, {"hist": [], "locked": None, "lrect": None, "lang": 0.0, "dev_t": None, "dev_hist": []})
        if cnt is None:
            return st["locked"]
        c, L, W, th = _rect_pose(cnt)
        r = (c, L, W)
        if st["locked"] is None:
            st["hist"] = [h for h in st["hist"] if _rect_close(h[0], r, LOCK_CENTER_TOL, LOCK_SIZE_TOL)] + [(r, th, cnt)]
            if len(st["hist"]) >= LOCK_STABLE_N:
                hs = st["hist"][-LOCK_STABLE_N:]
                areas = [h[0][1] * h[0][2] for h in hs]
                pick = hs[int(np.argsort(areas)[len(areas) // 2])]   # mau co dien tich trung vi
                st["locked"] = np.asarray(pick[2], np.float32).reshape(-1, 2)
                st["lrect"], st["lang"], st["hist"] = pick[0], pick[1], []
                return st["locked"]
            return cnt
        close_c = _rect_close(st["lrect"], r, RELOCK_SHIFT, RELOCK_SIZE)
        close_a = abs(_ang_signed_diff(th, st["lang"])) <= RELOCK_ANG_DEG
        if close_c and close_a:
            st["dev_t"], st["dev_hist"] = None, []
            return st["locked"]
        # Chi giu cac mau lech TU ON DINH voi nhau (loai bo khung tay dang nhac / dich chuyen chua yen vi)
        prev_ok = [h for h in st["dev_hist"]
                   if _rect_close(h[0], r, LOCK_CENTER_TOL * 2.0, LOCK_SIZE_TOL * 2.0)
                   and abs(_ang_signed_diff(h[1], th)) <= RELOCK_ANG_DEG]
        if not prev_ok:
            st["dev_t"] = now
        st["dev_hist"] = (prev_ok + [(r, th, cnt)])[-8:]
        if st.get("dev_t") is None:
            st["dev_t"] = now
        if now - st["dev_t"] >= RELOCK_SEC and len(st["dev_hist"]) >= LOCK_STABLE_N:
            tail = st["dev_hist"][-LOCK_STABLE_N:]
            new_c = np.median(np.array([h[0][0] for h in tail], np.float32), axis=0)
            moved_far = float(np.hypot(*(new_c - np.asarray(st["lrect"][0], np.float32)))) > RELOCK_SHIFT * max(1.0, st["lrect"][2])
            if moved_far:
                areas = [h[0][1] * h[0][2] for h in tail]
                pick = tail[int(np.argsort(areas)[len(areas) // 2])]
                st["locked"] = np.asarray(pick[2], np.float32).reshape(-1, 2)
                st["lrect"], st["lang"] = pick[0], pick[1]
            else:
                new_th = _avg_axial_deg([h[1] for h in tail])
                dth = _ang_signed_diff(new_th, st["lang"])
                st["locked"] = _rotate_shift_poly(st["locked"], st["lrect"][0], new_c, dth)
                st["lrect"] = (new_c, st["lrect"][1], st["lrect"][2])
                st["lang"] = new_th
            st["dev_t"], st["dev_hist"] = None, []
        return st["locked"]
