"""Ban tin UDP rut gon ESP32 ("c": 1): giai ma ve ban tin day du, Camera va Hub cho cung ket qua."""
import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "camera_vision"))
from core.esp_status_codec import SLOT_DEFAULTS, expand_status  # noqa: E402

COMPACT = {
    "board": "ESP32", "c": 1, "localIp": "192.168.1.150", "lanPort": 18892, "syncSeq": 7,
    "edgePaired": True, "gas_pct": 11, "parked_count": 1, "camFusion": True,
    "state": "NORMAL", "priorityLevel": "P4", "actuators": {"relay": "ON", "fanLevel": 0, "gate": "CLOSED"},
    "slots": [
        {"id": "A01", "occupied": True, "status": "CHARGING", "alignment": "ALIGNED", "cable": "CONNECTED",
         "tempActive": True, "tempC": 31.2, "distCm": 9.6, "chargePower": 100},
        {"id": "A02", "tempOk": False, "tempFault": True, "locked": True, "distCm": 30.1, "xtalk": True},
        {"id": "A03", "tempC": 18.1, "ultraOk": False, "senseFault": True},
        {"id": "A04", "tempC": 20.2, "distCm": 30.4},
    ],
}


def load_hub():
    spec = importlib.util.spec_from_file_location("sepcs_hub", ROOT / "cloud_hub" / "sepcs_cloud_hub.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class EspStatusCodecTest(unittest.TestCase):
    def test_full_message_unchanged(self):
        full = {"board": "ESP32", "slots": [{"id": "A01"}]}
        self.assertIs(expand_status(full), full)

    def test_defaults_filled(self):
        out = expand_status(COMPACT)
        self.assertNotIn("c", out)
        a04 = out["slots"][3]
        self.assertEqual(a04["status"], "EMPTY")
        self.assertFalse(a04["occupied"])
        self.assertTrue(a04["tempOk"])
        self.assertTrue(a04["ultraOk"])
        self.assertEqual(a04["chargePower"], 0)
        self.assertFalse(a04["xtalk"])                       # khong gui = khong nhieu cheo
        self.assertEqual(out["slots"][1]["tempOk"], False)
        self.assertTrue(out["slots"][1]["xtalk"])
        self.assertIsNone(out["slots"][1]["tempC"])
        self.assertFalse(out["slots"][2]["ultraOk"])
        self.assertIsNone(out["slots"][2]["distCm"])
        self.assertTrue(out["gas_ok"])
        self.assertFalse(out["camOccluded"])
        self.assertEqual(out["tripSources"], 0)
        for key in SLOT_DEFAULTS:
            for s in out["slots"]:
                self.assertIn(key, s)

    def test_keeps_web_only_fields_from_previous_full_message(self):
        prev = {"board": "ESP32", "deviceBootId": "b1", "priorityReason": "cu",
                "actuators": {"relay": "OFF", "buzzer": "OFF", "relayMode": "AUTO"},
                "slots": [{"id": "A01", "soc": 57, "targetSoc": 80, "tempFault": True}]}
        out = expand_status(COMPACT, prev)
        self.assertEqual(out["deviceBootId"], "b1")
        self.assertEqual(out["slots"][0]["soc"], 57)
        self.assertEqual(out["slots"][0]["targetSoc"], 80)
        self.assertFalse(out["slots"][0]["tempFault"])         # vang mat trong ban tin moi = mac dinh
        self.assertEqual(out["actuators"]["relay"], "ON")       # gia tri moi ghi de
        self.assertEqual(out["actuators"]["buzzer"], "OFF")     # truong chi MQTT duoc giu
        self.assertEqual(out["priorityReason"], "")             # khong gui = khong co ly do

    def test_hub_copy_matches_camera(self):
        hub = load_hub()
        self.assertEqual(hub._ESP_SLOT_DEFAULTS, SLOT_DEFAULTS)
        prev = {"slots": [{"id": "A01", "soc": 3}]}
        self.assertEqual(hub._expand_esp_status(COMPACT, prev), expand_status(COMPACT, prev))
        self.assertEqual(hub._expand_esp_status(COMPACT), expand_status(COMPACT))


    def test_charge_end_fields_clear_when_omitted(self):
        """21/12: "full" / "stop" chi gui khi co; ban tin sau khong co -> phai ve mac dinh (khong giu CHARGED/DISCHARGED cu)."""
        msg1 = {"c": 1, "slots": [{"id": "A01", "occupied": True, "status": "PARKED", "stop": "UNPLUG"},
                                   {"id": "A02", "occupied": True, "status": "PARKED", "full": True}]}
        full1 = expand_status(msg1)
        self.assertEqual(full1["slots"][0]["stop"], "UNPLUG")
        self.assertTrue(full1["slots"][1]["full"])
        msg2 = {"c": 1, "slots": [{"id": "A01", "occupied": True, "status": "CHARGING"}, {"id": "A02"}]}
        full2 = expand_status(msg2, full1)
        self.assertEqual(full2["slots"][0]["stop"], "")
        self.assertFalse(full2["slots"][1]["full"])

    def test_hub_session_stop_reason_mapping(self):
        hub = load_hub()
        f = hub.session_stop_reason
        self.assertEqual(f("TRIPPED", {"status": "PARKED", "stop": "MANUAL"}), "SAFETY_TRIP")
        self.assertEqual(f("NORMAL", {"status": "EMPTY", "stop": "UNPLUG"}), "VEHICLE_DEPARTED")
        self.assertEqual(f("NORMAL", {"status": "PARKED", "chargeFull": True}), "FULL")
        self.assertEqual(f("NORMAL", {"status": "PARKED", "full": True}), "FULL")
        self.assertEqual(f("NORMAL", {"status": "PARKED", "stopReason": "MANUAL"}), "MANUAL")
        self.assertEqual(f("NORMAL", {"status": "PARKED", "stop": "UNPLUG"}), "CABLE_UNPLUGGED")
        self.assertEqual(f("NORMAL", {"status": "PARKED", "stopReason": "relay"}), "RELAY_TRIP")
        self.assertEqual(f("NORMAL", {"status": "PARKED", "stop": "???"}), "MANUAL")
        self.assertEqual(f("NORMAL", None), "MANUAL")


if __name__ == "__main__":
    unittest.main()
