#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Benchmark đo đạc thực nghiệm TRƯỚC (Baseline) vs SAU (4 Tối ưu Reducto/ROI-Only)"""

from __future__ import annotations

import argparse
import csv
import datetime
import http.server
import json
import os
import queue
import socketserver
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from core.ai_detector import check_parking_scene_visible
from core.cable_detector import EVCableDetector
from core.car_detector import EVCarDetector
from core.state_stabilizer import SlotStateStabilizer
from core.web_bridge import SepcsWebBridge, build_camera_payload

OUT_DIR = BASE_DIR.parent / "output" / "2026-12-08_roi_latency_comparison"


def _stats(vals: List[float]) -> Dict[str, float]:
    if not vals:
        return {"mean": 0.0, "std": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "min": 0.0, "max": 0.0}
    arr = np.asarray(vals, dtype=np.float64)
    return {
        "mean": round(float(np.mean(arr)), 3),
        "std": round(float(np.std(arr)), 3),
        "p50": round(float(np.percentile(arr, 50)), 3),
        "p95": round(float(np.percentile(arr, 95)), 3),
        "p99": round(float(np.percentile(arr, 99)), 3),
        "min": round(float(np.min(arr)), 3),
        "max": round(float(np.max(arr)), 3),
    }


def _load_benchmark_assets() -> Dict[str, Any]:
    bench_dir = BASE_DIR.parent / "output" / "benchmark_data"
    gt_path = bench_dir / "ground_truth_formex.json"
    with open(gt_path, "r", encoding="utf-8") as f:
        gt = json.load(f)

    empty_img = cv2.imread(str(bench_dir / gt["empty_frame"]))
    cars_img = cv2.imread(str(bench_dir / gt["cars_frame"]))
    snap_img = cv2.imread(str(BASE_DIR / "snapshots" / "camera_current_fresh_now.jpg"))

    if empty_img is None or cars_img is None:
        raise FileNotFoundError("Không tìm thấy ảnh benchmark 1080p trong Project/output/benchmark_data/")

    slots_cars = {k: [[int(p[0]), int(p[1])] for p in v] for k, v in gt["cars_slots"].items()}
    slots_empty = {k: [[int(p[0]), int(p[1])] for p in v] for k, v in gt["empty_slots"].items()}
    ev_pts = {k: [[int(p[0]), int(p[1])] for p in v] for k, v in gt["empty_ev_chargers"].items()}

    slot2_poly = np.array(slots_cars["Slot 2"], dtype=np.int32)
    cars_minus_s2 = cars_img.copy()
    mask_s2 = np.zeros(cars_img.shape[:2], dtype=np.uint8)
    cv2.fillPoly(mask_s2, [slot2_poly], 255)
    cars_minus_s2[mask_s2 == 255] = empty_img[mask_s2 == 255]

    cars_s2_misaligned = cars_minus_s2.copy()
    pts2 = np.array(slots_cars["Slot 2"], dtype=np.float32)
    mid_top = 0.5 * (pts2[0] + pts2[3])
    mid_bot = 0.5 * (pts2[1] + pts2[2])
    v_axis = mid_bot - mid_top
    v_u = v_axis / (np.linalg.norm(v_axis) + 1e-6)
    slot_ang = float(np.degrees(np.arctan2(v_axis[1], v_axis[0])))
    ctr_pt = mid_top + 115.0 * v_u
    rect_mis = ((float(ctr_pt[0]), float(ctr_pt[1])), (105.0, 225.0), slot_ang - 90.0 + 34.0)
    cv2.fillPoly(cars_s2_misaligned, [cv2.boxPoints(rect_mis).astype(np.int32)], (35, 35, 42))

    noise_rng = np.random.default_rng(999)
    noise_pos_pool = [
        np.clip(np.round(noise_rng.normal(0.0, 1.4, size=cars_img.shape)), 0, 8).astype(np.uint8)
        for _ in range(8)
    ]
    noise_neg_pool = [
        np.clip(np.round(-noise_rng.normal(0.0, 1.4, size=cars_img.shape)), 0, 8).astype(np.uint8)
        for _ in range(8)
    ]

    def add_camera_noise_and_outer_clutter(
        base_img: np.ndarray,
        rng: np.random.Generator,
        frame_idx: int,
        add_clutter: bool = True,
    ) -> np.ndarray:
        idx_p = int(frame_idx) % 8
        idx_n = (int(frame_idx) + 3) % 8
        out = cv2.add(base_img, noise_pos_pool[idx_p])
        out = cv2.subtract(out, noise_neg_pool[idx_n])
        if add_clutter:
            cx = 160 + (frame_idx * 47) % 1580
            cv2.rectangle(out, (cx, 20), (cx + 180, 190), (190, 60, 25), -1)
            cv2.circle(out, (cx + 90, 105), 42, (25, 25, 30), -1)
        return out

    return {
        "empty_img": empty_img,
        "cars_img": cars_img,
        "cars_minus_s2": cars_minus_s2,
        "cars_s2_misaligned": cars_s2_misaligned,
        "snap_img": snap_img,
        "slots_cars": slots_cars,
        "slots_empty": slots_empty,
        "ev_pts": ev_pts,
        "add_noise_clutter": add_camera_noise_and_outer_clutter,
    }


