# -*- coding: utf-8 -*-
"""Danh gia nhan dien theo tung loai (o co xe, Port, EVGun, da cam) tren chuoi anh that.

Chay:  python tools/eval_recognition.py <thu_muc_output>
Du lieu: dataset/recognition_eval/<chuoi>/f*.jpg + labels.json (nhan dung tung o).
Moi chuoi chay 16 khung (0.3 s/khung) qua dung pipeline cua app.py (ROI pipeline -> bo dinh vi Port/EVGun
-> bo phieu / giu trang thai). Xuat CSV (utf-8-sig) va JSON tong hop vao <thu_muc_output>/csv.
"""
import csv
import glob
import json
import os
import sys
import time
import types

import cv2
import numpy as np

CV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, CV)
os.chdir(CV)
import app  # noqa: E402
from core.car_detector import EVCarDetector  # noqa: E402
from core.cable_detector import EVCableDetector  # noqa: E402
from core.roi_pipeline_optimizer import ROILatencyPipeline  # noqa: E402
from core.state_stabilizer import SlotStateStabilizer  # noqa: E402

DATA = os.path.join(CV, "dataset", "recognition_eval")
FRAMES, DT, WARM, STABLE_FROM = 16, 0.3, 4, 8
SLOTS = ["Slot 1", "Slot 2", "Slot 3", "Slot 4"]


def metrics(tp, fp, fn, tn):
    n = tp + fp + fn + tn
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f1 = 2 * p * r / (p + r) if p and r else (0.0 if (p is not None and r is not None) else None)
    return {
        "N": n, "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "accuracy_pct": round(100 * (tp + tn) / n, 2) if n else None,
        "precision_pct": None if p is None else round(100 * p, 2),
        "recall_pct": None if r is None else round(100 * r, 2),
        "f1_pct": None if f1 is None else round(100 * f1, 2),
        "fpr_pct": round(100 * fp / (fp + tn), 2) if fp + tn else None,
        "error_rate_pct": round(100 * (fp + fn) / n, 2) if n else None,
    }


def stats(xs):
    a = np.asarray(xs, float)
    return {"mean": round(float(a.mean()), 2), "sd": round(float(a.std(ddof=1)) if len(a) > 1 else 0.0, 2),
            "p95": round(float(np.percentile(a, 95)), 2), "max": round(float(a.max()), 2), "n": int(len(a))}


