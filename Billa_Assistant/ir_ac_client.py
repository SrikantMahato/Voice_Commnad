"""
AC & Set-Top-Box Bridge Client:
1. Broadlink RM4 Mini / RM4 Pro local Wi-Fi IR Blaster (discover, learn IR remote codes, send IR)
2. Home Assistant REST API (climate.* and media_player.*)
3. Custom Webhook URL fallback
"""
from __future__ import annotations

import base64
import json
import os
import time
from typing import Any, Dict, List, Optional

import broadlink
import requests


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IR_CODES_PATH = os.path.join(BASE_DIR, "billa_ir_codes.json")


class BroadlinkError(Exception):
    """Structured error from Broadlink IR Blaster."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class BroadlinkIRClient:
    """Manages Broadlink RM devices on LAN and learned IR codes."""

    def __init__(self, codes_path: str = IR_CODES_PATH):
        self.codes_path = codes_path
        self.codes: Dict[str, str] = self._load_codes()
        self._device_cache = None

    def _load_codes(self) -> Dict[str, str]:
        if os.path.exists(self.codes_path):
            try:
                with open(self.codes_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_codes(self) -> None:
        with open(self.codes_path, "w", encoding="utf-8") as f:
            json.dump(self.codes, f, indent=2)

    def list_learned_keys(self) -> List[str]:
        return sorted(self.codes.keys())

    def discover_devices(self, timeout: int = 4) -> List[Dict[str, Any]]:
        try:
            devs = broadlink.discover(timeout=timeout)
        except Exception as exc:
            raise BroadlinkError(f"Broadlink scan failed: {exc}") from exc

        results: List[Dict[str, Any]] = []
        for d in devs:
            mac_str = ":".join(f"{b:02x}" for b in d.mac)
            results.append({
                "host": d.host[0],
                "port": d.host[1],
                "mac": mac_str,
                "model": getattr(d, "model", "Broadlink RM"),
                "devtype": hex(getattr(d, "devtype", 0)),
            })
        return results

    def _connect_device(self, host: str = "") -> Any:
        try:
            devs = broadlink.discover(timeout=4, discover_ip_address=host) if host else broadlink.discover(timeout=4)
        except Exception as exc:
            raise BroadlinkError(f"Could not locate Broadlink IR blaster: {exc}") from exc
        if not devs:
            raise BroadlinkError("No Broadlink RM IR blaster found on your Wi-Fi.")
        dev = devs[0]
        if not dev.auth():
            raise BroadlinkError("Broadlink authentication failed. Unlock device in Broadlink app.")
        self._device_cache = dev
        return dev

    def learn_code(self, slot_name: str, host: str = "", wait_seconds: int = 12) -> str:
        """Put Broadlink in learning mode and save received IR packet under slot_name."""
        dev = self._connect_device(host=host)
        if not hasattr(dev, "enter_learning"):
            raise BroadlinkError("Connected Broadlink device does not support IR learning.")
        dev.enter_learning()
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            try:
                packet = dev.check_data()
                if packet:
                    b64 = base64.b64encode(packet).decode("ascii")
                    self.codes[slot_name] = b64
                    self._save_codes()
                    return slot_name
            except Exception:
                pass
            time.sleep(0.6)
        raise BroadlinkError(f"Timed out waiting for remote press for '{slot_name}'.")

    def send_slot(self, slot_name: str, host: str = "") -> bool:
        b64 = self.codes.get(slot_name)
        if not b64:
            return False
        dev = self._connect_device(host=host)
        dev.send_data(base64.b64decode(b64))
        return True


def dispatch_home_assistant(
    ha_url: str,
    ha_token: str,
    entity_id: str,
    domain: str,
    service: str,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Call Home Assistant REST service endpoint."""
    base = (ha_url or "").rstrip("/")
    if not (base and ha_token and entity_id):
        return {"skipped": True}
    url = f"{base}/api/services/{domain}/{service}"
    headers = {
        "Authorization": f"Bearer {ha_token}",
        "Content-Type": "application/json",
    }
    payload = {"entity_id": entity_id, **(data or {})}
    resp = requests.post(url, headers=headers, json=payload, timeout=6)
    resp.raise_for_status()
    return {"target": "home_assistant", "status_code": resp.status_code}