class _MockHubServer:
    """Máy chủ HTTP cục bộ mô phỏng đúng POST /api/camera-slots của sepcs_cloud_hub.py."""

    def __init__(self) -> None:
        self.received: List[Tuple[float, Dict[str, Any]]] = []
        self._lock = threading.Lock()
        parent = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                t_recv = time.perf_counter()
                try:
                    data = json.loads(raw.decode("utf-8", errors="ignore"))
                except Exception:
                    data = {}
                with parent._lock:
                    parent.received.append((t_recv, data))
                resp = b'{"accepted":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                self.wfile.write(resp)

        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self._server.allow_reuse_address = True
        self.port = int(self._server.server_address[1])
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def clear(self) -> None:
        with self._lock:
            self.received.clear()

    def get_events(self) -> List[Tuple[float, Dict[str, Any]]]:
        with self._lock:
            return list(self.received)

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def _baseline_process_single_frame(
    frame: np.ndarray,
    prev_gray_small: Optional[np.ndarray],
    prev_has_aligned_car: bool,
    slot_pts_dict: Dict[str, List[List[int]]],
    ev_pts_dict: Dict[str, List[List[int]]],
    car_detector: EVCarDetector,
    cable_detector: EVCableDetector,
    stabilizer: SlotStateStabilizer,
    now_mono: float,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], np.ndarray, bool, Dict[str, float]]:
    """Chạy đúng 100% logic pipeline GỐC (TRƯỚC TỐI ƯU) trong app.py."""
    t0 = time.perf_counter()
    scene_ok, _ = check_parking_scene_visible(frame, slot_pts_dict)
    t_scene = (time.perf_counter() - t0) * 1000.0
    if not scene_ok:
        return {}, None, prev_gray_small, False, {
            "scene_ms": t_scene, "diff_ms": 0.0, "cable_ms": 0.0, "car_ms": 0.0, "stab_ms": 0.0, "total_ms": t_scene
        }

    t1 = time.perf_counter()
    cable_res = None
    cable_excl_mask = None
    if prev_has_aligned_car and ev_pts_dict:
        cable_res = cable_detector.detect_cables(frame, slot_pts_dict, ev_pts_dict, use_roi_band=False)
        cable_excl_mask = cable_res.get("exclusion_mask")
    t_cable1 = (time.perf_counter() - t1) * 1000.0

    t2 = time.perf_counter()
    raw_res = car_detector.detect_slots_occupancy(frame, slot_pts_dict, cable_mask=cable_excl_mask)
    t_car = (time.perf_counter() - t2) * 1000.0

    aligned_slots_now = [
        s for s, r in raw_res.items()
        if r.get("occupied", False) and r.get("alignment", "NONE") == "ALIGNED"
    ]

    t3 = time.perf_counter()
    if aligned_slots_now and ev_pts_dict:
        if cable_res is None:
            cable_res = cable_detector.detect_cables(frame, slot_pts_dict, ev_pts_dict, use_roi_band=False)
        cable_res = cable_detector.verify_car_connections(cable_res, raw_res, frame=frame)
    else:
        cable_res = None
    t_cable2 = (time.perf_counter() - t3) * 1000.0

    slot_cables_map = cable_res.get("slot_cables", {}) if cable_res else {}
    for s_name, r in raw_res.items():
        is_aligned_now = bool(r.get("occupied", False)) and (r.get("alignment", "NONE") == "ALIGNED")
        if not is_aligned_now:
            r["cable_state"] = "NONE"
            r["cable_connected"] = False
            r["cable_charger"] = None
            r["cable_confidence"] = 0.0
            r["cable_ai_prob"] = 0.0
            r["cable_in_slot"] = False
            r["cable_touches_car"] = False
            r["cable_plug_point"] = None
            r["cable_pin_visible"] = False
            r["cable_pin_disappeared"] = False
            continue
        cb = slot_cables_map.get(s_name, {})
        c_state = cb.get("state", "NONE")
        is_conn = (c_state == "CONNECTED")
        r["cable_state"] = c_state
        r["cable_connected"] = is_conn
        r["cable_charger"] = cb.get("charger") if is_conn else None
        r["cable_confidence"] = float(cb.get("confidence", 0.0)) if is_conn else 0.0
        r["cable_ai_prob"] = float(cb.get("ai_prob", 0.0))
        r["cable_in_slot"] = bool(cb.get("in_slot", c_state != "NONE"))
        r["cable_touches_car"] = bool(cb.get("plug_touches_car", is_conn))
        r["cable_plug_point"] = cb.get("plug_point")
        r["cable_pin_visible"] = bool(cb.get("pin_visible", False))
        r["cable_pin_disappeared"] = bool(cb.get("pin_disappeared", is_conn))

    t4 = time.perf_counter()
    h_f, w_f = frame.shape[:2]
    curr_gray_small = cv2.cvtColor(
        cv2.resize(frame, (w_f // 4, h_f // 4), interpolation=cv2.INTER_AREA),
        cv2.COLOR_BGR2GRAY,
    )
    motion_ratios: Dict[str, float] = {}
    for slot_name in raw_res:
        m_ratio = 0.0
        pts = slot_pts_dict.get(slot_name, [])
        if prev_gray_small is not None and len(pts) == 4:
            xs = [p[0] // 4 for p in pts]
            ys = [p[1] // 4 for p in pts]
            x1, y1 = max(0, min(xs)), max(0, min(ys))
            x2, y2 = min(curr_gray_small.shape[1], max(xs)), min(curr_gray_small.shape[0], max(ys))
            if x2 > x1 and y2 > y1:
                diff_roi = cv2.absdiff(curr_gray_small[y1:y2, x1:x2], prev_gray_small[y1:y2, x1:x2])
                m_ratio = float(np.mean(diff_roi > 20))
        motion_ratios[slot_name] = m_ratio
    t_diff = (time.perf_counter() - t4) * 1000.0

    t5 = time.perf_counter()
    committed_res = stabilizer.update(raw_res, motion_ratios=motion_ratios, now=now_mono)
    _ = stabilizer.stabilize_cable_osd(cable_res, committed_res, now=now_mono)
    t_stab = (time.perf_counter() - t5) * 1000.0

    t_total = (time.perf_counter() - t0) * 1000.0
    next_has_aligned = bool(aligned_slots_now) or any(v.get("occupied", False) for v in committed_res.values())
    return committed_res, cable_res, curr_gray_small, next_has_aligned, {
        "scene_ms": t_scene,
        "diff_ms": t_diff,
        "cable_ms": t_cable1 + t_cable2,
        "car_ms": t_car,
        "stab_ms": t_stab,
        "total_ms": t_total,
    }


def _run_benchmark(mode: str) -> Dict[str, Any]:
    assets = _load_benchmark_assets()
    slots_cars = assets["slots_cars"]
    slots_empty = assets["slots_empty"]
    ev_pts = assets["ev_pts"]
    add_noise = assets["add_noise_clutter"]

    car_detector = EVCarDetector()
    cable_detector = EVCableDetector()

    for _ in range(5):
        _ = check_parking_scene_visible(assets["cars_img"], slots_cars)
        _ = car_detector.detect_slots_occupancy(assets["cars_img"], slots_cars)
        _ = cable_detector.detect_cables(assets["cars_img"], slots_cars, ev_pts, use_roi_band=(mode == "optimized"))

    opt_pipeline = None
    if mode == "optimized":
        from core.roi_pipeline_optimizer import ROILatencyPipeline
        opt_pipeline = ROILatencyPipeline(car_detector=car_detector, cable_detector=cable_detector)

    def make_stabilizer() -> SlotStateStabilizer:
        if mode == "optimized" and hasattr(SlotStateStabilizer, "create_low_latency"):
            return SlotStateStabilizer.create_low_latency()
        return SlotStateStabilizer()

    print(f"[{mode}] Dang do Workload A (60 frame dung yen + nhieu canh quan)...", flush=True)
    rng_a = np.random.default_rng(42)
    stab_a = make_stabilizer()
    if opt_pipeline is not None:
        opt_pipeline.reset()
    prev_gray = None
    prev_aligned = False
    times_a_total: List[float] = []
    times_a_parts: Dict[str, List[float]] = {k: [] for k in ("scene_ms", "diff_ms", "car_ms", "cable_ms", "stab_ms")}
    skipped_car_slots_a = 0
    total_car_slots_a = 0
    skipped_cable_a = 0
    pixel_reduction_pct = 0.0
    t_sim = 100.0
    steady_states_a: List[Dict[str, Tuple[bool, str, str]]] = []

    for i in range(60):
        frame = add_noise(assets["cars_img"], rng_a, i, add_clutter=True)
        t_sim += 0.05
        if mode == "baseline":
            committed, _, prev_gray, prev_aligned, prof = _baseline_process_single_frame(
                frame, prev_gray, prev_aligned, slots_cars, ev_pts,
                car_detector, cable_detector, stab_a, t_sim,
            )
            total_car_slots_a += 4
        else:
            committed, _, _, prof = opt_pipeline.process_frame(
                frame, slots_cars, ev_pts, stab_a, now=t_sim
            )
            total_car_slots_a += 4
            skipped_car_slots_a += int(prof.get("skipped_car_slots", 0))
            skipped_cable_a += 1 if prof.get("cable_skipped", False) else 0
            pixel_reduction_pct = float(prof.get("pixel_reduction_pct", 0.0))

        if i >= 1:
            times_a_total.append(prof["total_ms"])
            for k in times_a_parts:
                times_a_parts[k].append(prof.get(k, 0.0))
        steady_states_a.append({
            s: (bool(r.get("occupied", False)), str(r.get("alignment", "NONE")), str(r.get("cable_state", "NONE")))
            for s, r in committed.items()
        })

    rng_b = np.random.default_rng(123)
    stab_b = make_stabilizer()
    if opt_pipeline is not None:
        opt_pipeline.reset()
    prev_gray = None
    prev_aligned = False
    times_b_total: List[float] = []
    skipped_car_slots_b = 0
    total_car_slots_b = 0
    t_sim = 200.0
    for i in range(40):
        phase = (i // 10) % 4
        if phase == 0:
            base = assets["cars_img"]
        elif phase == 1:
            base = assets["cars_minus_s2"]
        elif phase == 2:
            base = assets["cars_s2_misaligned"]
        else:
            base = assets["cars_img"]
        frame = add_noise(base, rng_b, i, add_clutter=True)
        t_sim += 0.05
        if mode == "baseline":
            _, _, prev_gray, prev_aligned, prof = _baseline_process_single_frame(
                frame, prev_gray, prev_aligned, slots_cars, ev_pts,
                car_detector, cable_detector, stab_b, t_sim,
            )
            total_car_slots_b += 4
        else:
            _, _, _, prof = opt_pipeline.process_frame(
                frame, slots_cars, ev_pts, stab_b, now=t_sim
            )
            total_car_slots_b += 4
            skipped_car_slots_b += int(prof.get("skipped_car_slots", 0))
        if i >= 1:
            times_b_total.append(prof["total_ms"])

    rng_c = np.random.default_rng(777)
    stab_c = make_stabilizer()
    if opt_pipeline is not None:
        opt_pipeline.reset()
    prev_gray = None
    prev_aligned = False
    times_c_total: List[float] = []
    times_c_parts: Dict[str, List[float]] = {k: [] for k in ("scene_ms", "car_ms", "cable_ms")}
    t_sim = 300.0
    for i in range(30):
        base = assets["cars_img"] if (i % 2 == 0) else assets["cars_s2_misaligned"]
        frame = add_noise(base, rng_c, i, add_clutter=True)
        t_sim += 0.05
        if mode == "baseline":
            _, _, prev_gray, prev_aligned, prof = _baseline_process_single_frame(
                frame, prev_gray, prev_aligned, slots_cars, ev_pts,
                car_detector, cable_detector, stab_c, t_sim,
            )
        else:
            _, _, _, prof = opt_pipeline.process_frame(
                frame, slots_cars, ev_pts, stab_c, now=t_sim, force_full=True
            )
        times_c_total.append(prof["total_ms"])
        for k in times_c_parts:
            times_c_parts[k].append(prof.get(k, 0.0))

    rng_d = np.random.default_rng(2026)
    stab_d = make_stabilizer()
    if opt_pipeline is not None:
        opt_pipeline.reset()
    prev_gray = None
    prev_aligned = False
    times_d_total: List[float] = []
    skipped_car_slots_d = 0
    total_car_slots_d = 0
    skipped_cable_d = 0
    t_sim = 400.0
    for i in range(120):
        if i < 40:
            base = assets["cars_img"]
        elif i < 52:
            base = assets["cars_minus_s2"]
        elif i < 92:
            base = assets["cars_minus_s2"]
        elif i < 104:
            base = assets["cars_s2_misaligned"]
        else:
            base = assets["cars_img"]
        frame = add_noise(base, rng_d, i, add_clutter=True)
        t_sim += 0.05
        if mode == "baseline":
            _, _, prev_gray, prev_aligned, prof = _baseline_process_single_frame(
                frame, prev_gray, prev_aligned, slots_cars, ev_pts,
                car_detector, cable_detector, stab_d, t_sim,
            )
            total_car_slots_d += 4
        else:
            _, _, _, prof = opt_pipeline.process_frame(
                frame, slots_cars, ev_pts, stab_d, now=t_sim
            )
            total_car_slots_d += 4
            skipped_car_slots_d += int(prof.get("skipped_car_slots", 0))
            skipped_cable_d += 1 if prof.get("cable_skipped", False) else 0
        if i >= 1:
            times_d_total.append(prof["total_ms"])

    print(f"[{mode}] Dang do End-to-End Camera->WebBridge->HTTP Hub (4 luot thu)...", flush=True)
    hub = _MockHubServer()
    hub.start()
    e2e_arrive_ms: List[float] = []
    e2e_misalign_ms: List[float] = []
    e2e_leave_ms: List[float] = []
    e2e_dispatch_only_ms: List[float] = []
    e2e_payload_bytes: List[int] = []
    web_schema_keys_ok = True
    display_frame_intact = True

    try:
        for trial in range(3):
            bridge = SepcsWebBridge(server_url=hub.url, heartbeat_sec=4.5)
            bridge.start()
            stab_e2e = make_stabilizer()
            if opt_pipeline is not None:
                opt_pipeline.reset()
            hub.clear()

            frame_lock = threading.Lock()
            frame_event = threading.Event()
            shared_stream = {"frame": assets["cars_minus_s2"].copy(), "fid": 1}
            ui_canvas_shared = {"frame": None, "fid": -1}
            ui_queue: "queue.Queue[Tuple[Dict[str, Any], np.ndarray, float]]" = queue.Queue()
            stop_flag = threading.Event()

            def _ui_loop() -> None:
                last_ui_fid = -1
                while not stop_flag.is_set():
                    time.sleep(0.015)
                    with frame_lock:
                        cur_fid = shared_stream["fid"]
                        if cur_fid != last_ui_fid:
                            ui_canvas_shared["frame"] = shared_stream["frame"].copy()
                            ui_canvas_shared["fid"] = cur_fid
                            last_ui_fid = cur_fid
                    while not ui_queue.empty():
                        try:
                            c_res, l_frame, t_commit = ui_queue.get_nowait()
                        except queue.Empty:
                            break
                        slots_payload_src = _merge_slots_for_payload(slots_cars, c_res)
                        bridge.publish(
                            slots_payload_src,
                            is_locked=True,
                            occluded=False,
                            pccc_alarm=False,
                            gate_occupied=False,
                            live_frame=l_frame,
                        )
                        e2e_dispatch_only_ms.append((time.perf_counter() - t_commit) * 1000.0)

            ui_thread = threading.Thread(target=_ui_loop, daemon=True)
            ui_thread.start()

            def _ai_loop() -> None:
                last_ai_fid = -1
                prev_g = None
                prev_al = False
                while not stop_flag.is_set():
                    f_copy = None
                    if mode == "baseline":
                        with frame_lock:
                            if ui_canvas_shared["frame"] is not None and ui_canvas_shared["fid"] != last_ai_fid:
                                f_copy = ui_canvas_shared["frame"].copy()
                                last_ai_fid = ui_canvas_shared["fid"]
                    else:
                        frame_event.wait(timeout=0.015)
                        frame_event.clear()
                        with frame_lock:
                            if shared_stream["fid"] != last_ai_fid:
                                f_copy = shared_stream["frame"].copy()
                                last_ai_fid = shared_stream["fid"]

                    if f_copy is not None:
                        now_m = time.monotonic()
                        if mode == "baseline":
                            committed, _, prev_g, prev_al, _ = _baseline_process_single_frame(
                                f_copy, prev_g, prev_al, slots_cars, ev_pts,
                                car_detector, cable_detector, stab_e2e, now_m,
                            )
                            t_commit = time.perf_counter()
                            ui_queue.put((committed, f_copy, t_commit))
                        else:
                            committed, _, _, _ = opt_pipeline.process_frame(
                                f_copy, slots_cars, ev_pts, stab_e2e, now=now_m
                            )
                            t_commit = time.perf_counter()
                            slots_payload_src = _merge_slots_for_payload(slots_cars, committed)
                            bridge.publish(
                                slots_payload_src,
                                is_locked=True,
                                occluded=False,
                                pccc_alarm=False,
                                gate_occupied=False,
                                live_frame=f_copy,
                            )
                            e2e_dispatch_only_ms.append((time.perf_counter() - t_commit) * 1000.0)

                    if mode == "baseline":
                        time.sleep(0.08)

            ai_thread = threading.Thread(target=_ai_loop, daemon=True)
            ai_thread.start()

            rng_e2e = np.random.default_rng(500 + trial)
            cur_scene = {"img": assets["cars_minus_s2"]}

            def _rtsp_producer() -> None:
                idx_f = 0
                while not stop_flag.is_set():
                    time.sleep(0.05)
                    idx_f += 1
                    frm = add_noise(cur_scene["img"], rng_e2e, idx_f, add_clutter=True)
                    with frame_lock:
                        shared_stream["frame"] = frm
                        shared_stream["fid"] += 1
                    frame_event.set()

            rtsp_thread = threading.Thread(target=_rtsp_producer, daemon=True)
            rtsp_thread.start()

            def _wait_for_slot2_state(pred, t_start: float, timeout_s: float = 3.5) -> Optional[float]:
                deadline = t_start + timeout_s
                while time.perf_counter() < deadline:
                    for t_recv, data in hub.get_events():
                        if t_recv < t_start:
                            continue
                        details = data.get("details", [])
                        if len(details) >= 2 and pred(details[1], data):
                            if set(data.keys()) < {"source", "locked", "occluded", "pcccAlarm", "gateOccupied", "slots", "details"}:
                                nonlocal web_schema_keys_ok
                                web_schema_keys_ok = False
                            e2e_payload_bytes.append(len(json.dumps(data, separators=(",", ":")).encode("utf-8")))
                            return (t_recv - t_start) * 1000.0
                    time.sleep(0.005)
                return None

            _wait_for_slot2_state(lambda d, _: not d.get("occupied", True), time.perf_counter(), timeout_s=2.0)
            time.sleep(0.65)

            t_ev1 = time.perf_counter()
            cur_scene["img"] = assets["cars_img"]
            lat1 = _wait_for_slot2_state(
                lambda d, _: d.get("occupied") is True and d.get("alignment") == "ALIGNED", t_ev1
            )
            if lat1 is not None:
                e2e_arrive_ms.append(lat1)
            time.sleep(0.60)

            t_ev2 = time.perf_counter()
            cur_scene["img"] = assets["cars_s2_misaligned"]
            lat2 = _wait_for_slot2_state(
                lambda d, data: d.get("occupied") is True and d.get("alignment") in ("MISALIGNED", "TILTED"), t_ev2
            )
            if lat2 is not None:
                e2e_misalign_ms.append(lat2)
            time.sleep(0.60)

            t_ev3 = time.perf_counter()
            cur_scene["img"] = assets["cars_minus_s2"]
            lat3 = _wait_for_slot2_state(
                lambda d, _: d.get("occupied") is False, t_ev3
            )
            if lat3 is not None:
                e2e_leave_ms.append(lat3)

            stop_flag.set()
            frame_event.set()
            rtsp_thread.join(timeout=1.0)
            ai_thread.join(timeout=1.0)
            ui_thread.join(timeout=1.0)
            bridge.stop()

        orig_copy = assets["cars_img"].copy()
        check_frame = assets["cars_img"].copy()
        if mode == "optimized":
            opt_pipeline.reset()
            opt_pipeline.process_frame(check_frame, slots_cars, ev_pts, make_stabilizer(), now=999.0)
        else:
            _baseline_process_single_frame(
                check_frame, None, False, slots_cars, ev_pts, car_detector, cable_detector, make_stabilizer(), 999.0
            )
        display_frame_intact = bool(np.array_equal(orig_copy, check_frame))
    finally:
        hub.stop()

    flicker_stats = _test_stabilizer_immunity(make_stabilizer())
    real_img_states = _evaluate_real_images(mode, assets, car_detector, cable_detector, opt_pipeline)

    mean_a = _stats(times_a_total)["mean"]
    mean_d = _stats(times_d_total)["mean"]
    mean_c = _stats(times_c_total)["mean"]

    return {
        "mode": mode,
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "device": car_detector.device,
        "master_roi_pixel_reduction_pct": round(pixel_reduction_pct, 2),
        "workloads": {
            "A_steady_parked_with_outer_clutter": {
                "frames": len(times_a_total),
                "total_ms": _stats(times_a_total),
                "effective_ai_fps": round(1000.0 / max(0.01, mean_a), 2),
                "breakdown_ms": {k: _stats(v) for k, v in times_a_parts.items()},
                "car_slot_skip_rate_pct": round(100.0 * skipped_car_slots_a / max(1, total_car_slots_a), 2),
                "cable_skip_rate_pct": round(100.0 * skipped_cable_a / 60.0, 2),
            },
            "B_single_slot_changes": {
                "frames": len(times_b_total),
                "total_ms": _stats(times_b_total),
                "effective_ai_fps": round(1000.0 / max(0.01, _stats(times_b_total)["mean"]), 2),
                "car_slot_skip_rate_pct": round(100.0 * skipped_car_slots_b / max(1, total_car_slots_b), 2),
            },
            "C_full_active_no_skip": {
                "frames": len(times_c_total),
                "total_ms": _stats(times_c_total),
                "effective_ai_fps": round(1000.0 / max(0.01, mean_c), 2),
                "breakdown_ms": {k: _stats(v) for k, v in times_c_parts.items()},
            },
            "D_mixed_24_7_stream": {
                "frames": len(times_d_total),
                "total_ms": _stats(times_d_total),
                "effective_ai_fps": round(1000.0 / max(0.01, mean_d), 2),
                "car_slot_skip_rate_pct": round(100.0 * skipped_car_slots_d / max(1, total_car_slots_d), 2),
                "cable_skip_rate_pct": round(100.0 * skipped_cable_d / 120.0, 2),
            },
        },
        "end_to_end_camera_to_hub_ms": {
            "car_arrive_empty_to_aligned": _stats(e2e_arrive_ms),
            "car_misalign_with_roi_snapshot": _stats(e2e_misalign_ms),
            "car_leave_occupied_to_empty": _stats(e2e_leave_ms),
            "overall_transition_avg_ms": round(
                float(np.mean(e2e_arrive_ms + e2e_misalign_ms + e2e_leave_ms))
                if (e2e_arrive_ms + e2e_misalign_ms + e2e_leave_ms) else 0.0,
                2,
            ),
            "ai_commit_to_bridge_dispatch_ms": _stats(e2e_dispatch_only_ms),
            "payload_bytes_avg": round(float(np.mean(e2e_payload_bytes)), 1) if e2e_payload_bytes else 0.0,
        },
        "integrity_and_accuracy": {
            "display_frame_1080p_untouched": display_frame_intact,
            "web_json_schema_intact": web_schema_keys_ok,
            "stabilizer_immunity": flicker_stats,
            "real_image_states": real_img_states,
        },
    }


def _merge_slots_for_payload(
    slot_pts_dict: Dict[str, List[List[int]]],
    committed_res: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    for s_name, pts in slot_pts_dict.items():
        r = committed_res.get(s_name, {})
        merged[s_name] = {
            "points": pts,
            "occupied": bool(r.get("occupied", False)),
            "alignment": str(r.get("alignment", "NONE")),
            "cable_state": str(r.get("cable_state", "NONE")),
            "cable_connected": bool(r.get("cable_connected", False)),
            "cable_charger": r.get("cable_charger"),
            "car_det_score": float(r.get("det_score", r.get("confidence", 0.0))),
            "settling": bool(r.get("settling", False)),
        }
    return merged


def _test_stabilizer_immunity(stab: SlotStateStabilizer) -> Dict[str, Any]:
    t = 10.0

    def _mk(occ: bool, align: str = "ALIGNED", ang: float = 5.0, dist: float = 15.0) -> Dict[str, Any]:
        return {
            "Slot 1": {
                "occupied": occ, "alignment": align if occ else "NONE",
                "confidence": 0.95, "ang_dev": ang, "min_boundary_dist": dist,
                "cable_state": "NONE", "cable_connected": False, "cable_charger": None,
                "cable_confidence": 0.0, "cable_ai_prob": 0.0, "cable_in_slot": False, "cable_touches_car": False,
            }
        }

    stab.update(_mk(True, "ALIGNED"), motion_ratios={"Slot 1": 0.0}, now=t)

    t += 0.06
    out1 = stab.update(_mk(False, "NONE"), motion_ratios={"Slot 1": 0.0}, now=t)
    spike1_blocked = bool(out1["Slot 1"]["occupied"] is True)
    t += 0.06
    stab.update(_mk(True, "ALIGNED"), motion_ratios={"Slot 1": 0.0}, now=t)

    abab_blocked = True
    for i in range(10):
        t += 0.06
        out_ab = stab.update(
            _mk(True, "MISALIGNED" if i % 2 == 0 else "ALIGNED", ang=48.0 if i % 2 == 0 else 5.0, dist=-5.0 if i % 2 == 0 else 15.0),
            motion_ratios={"Slot 1": 0.0},
            now=t,
        )
        if out_ab["Slot 1"]["alignment"] != "ALIGNED":
            abab_blocked = False

    motion_blocked = True
    for _ in range(6):
        t += 0.06
        out_m = stab.update(_mk(False, "NONE"), motion_ratios={"Slot 1": 0.14}, now=t)
        if out_m["Slot 1"]["occupied"] is not True:
            motion_blocked = False

    commit_frames = 0
    left_ok = False
    for step in range(1, 20):
        t += 0.06
        out_l = stab.update(_mk(False, "NONE"), motion_ratios={"Slot 1": 0.004}, now=t)
        if out_l["Slot 1"]["occupied"] is False:
            commit_frames = step
            left_ok = True
            break

    return {
        "single_frame_spike_blocked": spike1_blocked,
        "abab_jitter_blocked": abab_blocked,
        "hand_wave_motion_blocked": motion_blocked,
        "real_exit_committed": left_ok,
        "real_exit_commit_latency_ms": round(commit_frames * 60.0, 1),
    }


def _evaluate_real_images(
    mode: str,
    assets: Dict[str, Any],
    car_detector: EVCarDetector,
    cable_detector: EVCableDetector,
    opt_pipeline: Any,
) -> Dict[str, Any]:
    cases = [
        ("formex_empty_1080p", assets["empty_img"], assets["slots_empty"]),
        ("formex_4cars_1080p", assets["cars_img"], assets["slots_cars"]),
        ("formex_3cars_s2_empty", assets["cars_minus_s2"], assets["slots_cars"]),
        ("formex_s2_misaligned", assets["cars_s2_misaligned"], assets["slots_cars"]),
    ]
    out: Dict[str, Any] = {}
    for name, img, sl_pts in cases:
        stab = SlotStateStabilizer.create_low_latency() if (mode == "optimized" and hasattr(SlotStateStabilizer, "create_low_latency")) else SlotStateStabilizer()
        if mode == "baseline":
            committed, _, _, _, _ = _baseline_process_single_frame(
                img, None, False, sl_pts, assets["ev_pts"], car_detector, cable_detector, stab, 10.0
            )
        else:
            opt_pipeline.reset()
            committed, _, _, _ = opt_pipeline.process_frame(
                img, sl_pts, assets["ev_pts"], stab, now=10.0
            )
        out[name] = {
            s: {
                "occupied": bool(r.get("occupied", False)),
                "alignment": str(r.get("alignment", "NONE")),
                "cable_state": str(r.get("cable_state", "NONE")),
            }
            for s, r in sorted(committed.items())
        }
    return out


def _generate_comparison_report() -> None:
    base_path = OUT_DIR / "baseline_metrics.json"
    opt_path = OUT_DIR / "optimized_metrics.json"
    if not base_path.exists() or not opt_path.exists():
        raise FileNotFoundError("Cần chạy cả --mode baseline và --mode optimized trước khi --mode compare!")

    base = json.loads(base_path.read_text(encoding="utf-8"))
    opt = json.loads(opt_path.read_text(encoding="utf-8"))

    base_real = base["integrity_and_accuracy"]["real_image_states"]
    opt_real = opt["integrity_and_accuracy"]["real_image_states"]
    total_checks = 0
    matched_checks = 0
    mismatches: List[str] = []
    for img_name, slots_b in base_real.items():
        slots_o = opt_real.get(img_name, {})
        for s_name, st_b in slots_b.items():
            total_checks += 1
            st_o = slots_o.get(s_name, {})
            if st_b == st_o:
                matched_checks += 1
            else:
                mismatches.append(f"{img_name}/{s_name}: base={st_b} vs opt={st_o}")
    parity_pct = round(100.0 * matched_checks / max(1, total_checks), 2)

    def pct_delta(b_val: float, o_val: float) -> float:
        if abs(b_val) < 1e-9:
            return 0.0
        return round(((o_val - b_val) / b_val) * 100.0, 2)

    def speedup(b_val: float, o_val: float) -> float:
        if o_val <= 1e-9:
            return 0.0
        return round(b_val / o_val, 2)

    rows = [
        (
            "Xử lý 1 frame — Đứng yên + nhiễu cảnh quan ngoài (Workload A)",
            "ms/frame (Mean)",
            base["workloads"]["A_steady_parked_with_outer_clutter"]["total_ms"]["mean"],
            opt["workloads"]["A_steady_parked_with_outer_clutter"]["total_ms"]["mean"],
            "lower_is_better",
        ),
        (
            "Tốc độ AI hiệu dụng — Đứng yên (Workload A)",
            "FPS",
            base["workloads"]["A_steady_parked_with_outer_clutter"]["effective_ai_fps"],
            opt["workloads"]["A_steady_parked_with_outer_clutter"]["effective_ai_fps"],
            "higher_is_better",
        ),
        (
            "Xử lý 1 frame — Biến động cục bộ 1 ô (Workload B)",
            "ms/frame (Mean)",
            base["workloads"]["B_single_slot_changes"]["total_ms"]["mean"],
            opt["workloads"]["B_single_slot_changes"]["total_ms"]["mean"],
            "lower_is_better",
        ),
        (
            "Xử lý 1 frame — Full Active 0% Skip (Workload C, hiệu quả Master ROI)",
            "ms/frame (Mean)",
            base["workloads"]["C_full_active_no_skip"]["total_ms"]["mean"],
            opt["workloads"]["C_full_active_no_skip"]["total_ms"]["mean"],
            "lower_is_better",
        ),
        (
            "Xử lý 1 frame — Luồng hỗn hợp 24/7 (Workload D: 80% tĩnh / 20% động)",
            "ms/frame (Mean)",
            base["workloads"]["D_mixed_24_7_stream"]["total_ms"]["mean"],
            opt["workloads"]["D_mixed_24_7_stream"]["total_ms"]["mean"],
            "lower_is_better",
        ),
        (
            "Tốc độ AI hiệu dụng — Luồng hỗn hợp 24/7 (Workload D)",
            "FPS",
            base["workloads"]["D_mixed_24_7_stream"]["effective_ai_fps"],
            opt["workloads"]["D_mixed_24_7_stream"]["effective_ai_fps"],
            "higher_is_better",
        ),
        (
            "Độ trễ End-to-End (Camera → Hub/Web/ESP32): Xe vào ô ALIGNED",
            "ms",
            base["end_to_end_camera_to_hub_ms"]["car_arrive_empty_to_aligned"]["mean"],
            opt["end_to_end_camera_to_hub_ms"]["car_arrive_empty_to_aligned"]["mean"],
            "lower_is_better",
        ),
        (
            "Độ trễ End-to-End (Camera → Hub/Web/ESP32): Xe chéo/lệch vạch + ảnh zoom ROI",
            "ms",
            base["end_to_end_camera_to_hub_ms"]["car_misalign_with_roi_snapshot"]["mean"],
            opt["end_to_end_camera_to_hub_ms"]["car_misalign_with_roi_snapshot"]["mean"],
            "lower_is_better",
        ),
        (
            "Độ trễ End-to-End (Camera → Hub/Web/ESP32): Xe rời ô",
            "ms",
            base["end_to_end_camera_to_hub_ms"]["car_leave_occupied_to_empty"]["mean"],
            opt["end_to_end_camera_to_hub_ms"]["car_leave_occupied_to_empty"]["mean"],
            "lower_is_better",
        ),
        (
            "Độ trễ End-to-End trung bình mọi chuyển trạng thái",
            "ms",
            base["end_to_end_camera_to_hub_ms"]["overall_transition_avg_ms"],
            opt["end_to_end_camera_to_hub_ms"]["overall_transition_avg_ms"],
            "lower_is_better",
        ),
        (
            "Độ trễ chuyển tiếp từ chốt AI → gọi WebBridge (bỏ vòng UI thread)",
            "ms",
            base["end_to_end_camera_to_hub_ms"]["ai_commit_to_bridge_dispatch_ms"]["mean"],
            opt["end_to_end_camera_to_hub_ms"]["ai_commit_to_bridge_dispatch_ms"]["mean"],
            "lower_is_better",
        ),
    ]

    csv_dir = OUT_DIR / "csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    csv_path = csv_dir / "before_vs_after_latency.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Metric", "Unit", "Baseline_Before", "Optimized_After", "Delta_Pct", "Speedup_Factor", "Verdict"])
        for name, unit, b_v, o_v, direction in rows:
            dp = pct_delta(b_v, o_v)
            sp = speedup(b_v, o_v) if direction == "lower_is_better" else speedup(o_v, b_v)
            improved = (o_v < b_v) if direction == "lower_is_better" else (o_v > b_v)
            verdict = "GIAM TRE / TANG TOC" if improved else "KHONG CAI THIEN"
            w.writerow([name, unit, b_v, o_v, f"{dp:+.2f}%", f"{sp:.2f}x", verdict])

    summary_json = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "state_parity_pct": parity_pct,
        "state_parity_checked": f"{matched_checks}/{total_checks}",
        "mismatches": mismatches,
        "master_roi_pixel_reduction_pct": opt["master_roi_pixel_reduction_pct"],
        "display_frame_1080p_untouched": opt["integrity_and_accuracy"]["display_frame_1080p_untouched"],
        "web_json_schema_intact": opt["integrity_and_accuracy"]["web_json_schema_intact"],
        "baseline": base,
        "optimized": opt,
    }
    (OUT_DIR / "comparison_report.json").write_text(
        json.dumps(summary_json, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    charts_dir = OUT_DIR / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    chart_files: List[str] = []
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.2), dpi=140)
        wl_labels = ["A: Đứng yên\n(+nhiễu ngoài)", "B: Đổi 1 ô\ncục bộ", "C: Full Active\n(0% skip)", "D: Hỗn hợp\n24/7 (80/20)"]
        b_wl = [
            base["workloads"]["A_steady_parked_with_outer_clutter"]["total_ms"]["mean"],
            base["workloads"]["B_single_slot_changes"]["total_ms"]["mean"],
            base["workloads"]["C_full_active_no_skip"]["total_ms"]["mean"],
            base["workloads"]["D_mixed_24_7_stream"]["total_ms"]["mean"],
        ]
        o_wl = [
            opt["workloads"]["A_steady_parked_with_outer_clutter"]["total_ms"]["mean"],
            opt["workloads"]["B_single_slot_changes"]["total_ms"]["mean"],
            opt["workloads"]["C_full_active_no_skip"]["total_ms"]["mean"],
            opt["workloads"]["D_mixed_24_7_stream"]["total_ms"]["mean"],
        ]
        x = np.arange(len(wl_labels))
        width = 0.36
        ax0 = axes[0]
        r1 = ax0.bar(x - width / 2, b_wl, width, label="Trước tối ưu (Baseline)", color="#ef4444", alpha=0.88)
        r2 = ax0.bar(x + width / 2, o_wl, width, label="Sau 4 tối ưu (ROI/Reducto)", color="#10b981", alpha=0.92)
        ax0.set_title("Độ trễ xử lý AI mỗi khung hình 1080p (thấp hơn = tốt hơn)", fontsize=11, fontweight="bold")
        ax0.set_ylabel("Thời gian xử lý (ms/frame)")
        ax0.set_xticks(x)
        ax0.set_xticklabels(wl_labels, fontsize=9)
        ax0.grid(axis="y", linestyle="--", alpha=0.35)
        ax0.legend()
        for bars in (r1, r2):
            for bar in bars:
                h = bar.get_height()
                ax0.annotate(f"{h:.1f}", (bar.get_x() + bar.get_width() / 2, h),
                             ha="center", va="bottom", fontsize=8.5, xytext=(0, 3), textcoords="offset points")

        e2e_labels = ["Xe vào ô\n(ALIGNED)", "Xe lệch vạch\n(+Ảnh ROI)", "Xe rời ô\n(EMPTY)", "Trung bình\nE2E"]
        b_e2e = [
            base["end_to_end_camera_to_hub_ms"]["car_arrive_empty_to_aligned"]["mean"],
            base["end_to_end_camera_to_hub_ms"]["car_misalign_with_roi_snapshot"]["mean"],
            base["end_to_end_camera_to_hub_ms"]["car_leave_occupied_to_empty"]["mean"],
            base["end_to_end_camera_to_hub_ms"]["overall_transition_avg_ms"],
        ]
        o_e2e = [
            opt["end_to_end_camera_to_hub_ms"]["car_arrive_empty_to_aligned"]["mean"],
            opt["end_to_end_camera_to_hub_ms"]["car_misalign_with_roi_snapshot"]["mean"],
            opt["end_to_end_camera_to_hub_ms"]["car_leave_occupied_to_empty"]["mean"],
            opt["end_to_end_camera_to_hub_ms"]["overall_transition_avg_ms"],
        ]
        x2 = np.arange(len(e2e_labels))
        ax1 = axes[1]
        r3 = ax1.bar(x2 - width / 2, b_e2e, width, label="Trước tối ưu (Baseline)", color="#f97316", alpha=0.88)
        r4 = ax1.bar(x2 + width / 2, o_e2e, width, label="Sau 4 tối ưu (ROI/Reducto)", color="#0ea5e9", alpha=0.92)
        ax1.set_title("Độ trễ End-to-End: Camera RTSP → Hub/Web/ESP32 (ms)", fontsize=11, fontweight="bold")
        ax1.set_ylabel("Độ trễ thực đo (ms)")
        ax1.set_xticks(x2)
        ax1.set_xticklabels(e2e_labels, fontsize=9)
        ax1.set_ylim(0, max(b_e2e + o_e2e) * 1.22)
        ax1.grid(axis="y", linestyle="--", alpha=0.35)
        ax1.legend(loc="upper right")
        for bars in (r3, r4):
            for bar in bars:
                h = bar.get_height()
                ax1.annotate(f"{h:.0f}", (bar.get_x() + bar.get_width() / 2, h),
                             ha="center", va="bottom", fontsize=8.5, xytext=(0, 3), textcoords="offset points")

        plt.tight_layout()
        c1 = charts_dir / "01_before_vs_after_latency.png"
        fig.savefig(c1, dpi=140)
        plt.close(fig)
        chart_files.append("charts/01_before_vs_after_latency.png")
    except Exception as exc:
        print(f"[WARN] Không thể vẽ biểu đồ matplotlib: {exc}")

    md_lines = [
        "# Báo cáo Đối chiếu Thực nghiệm: Trước vs. Sau 4 Tối ưu Giản lược Cảnh quan (Master ROI + Reducto Diff Gate)",
        f"- **Thời điểm tạo:** `{summary_json['generated_at']}`",
        f"- **Phần cứng suy luận ONNX:** `{opt['device']}`",
        f"- **Tỷ lệ loại bỏ pixel cảnh quan thừa ngoài sa bàn (Master ROI):** **{opt['master_roi_pixel_reduction_pct']:.1f}%** diện tích khung hình 1080p",
        f"- **Độ nguyên vẹn hiển thị 1080p trên `camera_vision`:** `{'NGUYÊN VẸN 100% (0 pixel bị chỉnh sửa)' if opt['integrity_and_accuracy']['display_frame_1080p_untouched'] else 'BI THAY DOI'}`",
        f"- **Độ nguyên vẹn định dạng JSON gửi Web / ESP32:** `{'GIỮ NGUYÊN 100%' if opt['integrity_and_accuracy']['web_json_schema_intact'] else 'THAY DOI'}`",
        f"- **Độ khớp trạng thái nhận diện trên ảnh 1080p thực tế (Baseline vs. Optimized):** **{parity_pct:.2f}%** (`{matched_checks}/{total_checks}` ô)",
        "",
        "## 1. Bảng Đối chiếu Hiệu năng & Độ trễ (Trước vs. Sau)",
        "",
        "| Chỉ số đo đạc | Đơn vị | Trước tối ưu (Baseline) | Sau 4 tối ưu (Optimized) | Thay đổi (%) | Hệ số tăng tốc | Đánh giá |",
        "|---|---|---:|---:|---:|---:|:---:|",
    ]

    for name, unit, b_v, o_v, direction in rows:
        dp = pct_delta(b_v, o_v)
        sp = speedup(b_v, o_v) if direction == "lower_is_better" else speedup(o_v, b_v)
        improved = (o_v < b_v) if direction == "lower_is_better" else (o_v > b_v)
        tag = "**TỐT HƠN**" if improved else "CẦN XEM LẠI"
        md_lines.append(f"| {name} | {unit} | {b_v:.2f} | **{o_v:.2f}** | **{dp:+.2f}%** | **{sp:.2f}x** | {tag} |")

    md_lines += [
        "",
        "## 2. Phân rã Từng Chặng Xử lý (Workload A — Đứng yên + Nhiễu cảnh quan ngoài & Workload C — Full Active)",
        "",
        "| Chặng xử lý | Baseline A (ms) | Optimized A (ms) | Baseline C Full (ms) | Optimized C Full (ms) |",
        "|---|---:|---:|---:|---:|",
        f"| Kiểm tra che khuất sa bàn (`scene`) | {base['workloads']['A_steady_parked_with_outer_clutter']['breakdown_ms']['scene_ms']['mean']:.2f} | **{opt['workloads']['A_steady_parked_with_outer_clutter']['breakdown_ms']['scene_ms']['mean']:.2f}** | {base['workloads']['C_full_active_no_skip']['breakdown_ms']['scene_ms']['mean']:.2f} | **{opt['workloads']['C_full_active_no_skip']['breakdown_ms']['scene_ms']['mean']:.2f}** |",
        f"| Lọc thay đổi ROI (`diff gate`) | {base['workloads']['A_steady_parked_with_outer_clutter']['breakdown_ms']['diff_ms']['mean']:.2f} | **{opt['workloads']['A_steady_parked_with_outer_clutter']['breakdown_ms']['diff_ms']['mean']:.2f}** | — | — |",
        f"| Nhận diện xe 4 ô (`car_detector`) | {base['workloads']['A_steady_parked_with_outer_clutter']['breakdown_ms']['car_ms']['mean']:.2f} | **{opt['workloads']['A_steady_parked_with_outer_clutter']['breakdown_ms']['car_ms']['mean']:.2f}** | {base['workloads']['C_full_active_no_skip']['breakdown_ms']['car_ms']['mean']:.2f} | **{opt['workloads']['C_full_active_no_skip']['breakdown_ms']['car_ms']['mean']:.2f}** |",
        f"| Nhận diện dây & cổng sạc (`cable_detector`) | {base['workloads']['A_steady_parked_with_outer_clutter']['breakdown_ms']['cable_ms']['mean']:.2f} | **{opt['workloads']['A_steady_parked_with_outer_clutter']['breakdown_ms']['cable_ms']['mean']:.2f}** | {base['workloads']['C_full_active_no_skip']['breakdown_ms']['cable_ms']['mean']:.2f} | **{opt['workloads']['C_full_active_no_skip']['breakdown_ms']['cable_ms']['mean']:.2f}** |",
        "",
        "## 3. Tỷ lệ Bỏ qua Tính toán Thừa (Reducto ROI Diff Gate)",
        f"- **Workload A (Đứng yên + nhiễu cảnh quan ngoài):** bỏ qua **{opt['workloads']['A_steady_parked_with_outer_clutter']['car_slot_skip_rate_pct']:.1f}%** lượt chạy `car_detector` và **{opt['workloads']['A_steady_parked_with_outer_clutter']['cable_skip_rate_pct']:.1f}%** lượt chạy `cable_detector` (vẫn tái kiểm chứng định kỳ mỗi 1.0 giây).",
        f"- **Workload B (Chỉ 1 ô thay đổi):** bỏ qua **{opt['workloads']['B_single_slot_changes']['car_slot_skip_rate_pct']:.1f}%** lượt xử lý trên 3 ô đứng yên còn lại.",
        f"- **Workload D (Luồng hỗn hợp 24/7):** bỏ qua **{opt['workloads']['D_mixed_24_7_stream']['car_slot_skip_rate_pct']:.1f}%** lượt chạy `car_detector` và **{opt['workloads']['D_mixed_24_7_stream']['cable_skip_rate_pct']:.1f}%** lượt chạy `cable_detector`.",
        "",
        "## 4. Kiểm định Chống Nhiễu Chốt Trạng thái (Stabilizer Immunity)",
        "| Kịch bản nhiễu | Baseline | Optimized (Low-Latency) |",
        "|---|:---:|:---:|",
    ]
    bi = base["integrity_and_accuracy"]["stabilizer_immunity"]
    oi = opt["integrity_and_accuracy"]["stabilizer_immunity"]
    md_lines += [
        f"| Chặn nhiễu 1 frame mất xe giả | {'PASS' if bi['single_frame_spike_blocked'] else 'FAIL'} | **{'PASS' if oi['single_frame_spike_blocked'] else 'FAIL'}** |",
        f"| Chặn dao động xen kẽ A-B-A-B (10 frame) | {'PASS' if bi['abab_jitter_blocked'] else 'FAIL'} | **{'PASS' if oi['abab_jitter_blocked'] else 'FAIL'}** |",
        f"| Chặn nhiễu tay vẫy ngang qua (0.36s) | {'PASS' if bi['hand_wave_motion_blocked'] else 'FAIL'} | **{'PASS' if oi['hand_wave_motion_blocked'] else 'FAIL'}** |",
        f"| Chốt đúng khi xe rời đi thật (thời gian chốt) | {'PASS' if bi['real_exit_committed'] else 'FAIL'} ({bi['real_exit_commit_latency_ms']:.0f} ms) | **{'PASS' if oi['real_exit_committed'] else 'FAIL'} ({oi['real_exit_commit_latency_ms']:.0f} ms)** |",
        "",
        "## 5. Danh sách File Output đã xuất",
        "- `baseline_metrics.json` — Số liệu thực đo trước tối ưu",
        "- `optimized_metrics.json` — Số liệu thực đo sau 4 tối ưu",
        "- `comparison_report.json` — Dữ liệu JSON đối chiếu đầy đủ",
        "- `csv/before_vs_after_latency.csv` — Bảng CSV đối chiếu mở trực tiếp bằng Excel",
        "- `evaluation_summary.md` — Báo cáo tóm tắt này",
    ]
    for cf in chart_files:
        md_lines.append(f"- `{cf}` — Biểu đồ cột đối chiếu độ trễ")

    (OUT_DIR / "evaluation_summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"[OK] Đã xuất toàn bộ báo cáo đối chiếu tại: {OUT_DIR}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["baseline", "optimized", "compare"], required=True)
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.mode == "compare":
        _generate_comparison_report()
        return

    report = _run_benchmark(args.mode)
    out_file = OUT_DIR / f"{args.mode}_metrics.json"
    out_file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[OK] Đã lưu kết quả {args.mode} tại: {out_file}")
    print(json.dumps({
        "mode": report["mode"],
        "workload_A_ms": report["workloads"]["A_steady_parked_with_outer_clutter"]["total_ms"]["mean"],
        "workload_C_ms": report["workloads"]["C_full_active_no_skip"]["total_ms"]["mean"],
        "workload_D_ms": report["workloads"]["D_mixed_24_7_stream"]["total_ms"]["mean"],
        "e2e_avg_ms": report["end_to_end_camera_to_hub_ms"]["overall_transition_avg_ms"],
        "dispatch_ms": report["end_to_end_camera_to_hub_ms"]["ai_commit_to_bridge_dispatch_ms"]["mean"],
    }, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
