"""Giai ma ban tin UDP rut gon cua ESP32 ("c": 1).

Firmware (buildUdpStatusJson) bo cac truong dang o gia tri mac dinh de ban tin luon < 1 400 byte.
Ham expand_status() dien lai gia tri mac dinh de phan con lai cua Camera/Hub doc nhu ban tin day du.
Ban sao giong het nam trong cloud_hub/sepcs_cloud_hub.py (_expand_esp_status); test doi chieu 2 ban.
"""
from typing import Any, Dict, Optional

SLOT_DEFAULTS: Dict[str, Any] = {
    "occupied": False, "status": "EMPTY", "alignment": "NONE", "cable": "NONE",
    "tempActive": False, "tempC": None, "tempOk": True, "tempFault": False,
    "senseFault": False, "locked": False, "distCm": None, "ultraOk": True,
    "ultraOor": False, "chargePower": 0, "xtalk": False,
    "full": False, "stop": "",
}
TOP_DEFAULTS: Dict[str, Any] = {
    "gas_ok": True, "camFusion": False, "camOccluded": False, "tripSources": 0,
    "latched": False, "edgePaired": False, "espNowMasterPaired": False,
    "espNowMasterWebOk": False, "temperature": None, "priorityReason": "",
}


def expand_status(data: Dict[str, Any], prev: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Tra ve ban tin day du. Ban tin khong co "c": 1 (MQTT / firmware cu) tra ve nguyen ven.

    prev: ban tin day du gan nhat (vd. tu MQTT) de giu cac truong chi Web dung (soc, targetSoc...).
    """
    if not isinstance(data, dict) or data.get("c") != 1:
        return data
    out: Dict[str, Any] = dict(prev) if isinstance(prev, dict) else {}
    prev_slots = {str(s.get("id")): s for s in (out.get("slots") or []) if isinstance(s, dict)}
    out.update(TOP_DEFAULTS)
    out.update({k: v for k, v in data.items() if k not in ("slots", "actuators", "c", "pad")})
    act = dict(out.get("actuators") or {}) if isinstance(out.get("actuators"), dict) else {}
    act.update(data.get("actuators") or {})
    out["actuators"] = act
    slots = []
    for s in data.get("slots") or []:
        if not isinstance(s, dict):
            continue
        merged = dict(prev_slots.get(str(s.get("id")), {}))
        merged.update(SLOT_DEFAULTS)
        merged.update(s)
        slots.append(merged)
    out["slots"] = slots
    return out
