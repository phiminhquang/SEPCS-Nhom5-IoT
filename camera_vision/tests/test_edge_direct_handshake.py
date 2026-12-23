#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kiểm thử tự động End-to-End cho cơ chế Bắt tay Trực tiếp tại Biên (Edge-First Handshake)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BASE_DIR.parent
sys.path.insert(0, str(BASE_DIR))
sys.path.insert(0, str(PROJECT_DIR / "cloud_hub"))

from core.esp_edge_link import EspEdgeLink  # noqa: E402
from core.web_bridge import SepcsWebBridge, build_camera_payload  # noqa: E402
from sepcs_cloud_hub import SepcsFusionHub  # noqa: E402


class _DummyMqtt:
    def __init__(self) -> None:
        self.connected = True
        self.published: List[Tuple[str, Any]] = []

    def publish(self, topic: str, payload: Any, qos: int = 0, retain: bool = False) -> bool:
        self.published.append((topic, payload))
        return True


class _MockEsp32UdpNode:
    """Mô phỏng chính xác giao thức UDP LAN của firmware/esp32/esp_slave/esp_slave.ino (cổng 18892)."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.ip, self.port = self.sock.getsockname()
        self.running = False
        self.thread: Optional[threading.Thread] = None

        self.received_packets: List[Dict[str, Any]] = []
        self.cam_occupied = [0, 0, 0, 0]
        self.cam_cable = [0, 0, 0, 0]
        self.cam_aligned = [1, 1, 1, 1]
        self.cam_align_code = [0, 0, 0, 0]
        self.cam_cable_code = [0, 0, 0, 0]
        self.cam_occluded = False
        self.cam_pccc = False
        self.gate = "CLOSED"
        self.last_sync_seq = 0
        self.lock = threading.Lock()

    def start(self) -> None:
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.running = False
        try:
            self.sock.close()
        except OSError:
            pass
        if self.thread is not None:
            self.thread.join(timeout=1.0)

    def send_beacon(self, discovery_port: int) -> None:
        beacon = {
            "type": "SEPCS_ESP_BEACON",
            "board": "ESP32",
            "profile": "ESP32_REAL_BOARD",
            "localIp": self.ip,
            "lanPort": self.port,
            "state": "NORMAL",
            "priorityLevel": "P5",
            "camFusion": False,
        }
        self.sock.sendto(json.dumps(beacon).encode("utf-8"), ("127.0.0.1", discovery_port))

    def _build_status(self) -> Dict[str, Any]:
        slots = []
        for idx in range(4):
            occ = bool(self.cam_occupied[idx])
            charging = occ and bool(self.cam_aligned[idx]) and bool(self.cam_cable[idx]) and not self.cam_occluded
            slots.append(
                {
                    "id": f"A0{idx + 1}",
                    "occupied": occ,
                    "status": "CHARGING" if charging else ("PARKED" if occ else "EMPTY"),
                    "cable": "CONNECTED" if charging else "NONE",
                    "tempActive": charging,
                    "tempC": 33.5 if charging else None,
                    "tempOk": True,
                    "ror": 0.02 if charging else 0.0,
                    "distCm": 3.2 if occ else 200.0,
                    "ultraOk": True,
                    "confirmSec": 3 if occ else 0,
                    "confirmTargetSec": 3 if occ else 30,
                    "alignBlocked": occ and (not bool(self.cam_aligned[idx])),
                    "occludedBlocked": False,
                    "chargePower": 100 if charging else 0,
                }
            )
        return {
            "board": "ESP32",
            "profile": "ESP32_REAL_BOARD",
            "localIp": self.ip,
            "lanPort": self.port,
            "syncSeq": self.last_sync_seq,
            "edgePaired": True,
            "edgePeer": "camera_vision",
            "temperature": 33.5 if any(s["tempActive"] for s in slots) else None,
            "temp_ok": True,
            "gas_adc": 320,
            "gas_pct": 8,
            "gas_ok": True,
            "parked_count": sum(1 for s in slots if s["occupied"]),
            "camFusion": True,
            "camOccluded": self.cam_occluded,
            "state": "TRIPPED" if self.cam_pccc else "NORMAL",
            "priorityLevel": "P0" if self.cam_pccc else "P5",
            "priorityReason": "Mock ESP32 Edge OK",
            "latched": self.cam_pccc,
            "safe_for_reset": not self.cam_pccc,
            "reset_wait_ms": 0,
            "actuators": {
                "relay": "TRIPPED" if self.cam_pccc else ("ON" if any(s["chargePower"] > 0 for s in slots) else "OFF"),
                "fanLevel": 100 if self.cam_pccc else 25,
                "buzzer": "ON" if self.cam_pccc else "OFF",
                "gate": "OPEN" if self.cam_pccc else self.gate,
            },
            "slots": slots,
        }

    def _loop(self) -> None:
        while self.running:
            try:
                raw, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                msg = json.loads(raw.decode("utf-8", errors="ignore"))
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue

            with self.lock:
                self.received_packets.append(msg)
                seq = int(msg.get("syncSeq") or 0)
                if seq > 0:
                    self.last_sync_seq = seq
                pkt_type = str(msg.get("type") or "").upper()
                if pkt_type not in ("SEPCS_EDGE_HELLO", "SEPCS_EDGE_PING"):
                    if isinstance(msg.get("camOccupied"), list):
                        self.cam_occupied = [int(bool(x)) for x in msg["camOccupied"][:4]]
                    if isinstance(msg.get("camCable"), list):
                        self.cam_cable = [int(bool(x)) for x in msg["camCable"][:4]]
                    if isinstance(msg.get("camAligned"), list):
                        self.cam_aligned = [int(bool(x)) for x in msg["camAligned"][:4]]
                    if isinstance(msg.get("camAlignCode"), list):
                        self.cam_align_code = [int(x) for x in msg["camAlignCode"][:4]]
                    if isinstance(msg.get("camCableCode"), list):
                        self.cam_cable_code = [int(x) for x in msg["camCableCode"][:4]]
                    if "camOccluded" in msg:
                        self.cam_occluded = bool(msg["camOccluded"])
                    if "camPccc" in msg:
                        self.cam_pccc = bool(msg["camPccc"])
                    if str(msg.get("gate") or "").upper() in ("OPEN", "CLOSED"):
                        self.gate = str(msg["gate"]).upper()
                reply = self._build_status()
            try:
                self.sock.sendto(json.dumps(reply, separators=(",", ":")).encode("utf-8"), addr)
            except OSError:
                pass


def _pick_free_udp_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class TestDirectEdgeHandshake(unittest.TestCase):
    def setUp(self) -> None:
        self.esp = _MockEsp32UdpNode()
        self.esp.start()

    def tearDown(self) -> None:
        self.esp.stop()

    def test_01_esp_beacon_auto_discovers_and_pairs_camera(self) -> None:
        """ESP32 phát beacon SEPCS_ESP_BEACON -> Camera tự nhận diện & bắt tay 2 chiều không cần nhập IP tay."""
        disc_port = _pick_free_udp_port()
        paired_ev = threading.Event()
        tele_list: List[Dict[str, Any]] = []

        def _on_status(paired: bool, ip: str, rtt: Optional[float], _msg: str) -> None:
            if paired and ip:
                paired_ev.set()

        edge = EspEdgeLink(
            esp_host="",
            esp_port=self.esp.port,
            discovery_port=disc_port,
            enable_broadcast=False,
            on_status=_on_status,
            on_esp_telemetry=tele_list.append,
        )
        self.addCleanup(edge.stop)
        self.assertTrue(edge.start())

        self.esp.send_beacon(disc_port)
        self.assertTrue(paired_ev.wait(timeout=1.5), "Camera_Vision phải tự ghép cặp ngay khi nhận SEPCS_ESP_BEACON")

        snap = edge.snapshot()
        self.assertTrue(snap["paired"])
        self.assertEqual(snap["espIp"], self.esp.ip)
        self.assertEqual(snap["espPort"], self.esp.port)
        self.assertIsNotNone(snap["lastRttMs"])
        self.assertLess(snap["lastRttMs"], 50.0)
        self.assertGreaterEqual(len(tele_list), 1)

    def test_02_edge_first_handshake_then_single_fused_hub_upload_zero_duplicate_mqtt(self) -> None:
        """Camera bắt tay trực tiếp ESP32 trước (<25ms) -> gửi 1 gói FUSED sang Hub -> Hub KHÔNG gửi lặp /control MQTT."""
        edge = EspEdgeLink(
            esp_host=f"{self.esp.ip}:{self.esp.port}",
            discovery_port=0,
            enable_broadcast=False,
        )
        self.addCleanup(edge.stop)
        edge.start()

        slots = {
            "Slot 1": {"occupied": True, "alignment": "ALIGNED", "cable_state": "CONNECTED", "cable_charger": "EV1"},
            "Slot 2": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
            "Slot 3": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
            "Slot 4": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
        }
        barrier = {
            "enabled": True,
            "gateCommand": "OPEN",
            "statusCode": "OPEN_ENTRY",
            "statusText": "XE VAO - MO",
            "direction": "ENTRY",
            "carZone": "BEFORE_BARRIER",
            "lotFullDenied": False,
            "beforeCount": 1,
            "underCount": 0,
            "afterCount": 0,
        }
        cam_payload = build_camera_payload(slots, barrier_state=barrier)

        edge_res = edge.handshake_camera_payload(cam_payload, force_sync=True)
        self.assertTrue(edge_res["synced"], f"Bắt tay trực tiếp phải thành công: {edge_res}")
        self.assertEqual(edge_res["mode"], "direct_cam_esp_udp")
        self.assertLess(edge_res["rttMs"], 30.0)
        self.assertEqual(edge_res["gateSent"], "OPEN")
        self.assertEqual(edge_res["espStatus"]["actuators"]["gate"], "OPEN")
        self.assertEqual(edge_res["espStatus"]["slots"][0]["status"], "CHARGING")
        self.assertEqual(edge_res["espStatus"]["slots"][0]["tempC"], 33.5)

        hub = SepcsFusionHub()
        hub.mqtt = _DummyMqtt()
        hub.supabase_insert = lambda *_a, **_kw: True  # type: ignore[method-assign]
        cam_with_edge = dict(cam_payload, edgeHandshake=edge_res)
        hub_res = hub.ingest_camera(cam_with_edge)

        self.assertTrue(hub_res["accepted"])
        self.assertTrue(hub_res["lanSynced"])
        self.assertEqual(hub_res["handshakeMode"], "direct_cam_esp_udp")
        self.assertEqual(hub_res["espLanIp"], self.esp.ip)
        self.assertEqual(hub_res["espLanPort"], self.esp.port)

        ctrl_msgs = [p for tpc, p in hub.mqtt.published if tpc.endswith("/control")]
        self.assertEqual(len(ctrl_msgs), 0, f"Hub không được gửi lặp /control khi biên đã bắt tay: {ctrl_msgs}")

        fused_msgs = [p for tpc, p in hub.mqtt.published if tpc.endswith("/fused")]
        self.assertEqual(len(fused_msgs), 1)
        self.assertTrue(fused_msgs[0]["handshake"]["synced"])
        self.assertEqual(fused_msgs[0]["handshake"]["mode"], "direct_cam_esp_udp")
        self.assertEqual(fused_msgs[0]["esp"]["slots"][0]["status"], "CHARGING")

        cam_msgs = [p for tpc, p in hub.mqtt.published if tpc.endswith("/camera")]
        self.assertEqual(len(cam_msgs), 1)
        self.assertNotIn("edgeHandshake", cam_msgs[0])

    def test_03_edge_handshake_works_even_when_cloud_hub_is_offline(self) -> None:
        """Khi Cloud Hub / Internet / Web TẮT hoàn toàn, Camera_Vision vẫn bắt tay trực tiếp ESP32 tức thì."""
        closed_port = _pick_free_udp_port()
        edge = EspEdgeLink(
            esp_host=f"{self.esp.ip}:{self.esp.port}",
            discovery_port=0,
            enable_broadcast=False,
        )
        bridge = SepcsWebBridge(
            server_url=f"http://127.0.0.1:{closed_port}",
            edge_link=edge,
            enable_direct_esp=True,
        )
        edge.start()
        bridge.start()
        self.addCleanup(bridge.stop)
        self.addCleanup(edge.stop)

        slots = {
            "Slot 1": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
            "Slot 2": {"occupied": True, "alignment": "ALIGNED", "cable_state": "CONNECTED"},
            "Slot 3": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
            "Slot 4": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
        }
        barrier = {
            "enabled": True,
            "gateCommand": "OPEN",
            "statusCode": "OPEN_ENTRY",
            "direction": "ENTRY",
            "carZone": "BEFORE_BARRIER",
            "beforeCount": 1,
        }
        bridge.publish(slots, barrier_state=barrier)

        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            with self.esp.lock:
                if self.esp.cam_cable == [0, 1, 0, 0] and self.esp.gate == "OPEN":
                    break
            time.sleep(0.02)

        with self.esp.lock:
            self.assertEqual(self.esp.cam_occupied, [0, 1, 0, 0])
            self.assertEqual(self.esp.cam_cable, [0, 1, 0, 0])
            self.assertEqual(self.esp.gate, "OPEN")

    def test_04_fallback_to_hub_mqtt_when_esp_not_on_lan(self) -> None:
        """Khi không có ESP32 trên Wi-Fi LAN (vd: Wokwi), Hub tự động fallback sang EMQX MQTT."""
        hub = SepcsFusionHub()
        hub.mqtt = _DummyMqtt()
        hub.supabase_insert = lambda *_a, **_kw: True  # type: ignore[method-assign]
        hub.esp_lan_ip = ""

        slots = {f"Slot {i}": {"occupied": i == 1, "alignment": "ALIGNED", "cable_state": "CONNECTED" if i == 1 else "NONE"} for i in range(1, 5)}
        cam_payload = build_camera_payload(slots)
        cam_payload["edgeHandshake"] = {"mode": "discovering", "synced": False, "rttMs": None}

        res = hub.ingest_camera(cam_payload)
        self.assertTrue(res["accepted"])
        self.assertFalse(res["lanSynced"])
        self.assertEqual(res["handshakeMode"], "mqtt_fallback")

        ctrl_msgs = [p for tpc, p in hub.mqtt.published if tpc.endswith("/control")]
        self.assertEqual(len(ctrl_msgs), 1)
        self.assertEqual(ctrl_msgs[0]["camCable"], [1, 0, 0, 0])

    def test_05_manual_web_gate_override_respected_by_direct_edge(self) -> None:
        """Khi Web vừa điều khiển tay Barie, biên trực tiếp không ghi đè gate trong thời gian override."""
        edge = EspEdgeLink(
            esp_host=f"{self.esp.ip}:{self.esp.port}",
            discovery_port=0,
            enable_broadcast=False,
        )
        self.addCleanup(edge.stop)
        edge.start()
        edge.apply_manual_gate_override(20.0)

        slots = {f"Slot {i}": {"occupied": False, "alignment": "NONE"} for i in range(1, 5)}
        barrier = {"enabled": True, "gateCommand": "OPEN", "statusCode": "OPEN_ENTRY", "beforeCount": 1}
        cam_payload = build_camera_payload(slots, barrier_state=barrier)

        edge_res = edge.handshake_camera_payload(cam_payload, force_sync=True)
        self.assertTrue(edge_res["synced"])
        self.assertEqual(edge_res["gateSent"], "")
        with self.esp.lock:
            self.assertEqual(self.esp.gate, "CLOSED")

    def test_06_no_camera_to_web_state_sync_only_p2_misaligned_photo_event(self) -> None:
        """Trạng thái chỉ gửi thẳng ESP32 (0 HTTP /api/camera-slots); chỉ gửi 1 ảnh JPEG /api/camera-snapshot khi đỗ lệch P2."""
        http_events: List[Tuple[str, Dict[str, Any]]] = []
        ev_photo = threading.Event()
        ev_clear = threading.Event()

        class _RecHandler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                pass

            def do_POST(self) -> None:
                ln = int(self.headers.get("Content-Length", "0") or "0")
                body = json.loads(self.rfile.read(ln).decode("utf-8")) if ln > 0 else {}
                http_events.append((self.path, body))
                if self.path == "/api/camera-snapshot":
                    if body.get("cleared"):
                        ev_clear.set()
                    else:
                        ev_photo.set()
                resp = json.dumps({"ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _RecHandler)
        srv_port = srv.server_address[1]
        srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
        srv_thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        edge = EspEdgeLink(
            esp_host=f"{self.esp.ip}:{self.esp.port}",
            discovery_port=0,
            enable_broadcast=False,
        )
        bridge = SepcsWebBridge(
            server_url=f"http://127.0.0.1:{srv_port}",
            edge_link=edge,
            enable_direct_esp=True,
            enable_p2_photo_alert=True,
        )
        edge.start()
        bridge.start()
        self.addCleanup(bridge.stop)
        self.addCleanup(edge.stop)

        pts = [[40, 40], [180, 40], [180, 220], [40, 220]]
        frame = np.full((300, 300, 3), 120, dtype=np.uint8)

        slots_ok = {
            "Slot 1": {"occupied": True, "alignment": "ALIGNED", "cable_state": "CONNECTED", "points": pts},
            "Slot 2": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
            "Slot 3": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
            "Slot 4": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"},
        }
        bridge.publish(slots_ok, live_frame=frame)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            with self.esp.lock:
                if self.esp.cam_cable_code == [2, 0, 0, 0] and self.esp.cam_align_code == [1, 0, 0, 0]:
                    break
            time.sleep(0.02)
        with self.esp.lock:
            self.assertEqual(self.esp.cam_align_code, [1, 0, 0, 0])
            self.assertEqual(self.esp.cam_cable_code, [2, 0, 0, 0])
        time.sleep(0.15)
        self.assertEqual(len(http_events), 0, f"Bình thường không được gửi bất kỳ HTTP nào lên Web/Hub: {http_events}")

        import core.web_bridge as wb_mod
        saved = (wb_mod.P2_PHOTO_STABLE_SEC, wb_mod.P2_PHOTO_COOLDOWN_SEC, wb_mod.P2_CLEAR_STABLE_SEC)
        wb_mod.P2_PHOTO_STABLE_SEC = wb_mod.P2_PHOTO_COOLDOWN_SEC = wb_mod.P2_CLEAR_STABLE_SEC = 0.0
        self.addCleanup(lambda: [setattr(wb_mod, n, v) for n, v in zip(
            ("P2_PHOTO_STABLE_SEC", "P2_PHOTO_COOLDOWN_SEC", "P2_CLEAR_STABLE_SEC"), saved)])

        slots_bad = dict(slots_ok)
        slots_bad["Slot 1"] = {"occupied": True, "alignment": "MISALIGNED", "cable_state": "NONE", "points": pts}
        bridge.publish(slots_bad, live_frame=frame)
        self.assertTrue(ev_photo.wait(timeout=1.5), "Phải gửi đúng 1 ảnh JPEG P2 khi phát sinh đỗ lệch")
        with self.esp.lock:
            self.assertEqual(self.esp.cam_align_code, [3, 0, 0, 0])
            self.assertEqual(self.esp.cam_aligned, [0, 1, 1, 1])

        snap_calls = [(p, b) for p, b in http_events if p == "/api/camera-snapshot" and not b.get("cleared")]
        slot_calls = [(p, b) for p, b in http_events if p == "/api/camera-slots"]
        self.assertEqual(len(slot_calls), 0, "Không được gọi /api/camera-slots")
        self.assertEqual(len(snap_calls), 1)
        self.assertEqual(snap_calls[0][1]["slotId"], "A01")
        self.assertEqual(snap_calls[0][1]["alignment"], "MISALIGNED")
        self.assertTrue(str(snap_calls[0][1].get("imageDataUrl", "")).startswith("data:image/jpeg;base64,"))

        bridge.publish(slots_ok, live_frame=frame)
        self.assertTrue(ev_clear.wait(timeout=1.5), "Phải gửi gói cleared=True khi xe chỉnh thẳng")
        clear_calls = [(p, b) for p, b in http_events if p == "/api/camera-snapshot" and b.get("cleared")]
        self.assertEqual(len(clear_calls), 1)
        self.assertEqual(clear_calls[0][1]["slotId"], "A01")

    def test_06b_p2_photo_needs_stable_misalignment_and_cooldown(self) -> None:
        """Anh P2: lech on dinh >= 3s moi chup; gui xong nghi 30s (doi lech<->cheo khong gui lai); xoa sau 3s do dung."""
        from unittest import mock
        import core.web_bridge as wb_mod
        bridge = SepcsWebBridge(server_url="http://127.0.0.1:9", enable_p2_photo_alert=True)
        pts = [[40, 40], [180, 40], [180, 220], [40, 220]]
        frame = np.full((300, 300, 3), 120, dtype=np.uint8)

        def slots(al, occ=True):
            base = {f"Slot {k}": {"occupied": False, "alignment": "NONE", "cable_state": "NONE"} for k in (2, 3, 4)}
            base["Slot 1"] = {"occupied": occ, "alignment": al, "cable_state": "NONE", "points": pts}
            return base

        clock = {"t": 1000.0}
        sent = []

        def step(al, t, occ=True):
            clock["t"] = t
            with mock.patch.object(wb_mod.time, "monotonic", lambda: clock["t"]):
                bridge.publish(slots(al, occ), live_frame=frame)
            with bridge._lock:
                if "A01" in bridge._pending_rois:
                    sent.append(t)
                    bridge._pending_rois.pop("A01")
                    bridge._alerted_slots["A01"] = (al, t)
                clears = set(bridge._pending_clears)
                if "A01" in clears:
                    bridge._pending_clears.discard("A01")
                    bridge._alerted_slots.pop("A01", None)
            return "A01" in clears

        step("MISALIGNED", 1000.0)
        step("MISALIGNED", 1002.0)
        self.assertEqual(sent, [], "Chua lech du 3s thi khong gui anh")
        step("MISALIGNED", 1003.1)
        self.assertEqual(sent, [1003.1])
        step("TILTED", 1005.0)
        step("MISALIGNED", 1010.0)
        step("TILTED", 1030.0)
        self.assertEqual(sent, [1003.1], "Trong 30s nghi quan sat khong gui lai du doi lech <-> cheo")
        step("TILTED", 1033.2)
        self.assertEqual(sent, [1003.1, 1033.2], "Het 30s ma van lech -> gui 1 anh moi")
        self.assertFalse(step("ALIGNED", 1034.0), "Vua do dung chua du 3s -> chua xoa anh")
        step("MISALIGNED", 1035.0)
        self.assertFalse(step("ALIGNED", 1036.0))
        self.assertTrue(step("ALIGNED", 1039.1), "Do dung on dinh >= 3s -> xoa anh")

    def test_07_hub_snapshot_only_alerts_on_user_charge_attempt(self) -> None:
        """Cloud Hub chỉ cache ảnh đỗ lệch thụ động; CHỈ phát /alert_photo khi người dùng bấm cấp sạc."""
        import urllib.request
        import sepcs_cloud_hub as hub_mod  # cloud_hub/ da nam trong sys.path (dong 22)

        pub_events: List[Tuple[str, Any, bool]] = []

        class _FakeMqtt:
            connected = True

            def publish(self, topic: str, payload: Any, qos: int = 0, retain: bool = False) -> bool:
                pub_events.append((topic, payload, retain))
                return True

        fake_hub = hub_mod.SepcsFusionHub()
        fake_hub.mqtt = _FakeMqtt()  # type: ignore[assignment]
        orig_hub = hub_mod.HUB
        orig_tok = hub_mod.EV_DEVICE_TOKEN
        hub_mod.HUB = fake_hub
        hub_mod.EV_DEVICE_TOKEN = ""

        def _restore() -> None:
            hub_mod.HUB = orig_hub
            hub_mod.EV_DEVICE_TOKEN = orig_tok

        self.addCleanup(_restore)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), hub_mod.HubRequestHandler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def _post(path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                return json.loads(resp.read().decode("utf-8"))

        fake_img = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA=="

        res_passive = _post(
            "/api/camera-snapshot",
            {"slotId": "A01", "alignment": "MISALIGNED", "imageDataUrl": fake_img},
        )
        self.assertTrue(res_passive.get("ok"))
        self.assertTrue(res_passive.get("cached"))
        alert_pubs = [e for e in pub_events if e[0].endswith("/alert_photo")]
        self.assertEqual(len(alert_pubs), 0, f"Không được phát /alert_photo khi xe mới đỗ lệch thụ động: {alert_pubs}")
        self.assertEqual(fake_hub.latest_slot_snapshots.get("A01"), fake_img)

        res_click = _post(
            "/api/camera-snapshot",
            {"slotId": "A01", "alignment": "MISALIGNED", "userChargeAttempt": True},
        )
        self.assertTrue(res_click.get("ok"))
        self.assertEqual(res_click.get("alert", {}).get("imageDataUrl"), fake_img)
        self.assertTrue(res_click.get("alert", {}).get("userChargeAttempt"))
        alert_pubs = [e for e in pub_events if e[0].endswith("/alert_photo")]
        self.assertEqual(len(alert_pubs), 1)
        self.assertFalse(alert_pubs[0][2], "/alert_photo không được retain=True để tránh tự bật lại khi F5")
        self.assertTrue(alert_pubs[0][1].get("userChargeAttempt"))

        res_clear = _post("/api/camera-snapshot", {"slotId": "A01", "cleared": True})
        self.assertTrue(res_clear.get("cleared"))
        self.assertNotIn("A01", fake_hub.latest_slot_snapshots)
        alert_pubs = [e for e in pub_events if e[0].endswith("/alert_photo")]
        self.assertEqual(len(alert_pubs), 2)
        self.assertTrue(alert_pubs[1][1].get("cleared"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