def main(out_dir):
    os.makedirs(os.path.join(out_dir, "csv"), exist_ok=True)
    lab = json.load(open(os.path.join(DATA, "labels.json"), encoding="utf-8"))
    slots = {k: v["points"] for k, v in json.load(open(os.path.join(DATA, lab["slots_config"]), encoding="utf-8")).items()}
    evs = {k: v["points"] for k, v in json.load(open(os.path.join(DATA, lab["ev_config"]), encoding="utf-8")).items()
           if len(v.get("points", [])) >= 4}
    A = app.SmartEVParkingApp
    frame_rows, lat_pipe, lat_pp = [], [], []
    conf = {k: [0, 0, 0, 0] for k in ("occ", "port", "gun", "conn_raw", "conn_voted", "conn_old")}
    flicker_rows, ttd_rows = [], []

    def add(key, gt, pred):
        c = conf[key]
        c[0 if (gt and pred) else 1 if (pred and not gt) else 2 if (gt and not pred) else 3] += 1

    for name, meta in lab["chains"].items():
        files = sorted(glob.glob(os.path.join(DATA, name, "*.jpg")))
        gt = dict(zip(SLOTS, meta["nhan"]))
        pipe = ROILatencyPipeline(EVCarDetector(), EVCableDetector())
        stab = SlotStateStabilizer()
        fake = types.SimpleNamespace(_pp_tracker=app.ppl.PlugPortTracker(), pp_osd={}, _pp_last_t=-1e9, _pp_cnt_t=-1e9,
                                     _pp_cnt={}, _pp_charger={}, car_detector=EVCarDetector(), latest_esp_edge_data={})
        for m in ("_locate_plug_port", "_apply_pp_cable_state"):
            setattr(fake, m, types.MethodType(getattr(A, m), fake))
        prev_voted = {s: None for s in SLOTS}
        changes = {s: 0 for s in SLOTS}
        first_conn = {s: None for s in SLOTS}
        for i in range(FRAMES):
            img = cv2.imread(files[i % len(files)])
            t = 100 + i * DT
            t0 = time.perf_counter()
            res, _, _, _ = pipe.process_frame(img, slots, evs, stab, now=t, force_full=(i == 0))
            t1 = time.perf_counter()
            old = {k: v.get("cable_state", "NONE") for k, v in res.items()}
            A._update_plug_port(fake, img, res, slots, evs, t)
            t2 = time.perf_counter()
            if i >= WARM:
                lat_pipe.append((t1 - t0) * 1000)
                lat_pp.append((t2 - t1) * 1000)
            for s in SLOTS:
                g = gt[s]
                r = res.get(s) or {}
                occ = bool(r.get("occupied"))
                loc = (fake.pp_osd.get(s) or (None, False))[0] or {}
                port = loc.get("port_poly") is not None
                gun = loc.get("gun_poly") is not None
                touch = bool(loc.get("touching"))
                voted = occ and r.get("cable_state") == "CONNECTED"
                old_conn = occ and old.get(s) == "CONNECTED"
                if g == "C" and voted and first_conn[s] is None:
                    first_conn[s] = i
                if i >= STABLE_FROM:
                    if prev_voted[s] is not None and prev_voted[s] != voted:
                        changes[s] += 1
                    prev_voted[s] = voted
                if i < WARM:
                    continue
                add("occ", g != "E", occ)
                if g != "E":
                    add("port", g in "CGP", port)
                    if g != "C":
                        add("gun", g == "G", gun)
                    add("conn_raw", g == "C", touch)
                if i >= STABLE_FROM and g != "E":
                    add("conn_voted", g == "C", voted)
                    add("conn_old", g == "C", old_conn)
                frame_rows.append([name, meta["nguon"], i, s.replace("Slot ", "A0"), g, int(occ), int(port), int(gun),
                                   int(touch), int(voted), int(old_conn), loc.get("gap_px")])
        for s in SLOTS:
            if gt[s] != "E":
                flicker_rows.append([name, s.replace("Slot ", "A0"), gt[s], changes[s], FRAMES - STABLE_FROM - 1,
                                     round(changes[s] / (FRAMES - STABLE_FROM - 1), 3)])
            if gt[s] == "C":
                ttd_rows.append([name, s.replace("Slot ", "A0"),
                                 None if first_conn[s] is None else round(first_conn[s] * DT, 2)])
    names = {
        "occ": "O co xe (Camera, tung khung)", "port": "Port (cong sac, tung khung)",
        "gun": "EVGun (sung sac chua cam, tung khung)", "conn_raw": "Da cam (tung khung, truoc bo phieu)",
        "conn_voted": "Da cam (sau bo phieu + giu 1.5 s) - gui Web/ESP32",
        "conn_old": "Da cam - bo do day cu (cable_detector) de doi chieu",
    }
    summary = []
    for k, c in conf.items():
        m = metrics(*c)
        summary.append({"loai_nhan_dien": names[k], **m})
    with open(os.path.join(out_dir, "csv", "10_chi_so_tung_loai_nhan_dien.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
        w.writeheader()
        w.writerows(summary)
    with open(os.path.join(out_dir, "csv", "11_ket_qua_tung_khung.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["chuoi", "nguon", "khung", "o", "nhan_dung", "co_xe", "port", "evgun", "cham_tung_khung",
                    "da_cam_sau_bo_phieu", "da_cam_bo_cu", "khe_ho_px"])
        w.writerows(frame_rows)
    with open(os.path.join(out_dir, "csv", "12_nhieu_doi_trang_thai.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["chuoi", "o", "nhan_dung", "so_lan_doi_trang_thai", "so_buoc_xet", "ty_le_nhieu"])
        w.writerows(flicker_rows)
    with open(os.path.join(out_dir, "csv", "13_thoi_gian_bao_da_cam.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["chuoi", "o", "giay_tu_khung_dau_toi_khi_bao_DA_CAM"])
        w.writerows(ttd_rows)
    lat = {"pipeline_o_xe_ms": stats(lat_pipe), "port_evgun_ms": stats(lat_pp)}
    with open(os.path.join(out_dir, "csv", "14_toc_do_xu_ly.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["buoc", "trung_binh_ms", "do_lech_chuan_ms", "P95_ms", "lon_nhat_ms", "so_khung", "FPS_tuong_duong"])
        for k, v in lat.items():
            w.writerow([k, v["mean"], v["sd"], v["p95"], v["max"], v["n"], round(1000 / v["mean"], 1)])
    total_flicker = sum(r[3] for r in flicker_rows)
    steps = sum(r[4] for r in flicker_rows)
    out = {"chi_so": summary, "toc_do": lat, "nhieu": {"doi_trang_thai": total_flicker, "so_buoc": steps,
                                                       "ty_le_pct": round(100 * total_flicker / steps, 2)},
           "thoi_gian_bao_da_cam_s": ttd_rows, "so_chuoi": len(lab["chains"])}
    json.dump(out, open(os.path.join(out_dir, "recognition_metrics.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for row in summary:
        print(row)
    print(lat, out["nhieu"])


if __name__ == "__main__":
    main(sys.argv[1])
