"""
Unified Smart Home Device Hub for Billa:
- Real Atomberg Smart Fan (Official Developer API + simulator fallback)
- Real Android TV / Google TV (Direct Wi-Fi ADB TCP/IP + Home Assistant + Webhook + simulator)
- AC & IR Appliances (Broadlink RM4 IR Blaster + Home Assistant Climate + Webhook + simulator)
"""
from __future__ import annotations

import copy
import json
import os
import re
import secrets
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests

from android_tv_client import AndroidTVClient, AndroidTVError
from atomberg_client import AtombergClient, AtombergError
from ir_ac_client import BroadlinkError, BroadlinkIRClient, dispatch_home_assistant
from scheduler import BillaScheduler


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "billa_config.json")
STATE_PATH = os.path.join(BASE_DIR, "billa_state.json")


DEFAULT_CONFIG: Dict[str, Any] = {
    "assistant_name": "Billa",
    "reply_lang": "auto",        # auto | bhojpuri | hindi | english
    "listen_lang": "hi-IN",      # hi-IN | en-IN
    "wake_mode": True,
    "fan_driver": {
        "driver": "auto",        # auto | simulator | atomberg | broadlink_ir | home_assistant | tasmota | webhook
        "name": "Smart Ceiling Fan",
        "tasmota_url": "",
        "fan_webhook_url": "",
    },
    "light_driver": {
        "driver": "auto",        # auto | simulator | home_assistant | tasmota | broadlink_ir | webhook
        "name": "Room Smart Light",
        "tasmota_url": "",
        "light_webhook_url": "",
    },
    "plug_driver": {
        "driver": "auto",        # auto | simulator | home_assistant | tasmota | webhook
        "name": "Smart Plug / Geyser",
        "tasmota_url": "",
        "plug_webhook_url": "",
    },
    "ai": {
        "provider": "gemini",    # gemini | openai
        "api_key": "",
        "city": "Patna",
    },
    "custom_scenes": [],
    "schedules": [],
    "tv_channels": {
        "Sony Sab": 110,
        "Aaj Tak": 501,
        "Star Sports": 401,
        "Colors": 107,
        "Star Plus": 103,
        "Zee TV": 105,
        "Discovery": 601,
        "Cartoon Network": 701,
        "Bhojpuri Cinema": 321,
    },
    "atomberg": {
        "enabled": False,
        "api_key": "",
        "refresh_token": "",
        "device_id": "",
        "device_name": "Atomberg Smart Fan",
        "devices": [],
    },
    "android_tv": {
        "enabled": False,
        "host": "",
        "port": 5555,
        "mac_address": "",
        "model": "Living Room Android TV",
    },
    "broadlink": {
        "enabled": False,
        "host": "",
        "model": "Broadlink IR Blaster",
    },
    "bridges": {
        "ac_webhook_url": "",
        "tv_webhook_url": "",
        "ha_url": "",
        "ha_token": "",
        "ha_fan_entity": "",
        "ha_light_entity": "",
        "ha_plug_entity": "",
        "ha_ac_entity": "",
        "ha_tv_entity": "",
    },
    "security": {
        "session_secret": "",
    },
    "users": [],
}

def _default_room_devices(room_title: str = "Bedroom") -> Dict[str, Any]:
    return {
        "fan": {
            "name": f"{room_title} Smart Fan",
            "power": False,
            "speed": 3,
            "sleep": False,
            "timer": 0,
            "led": False,
            "brightness": 80,
            "light_mode": "daylight",
            "swing": False,
            "reverse": False,
            "online": True,
            "mode": "simulator",
        },
        "ac": {
            "name": f"{room_title} Split AC",
            "power": False,
            "temperature": 24,
            "mode": "cool",
            "fan_speed": "auto",
            "online": True,
            "mode_source": "simulator",
        },
        "tv": {
            "name": f"{room_title} Smart TV",
            "power": False,
            "volume": 25,
            "muted": False,
            "channel": 101,
            "channel_name": "",
            "app": "Live TV",
            "kids_lock": False,
            "last_typed_text": "",
            "online": True,
            "mode_source": "simulator",
        },
        "light": {
            "name": f"{room_title} Smart Light",
            "power": False,
            "brightness": 80,
            "color": "warm",
            "online": True,
            "mode": "simulator",
        },
        "plug": {
            "name": f"{room_title} Smart Plug / Geyser",
            "power": False,
            "online": True,
            "mode": "simulator",
        },
    }


DEFAULT_STATE: Dict[str, Any] = {
    "active_room": "bedroom",
    "fan": _default_room_devices("Bedroom")["fan"],
    "ac": _default_room_devices("Bedroom")["ac"],
    "tv": _default_room_devices("Living Room")["tv"],
    "light": _default_room_devices("Bedroom")["light"],
    "plug": _default_room_devices("Bedroom")["plug"],
    "rooms": {
        "bedroom": _default_room_devices("Bedroom"),
        "hall": _default_room_devices("Hall"),
        "kitchen": _default_room_devices("Kitchen"),
    },
    "history": [],
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class FanBridgeError(Exception):
    """Error from non-Atomberg Fan driver (Tasmota, Home Assistant, Webhook)."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class LightBridgeError(Exception):
    """Error from Room Light driver."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class PlugBridgeError(Exception):
    """Error from Smart Plug / Geyser driver."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class SmartHomeHub:
    """Controller managing Atomberg Fan, Android TV, AC/IR Blaster, and Home Assistant bridges."""

    def __init__(self, config_path: str = CONFIG_PATH, state_path: str = STATE_PATH):
        self.config_path = config_path
        self.state_path = state_path
        self.config = self._load_json(self.config_path, DEFAULT_CONFIG)
        self.state = self._load_json(self.state_path, DEFAULT_STATE)

        at_cfg = self.config.get("atomberg", {})
        self.atomberg = AtombergClient(
            api_key=at_cfg.get("api_key", ""),
            refresh_token=at_cfg.get("refresh_token", ""),
        )
        tv_cfg = self.config.get("android_tv", {})
        self.android_tv = AndroidTVClient(
            host=tv_cfg.get("host", ""),
            port=int(tv_cfg.get("port", 5555) or 5555),
            mac_address=tv_cfg.get("mac_address", ""),
        )
        self.ir_client = BroadlinkIRClient()
        self._ensure_security_defaults()
        self._ensure_rooms_sync()
        self.scheduler = BillaScheduler(
            execute_callback=self._run_scheduled_action,
            schedules_provider=lambda: self.config.get("schedules", []),
        )

    def _ensure_security_defaults(self) -> None:
        sec = self.config.setdefault("security", {})
        changed = False
        if not sec.get("session_secret"):
            sec["session_secret"] = secrets.token_hex(32)
            changed = True
        for legacy_key in ("pin_enabled", "pin_salt", "pin_hash", "is_default_pin"):
            if legacy_key in sec:
                sec.pop(legacy_key, None)
                changed = True
        if not isinstance(self.config.get("users"), list):
            self.config["users"] = []
            changed = True
        if changed:
            self._save_config()

    def get_session_secret(self) -> str:
        self._ensure_security_defaults()
        return self.config["security"]["session_secret"]

    @staticmethod
    def normalize_mobile(raw: str) -> str:
        cleaned = re.sub(r"[\s\-()]+", "", str(raw or "").strip())
        if cleaned.startswith("+91") and len(cleaned) == 13:
            cleaned = cleaned[3:]
        elif cleaned.startswith("91") and len(cleaned) == 12:
            cleaned = cleaned[2:]
        elif cleaned.startswith("0") and len(cleaned) == 11:
            cleaned = cleaned[1:]
        if not re.fullmatch(r"\d{10}", cleaned):
            return ""
        return cleaned

    def has_accounts(self) -> bool:
        return len(self.config.get("users") or []) > 0

    def find_user(self, mobile: str) -> Optional[Dict[str, Any]]:
        norm = self.normalize_mobile(mobile)
        if not norm:
            return None
        for u in self.config.get("users", []):
            if u.get("mobile") == norm:
                return u
        return None

    def register_user(self, mobile: str, name: str = "") -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        norm = self.normalize_mobile(mobile)
        if not norm:
            return False, "Please enter a valid 10-digit mobile number.", None
        if self.find_user(norm):
            return False, "Ye mobile number pehle se registered hai. Ab Login karein!", None
        user = {
            "mobile": norm,
            "name": (name or "").strip() or "Owner",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.config.setdefault("users", []).append(user)
        self._save_config()
        return True, "Account ban gaya! Ab apne mobile number se Login karein.", user

    def authenticate_mobile(self, mobile: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        norm = self.normalize_mobile(mobile)
        if not norm:
            return False, "Please enter a valid 10-digit mobile number.", None
        user = self.find_user(norm)
        if not user:
            return False, "Is mobile number ka account nahi mila. Pehle Create Account karein!", None
        return True, "Login successful!", user

    @staticmethod
    def _load_json(path: str, default: Dict[str, Any]) -> Dict[str, Any]:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                return _deep_merge(default, loaded)
            except Exception:
                pass
        return json.loads(json.dumps(default))

    def _save_config(self) -> None:
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=2, ensure_ascii=False)

    def _save_state(self) -> None:
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2, ensure_ascii=False)

    def get_public_config(self) -> Dict[str, Any]:
        cfg = json.loads(json.dumps(self.config))
        at = cfg.get("atomberg", {})
        key = at.get("api_key", "")
        tok = at.get("refresh_token", "")
        at["has_credentials"] = bool(key and tok)
        at["api_key_masked"] = (key[:6] + "..." + key[-4:]) if len(key) > 10 else ("***" if key else "")
        at["refresh_token_masked"] = (tok[:8] + "..." + tok[-4:]) if len(tok) > 12 else ("***" if tok else "")
        at.pop("api_key", None)
        at.pop("refresh_token", None)

        br = cfg.get("bridges", {})
        hat = br.get("ha_token", "")
        br["has_ha_token"] = bool(hat)
        br.pop("ha_token", None)

        cfg.pop("security", None)
        ai_cfg = cfg.get("ai", {})
        ai_key = ai_cfg.get("api_key", "")
        ai_cfg["has_api_key"] = bool(ai_key)
        ai_cfg["api_key_masked"] = (ai_key[:6] + "..." + ai_key[-4:]) if len(ai_key) > 10 else ("***" if ai_key else "")
        ai_cfg.pop("api_key", None)
        cfg["has_accounts"] = self.has_accounts()
        cfg["ir_learned_slots"] = self.ir_client.list_learned_keys()
        return cfg

    def _ensure_rooms_sync(self) -> None:
        rooms = self.state.setdefault("rooms", {})
        for r_key, r_title in (("bedroom", "Bedroom"), ("hall", "Hall"), ("kitchen", "Kitchen")):
            if r_key not in rooms or not isinstance(rooms[r_key], dict):
                rooms[r_key] = _default_room_devices(r_title)
            else:
                defaults = _default_room_devices(r_title)
                for dk, dv in defaults.items():
                    if dk not in rooms[r_key]:
                        rooms[r_key][dk] = dv
        active = self.state.get("active_room", "bedroom")
        if active not in rooms:
            active = "bedroom"
            self.state["active_room"] = active
        for dev_key in ("fan", "ac", "tv", "light", "plug"):
            top_d = self.state.get(dev_key)
            room_d = rooms[active][dev_key]
            if isinstance(top_d, dict) and top_d.get("power") and not room_d.get("power"):
                room_d.update(top_d)
            self.state[dev_key] = room_d
        self._sync_all_room_modes()

    def _sync_all_room_modes(self) -> None:
        """Keep active driver mode badges consistent across all rooms."""
        f_drv = self._get_active_fan_driver()
        f_mode = "atomberg_live" if f_drv == "atomberg" else f_drv
        l_mode = self._get_active_light_driver()
        p_mode = self._get_active_plug_driver()

        tv_cfg = self.config.get("android_tv", {})
        bl_cfg = self.config.get("broadlink", {})
        br = self.config.get("bridges", {})
        tv_ir_slots = [k for k in (self.ir_client.codes or {}) if k.startswith("tv_")]
        if tv_cfg.get("enabled") and self.android_tv.is_configured():
            tv_mode = "android_tv_adb"
        elif br.get("ha_url") and br.get("ha_token") and br.get("ha_tv_entity"):
            tv_mode = "home_assistant"
        elif bl_cfg.get("enabled") and tv_ir_slots:
            tv_mode = "broadlink_ir"
        elif br.get("tv_webhook_url"):
            tv_mode = "webhook"
        else:
            tv_mode = "simulator"

        if bl_cfg.get("enabled"):
            ac_mode = "broadlink_ir"
        elif br.get("ha_url") and br.get("ha_token") and br.get("ha_ac_entity"):
            ac_mode = "home_assistant"
        elif br.get("ac_webhook_url"):
            ac_mode = "webhook"
        else:
            ac_mode = "simulator"

        for r_dict in self.state.get("rooms", {}).values():
            if isinstance(r_dict, dict):
                r_dict.setdefault("fan", {})["mode"] = f_mode
                r_dict.setdefault("light", {})["mode"] = l_mode
                r_dict.setdefault("plug", {})["mode"] = p_mode
                r_dict.setdefault("tv", {})["mode_source"] = tv_mode
                r_dict.setdefault("ac", {})["mode_source"] = ac_mode

    def set_active_room(self, room: str) -> str:
        r = str(room or "").strip().lower()
        rooms = self.state.setdefault("rooms", {})
        if r not in rooms:
            r = "bedroom"
        self.state["active_room"] = r
        self._sync_room_to_top(r)
        self._save_state()
        return r

    def _sync_room_to_top(self, room: str) -> None:
        rooms = self.state.setdefault("rooms", {})
        target = rooms.get(room) or rooms.setdefault("bedroom", _default_room_devices("Bedroom"))
        for dev_key in ("fan", "ac", "tv", "light", "plug"):
            self.state[dev_key] = target.setdefault(dev_key, _default_room_devices(room.title())[dev_key])

    def start_scheduler(self) -> None:
        self.scheduler.start()

    def stop_scheduler(self) -> None:
        self.scheduler.stop()

    def _run_scheduled_action(self, intent: Dict[str, Any]) -> Dict[str, Any]:
        clean_intent = {
            "device": intent.get("device", "fan"),
            "action": intent.get("action", "off"),
            "params": intent.get("params") or {},
            "room": intent.get("room") or "",
        }
        res = self.execute_intent(clean_intent)
        if str(intent.get("raw_text") or "").startswith("[Schedule"):
            self._save_config()
        self.append_history(
            str(intent.get("raw_text") or f"[Auto] {clean_intent['device']} {clean_intent['action']}"),
            f"Executed {clean_intent['device']} {clean_intent['action']}",
            clean_intent,
        )
        return res

    def schedule_delayed_action(self, seconds: int, device: str, action: str, params: Optional[Dict[str, Any]] = None, room: str = "", label: str = "") -> Dict[str, Any]:
        return self.scheduler.add_delayed_task(seconds=seconds, device=device, action=action, params=params, room=room, label=label)

    def add_schedule(self, time_hhmm: str, device: str, action: str, params: Optional[Dict[str, Any]] = None, room: str = "bedroom", label: str = "") -> Tuple[bool, Any]:
        t_clean = str(time_hhmm or "").strip()
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t_clean):
            return False, "Invalid time format (use HH:MM, e.g. 07:30 or 22:15)."
        sched = {
            "id": secrets.token_hex(4),
            "time": t_clean,
            "device": str(device or "fan"),
            "action": str(action or "on"),
            "params": params or {},
            "room": str(room or "bedroom"),
            "label": (label or "").strip() or f"{device} {action} @ {t_clean}",
            "enabled": True,
            "last_run_date": "",
        }
        self.config.setdefault("schedules", []).append(sched)
        self._save_config()
        return True, sched

    def delete_schedule(self, sched_id: str) -> bool:
        scheds = self.config.get("schedules", [])
        new_list = [s for s in scheds if s.get("id") != sched_id]
        if len(new_list) == len(scheds):
            return False
        self.config["schedules"] = new_list
        self._save_config()
        return True

    def save_custom_scene(self, name: str, steps: List[Dict[str, Any]], scene_id: str = "") -> Tuple[bool, Any]:
        nm = str(name or "").strip()
        if not nm:
            return False, "Scene name required hai."
        if not isinstance(steps, list) or not steps:
            return False, "Kam se kam 1 device action add karein."
        clean_steps: List[Dict[str, Any]] = []
        for st in steps:
            if not isinstance(st, dict) or not st.get("device") or not st.get("action"):
                return False, "Har scene step me valid device aur action hona chahiye."
            if str(st.get("device")).strip().lower() == "scene":
                return False, "Scene ke andar nested scene allow nahi hai."
            clean_steps.append(st)
        sid = scene_id.strip() or re.sub(r"[^a-z0-9]+", "_", nm.lower()).strip("_") or secrets.token_hex(3)
        scene = {"id": sid, "name": nm, "steps": clean_steps}
        scenes = self.config.setdefault("custom_scenes", [])
        scenes = [s for s in scenes if s.get("id") != sid]
        scenes.append(scene)
        self.config["custom_scenes"] = scenes
        self._save_config()
        return True, scene

    def delete_custom_scene(self, scene_id: str) -> bool:
        scenes = self.config.get("custom_scenes", [])
        new_list = [s for s in scenes if s.get("id") != scene_id]
        if len(new_list) == len(scenes):
            return False
        self.config["custom_scenes"] = new_list
        self._save_config()
        return True

    def find_custom_scene_in_text(self, text: str) -> Optional[Dict[str, Any]]:
        low = (text or "").lower()
        for sc in self.config.get("custom_scenes", []):
            name_low = (sc.get("name") or "").lower().strip()
            if name_low and name_low in low:
                return sc
        return None

    def configure_ai(self, data: Dict[str, Any]) -> Dict[str, Any]:
        ai = self.config.setdefault("ai", {})
        if "provider" in data and str(data["provider"]).strip():
            ai["provider"] = str(data["provider"]).strip().lower()
        if "city" in data and str(data["city"]).strip():
            ai["city"] = str(data["city"]).strip()
        if data.get("clear_key"):
            ai["api_key"] = ""
        elif str(data.get("api_key", "")).strip():
            ai["api_key"] = str(data["api_key"]).strip()
        self._save_config()
        return {"provider": ai.get("provider", "gemini"), "city": ai.get("city", "Patna"), "has_api_key": bool(ai.get("api_key"))}

    def save_tv_channel(self, name: str, channel_num: int) -> Tuple[bool, Any]:
        nm = str(name or "").strip()
        if not nm:
            return False, "Channel name required hai."
        if isinstance(channel_num, bool):
            return False, "Valid positive channel number dein."
        try:
            num = int(channel_num)
            if num < 1:
                raise ValueError
        except (TypeError, ValueError):
            return False, "Valid positive channel number dein."
        ch_map = self.config.setdefault("tv_channels", {})
        ch_map[nm] = num
        self._save_config()
        return True, ch_map

    def delete_tv_channel(self, name: str) -> bool:
        ch_map = self.config.get("tv_channels", {})
        if name in ch_map:
            ch_map.pop(name, None)
            self._save_config()
            return True
        return False

    def configure_atomberg(self, api_key: str, refresh_token: str, device_id: str = "", enabled: bool = True) -> Dict[str, Any]:
        at = self.config["atomberg"]
        if api_key.strip():
            at["api_key"] = api_key.strip()
        if refresh_token.strip():
            at["refresh_token"] = refresh_token.strip()
        at["enabled"] = bool(enabled and at.get("api_key") and at.get("refresh_token"))

        self.atomberg.update_credentials(at.get("api_key", ""), at.get("refresh_token", ""))
        devices: List[Dict[str, Any]] = []
        if at["enabled"]:
            devices = self.atomberg.get_list_of_devices()
            at["devices"] = devices
            if device_id.strip():
                at["device_id"] = device_id.strip()
            elif not at.get("device_id") and devices:
                at["device_id"] = devices[0].get("device_id", "")
            matched = next((d for d in devices if d.get("device_id") == at.get("device_id")), None)
            if matched:
                at["device_name"] = matched.get("name") or matched.get("model") or "Atomberg Smart Fan"
                self.state["fan"]["name"] = at["device_name"]
                self.state["fan"]["mode"] = "atomberg_live"
            self.config.setdefault("fan_driver", {})["driver"] = "atomberg"
            self.sync_atomberg_state()
        else:
            if self.config.get("fan_driver", {}).get("driver") == "atomberg":
                self.config["fan_driver"]["driver"] = "simulator"

        self._sync_all_room_modes()
        self._save_config()
        self._save_state()
        return {"devices": devices, "selected_device_id": at.get("device_id", ""), "enabled": at["enabled"]}

    def _get_active_fan_driver(self) -> str:
        fd = self.config.get("fan_driver", {})
        chosen = fd.get("driver", "auto")
        if chosen and chosen != "auto":
            return chosen
        at = self.config.get("atomberg", {})
        if at.get("enabled") and self.atomberg.is_configured() and at.get("device_id"):
            return "atomberg"
        br = self.config.get("bridges", {})
        if br.get("ha_url") and br.get("ha_token") and br.get("ha_fan_entity"):
            return "home_assistant"
        if fd.get("tasmota_url"):
            return "tasmota"
        if fd.get("fan_webhook_url"):
            return "webhook"
        return "simulator"

    def configure_fan_driver(self, data: Dict[str, Any]) -> Dict[str, Any]:
        fd = self.config.setdefault("fan_driver", {})
        if "driver" in data:
            fd["driver"] = str(data["driver"] or "auto").strip()
        if "name" in data and str(data["name"]).strip():
            fd["name"] = str(data["name"]).strip()
            self.state["fan"]["name"] = fd["name"]
        if "tasmota_url" in data:
            fd["tasmota_url"] = str(data["tasmota_url"] or "").strip()
        if "fan_webhook_url" in data:
            fd["fan_webhook_url"] = str(data["fan_webhook_url"] or "").strip()
        if "ha_fan_entity" in data:
            self.config.setdefault("bridges", {})["ha_fan_entity"] = str(data["ha_fan_entity"] or "").strip()

        active = self._get_active_fan_driver()
        self.config.setdefault("atomberg", {})["enabled"] = (active == "atomberg")
        self.state["fan"]["online"] = True
        self._sync_all_room_modes()
        self._save_config()
        self._save_state()
        return {"driver": active, "fan_driver": fd}

    def configure_android_tv(self, host: str, port: int = 5555, enabled: bool = True, mac_address: str = "") -> Dict[str, Any]:
        tv_cfg = self.config["android_tv"]
        tv_cfg["host"] = (host or "").strip()
        tv_cfg["port"] = int(port or 5555)
        if mac_address.strip():
            tv_cfg["mac_address"] = mac_address.strip()
        tv_cfg["enabled"] = bool(enabled and tv_cfg["host"])
        self.android_tv.configure(tv_cfg["host"], tv_cfg["port"], mac_address=tv_cfg.get("mac_address", ""))

        info: Dict[str, Any] = {}
        if tv_cfg["enabled"]:
            info = self.android_tv.test_connection()
            if info.get("mac_address"):
                tv_cfg["mac_address"] = info["mac_address"]
            tv_cfg["model"] = f"{info.get('manufacturer', '')} {info.get('model', 'Android TV')}".strip()
            self.state["tv"]["name"] = tv_cfg["model"]
            self.state["tv"]["mode_source"] = "android_tv_adb"
            self.state["tv"]["online"] = True
        else:
            self.state["tv"]["mode_source"] = "simulator"

        self._sync_all_room_modes()
        self._save_config()
        self._save_state()
        return {"enabled": tv_cfg["enabled"], "info": info}

    def configure_broadlink(self, host: str, enabled: bool = True) -> Dict[str, Any]:
        bl_cfg = self.config["broadlink"]
        bl_cfg["host"] = (host or "").strip()
        bl_cfg["enabled"] = bool(enabled)
        self._sync_all_room_modes()
        self._save_config()
        self._save_state()
        return bl_cfg

    def sync_atomberg_state(self) -> Dict[str, Any]:
        at = self.config.get("atomberg", {})
        if not (at.get("enabled") and self.atomberg.is_configured() and at.get("device_id")):
            return self.state["fan"]

        states = self.atomberg.get_device_state(at["device_id"])
        if states:
            st = states[0]
            fan = self.state["fan"]
            for k in ("power", "speed", "sleep", "timer", "led", "brightness", "light_mode", "online"):
                if k in st and st[k] is not None:
                    fan[k] = st[k]
            fan["mode"] = "atomberg_live"
            self._save_state()
        return self.state["fan"]

    def update_preferences(self, data: Dict[str, Any]) -> Dict[str, Any]:
        for k in ("reply_lang", "listen_lang", "wake_mode"):
            if k in data:
                self.config[k] = data[k]
        if isinstance(data.get("bridges"), dict):
            for bk, bv in data["bridges"].items():
                if bk in self.config["bridges"]:
                    if bk == "ha_token" and not str(bv).strip():
                        continue
                    self.config["bridges"][bk] = str(bv).strip()
        self._sync_all_room_modes()
        self._save_config()
        self._save_state()
        return self.get_public_config()

    def _resolve_fan_ir_slot(self, action: str, fan_state: Dict[str, Any]) -> str:
        codes = self.ir_client.codes or {}
        if action == "off":
            return "fan_off"
        if action == "on":
            return "fan_on"
        if action == "set_speed":
            exact = f"fan_speed_{fan_state.get('speed', 3)}"
            if exact in codes:
                return exact
            return "fan_on"
        slot_map = {
            "speed_up": "fan_speed_up",
            "speed_down": "fan_speed_down",
            "sleep_on": "fan_sleep",
            "sleep_off": "fan_sleep",
            "set_timer": "fan_timer",
            "led_on": "fan_led",
            "led_off": "fan_led",
            "led_brightness": "fan_led",
            "swing_on": "fan_swing",
            "swing_off": "fan_swing",
            "reverse_on": "fan_reverse",
            "reverse_off": "fan_reverse",
        }
        return slot_map.get(action, "fan_on")

    def _dispatch_fan(self, action: str, params: Dict[str, Any], atomberg_cmd: Dict[str, Any]) -> Dict[str, Any]:
        driver = self._get_active_fan_driver()
        fan_state = self.state["fan"]

        if driver == "atomberg":
            at = self.config.get("atomberg", {})
            if not (self.atomberg.is_configured() and at.get("device_id")):
                raise AtombergError("Atomberg API Key, Refresh Token ya Device ID missing hai.")
            if not atomberg_cmd:
                return {"target": "atomberg_local_state"}
            _, resp = self.atomberg.send_command(at["device_id"], atomberg_cmd)
            fan_state["online"] = True
            return {"target": "atomberg_live", "api_response": resp}

        if driver == "broadlink_ir":
            bl_host = self.config.get("broadlink", {}).get("host", "")
            slot = self._resolve_fan_ir_slot(action, fan_state)
            if not self.ir_client.send_slot(slot, host=bl_host):
                raise BroadlinkError(
                    f"Fan IR code '{slot}' abhi learn nahi hua hai. Setup -> 1. Fan me Learn button dabakar remote save karein."
                )
            fan_state["online"] = True
            return {"target": "broadlink_ir", "slot": slot}

        if driver == "home_assistant":
            bridges = self.config.get("bridges", {})
            ha_url = bridges.get("ha_url", "")
            ha_tok = bridges.get("ha_token", "")
            entity = bridges.get("ha_fan_entity", "")
            if not (ha_url and ha_tok and entity):
                raise FanBridgeError("Home Assistant URL, Token, ya Fan Entity missing hai.")
            domain = entity.split(".")[0] if "." in entity else "fan"
            if domain == "switch":
                srv = "turn_off" if action == "off" else "turn_on"
                res = dispatch_home_assistant(ha_url, ha_tok, entity, "switch", srv)
            else:
                pct = max(16, min(100, round(int(fan_state.get("speed", 3)) * 100 / 6)))
                if action == "off":
                    res = dispatch_home_assistant(ha_url, ha_tok, entity, "fan", "turn_off")
                elif action in ("set_speed",):
                    res = dispatch_home_assistant(ha_url, ha_tok, entity, "fan", "set_percentage", {"percentage": pct})
                elif action == "speed_up":
                    res = dispatch_home_assistant(ha_url, ha_tok, entity, "fan", "increase_speed")
                elif action == "speed_down":
                    res = dispatch_home_assistant(ha_url, ha_tok, entity, "fan", "decrease_speed")
                elif action in ("swing_on", "swing_off"):
                    res = dispatch_home_assistant(ha_url, ha_tok, entity, "fan", "oscillate", {"oscillating": action == "swing_on"})
                elif action in ("reverse_on", "reverse_off"):
                    res = dispatch_home_assistant(ha_url, ha_tok, entity, "fan", "set_direction", {"direction": "reverse" if action == "reverse_on" else "forward"})
                elif action in ("sleep_on", "sleep_off"):
                    res = dispatch_home_assistant(ha_url, ha_tok, entity, "fan", "set_preset_mode", {"preset_mode": "sleep" if action == "sleep_on" else "normal"})
                else:
                    res = dispatch_home_assistant(ha_url, ha_tok, entity, "fan", "turn_on")
            fan_state["online"] = True
            return res

        if driver == "tasmota":
            base = (self.config.get("fan_driver", {}).get("tasmota_url") or "").rstrip("/")
            if not base:
                raise FanBridgeError("Tasmota / ESP Wi-Fi Fan URL missing hai.")
            if action == "off":
                cmnd = "Power Off"
            elif action in ("set_speed", "speed_up", "speed_down"):
                # Map 1..6 to Tasmota iFan 1..3 speed levels
                t_spd = max(1, min(3, (int(fan_state.get("speed", 3)) + 1) // 2))
                cmnd = f"FanSpeed {t_spd}"
            elif action == "led_on":
                cmnd = "Power2 On"
            elif action == "led_off":
                cmnd = "Power2 Off"
            else:
                cmnd = "Power On"
            r = requests.get(f"{base}/cm", params={"cmnd": cmnd}, timeout=5)
            r.raise_for_status()
            fan_state["online"] = True
            return {"target": "tasmota_http", "cmnd": cmnd}

        if driver == "webhook":
            url = (self.config.get("fan_driver", {}).get("fan_webhook_url") or "").strip()
            if not url:
                raise FanBridgeError("Custom Fan Webhook URL missing hai.")
            r = requests.post(url, json={"device": "fan", "action": action, "params": params, **fan_state}, timeout=5)
            r.raise_for_status()
            fan_state["online"] = True
            return {"target": "webhook", "status_code": r.status_code}

        return {"target": "simulator"}

    def _get_active_light_driver(self) -> str:
        ld = self.config.get("light_driver", {})
        chosen = ld.get("driver", "auto")
        if chosen and chosen != "auto":
            return chosen
        br = self.config.get("bridges", {})
        if br.get("ha_url") and br.get("ha_token") and br.get("ha_light_entity"):
            return "home_assistant"
        if ld.get("tasmota_url"):
            return "tasmota"
        if ld.get("light_webhook_url"):
            return "webhook"
        return "simulator"

    def configure_light_driver(self, data: Dict[str, Any]) -> Dict[str, Any]:
        ld = self.config.setdefault("light_driver", {})
        if "driver" in data:
            ld["driver"] = str(data["driver"] or "auto").strip()
        if "name" in data and str(data["name"]).strip():
            ld["name"] = str(data["name"]).strip()
            self.state.setdefault("light", {})["name"] = ld["name"]
        if "tasmota_url" in data:
            ld["tasmota_url"] = str(data["tasmota_url"] or "").strip()
        if "light_webhook_url" in data:
            ld["light_webhook_url"] = str(data["light_webhook_url"] or "").strip()
        if "ha_light_entity" in data:
            self.config.setdefault("bridges", {})["ha_light_entity"] = str(data["ha_light_entity"] or "").strip()

        active = self._get_active_light_driver()
        self.state.setdefault("light", {})["online"] = True
        self._sync_all_room_modes()
        self._save_config()
        self._save_state()
        return {"driver": active, "light_driver": ld}

    def _dispatch_light(self, action: str, params: Dict[str, Any]) -> Dict[str, Any]:
        driver = self._get_active_light_driver()
        l_state = self.state.setdefault("light", {})
        rgb_map = {
            "red": [255, 40, 40], "blue": [40, 120, 255], "green": [40, 220, 90],
            "yellow": [255, 220, 50], "purple": [170, 60, 255], "pink": [255, 80, 180],
            "orange": [255, 130, 30], "white": [255, 255, 255], "daylight": [245, 250, 255],
            "cool": [220, 240, 255], "warm": [255, 210, 145],
        }
        hex_map = {
            "red": "FF2828", "blue": "2878FF", "green": "28DC5A", "yellow": "FFDC32",
            "purple": "AA3CFF", "pink": "FF50B4", "orange": "FF821E",
            "white": "FFFFFF", "daylight": "F5FAFF", "cool": "DCF0FF", "warm": "FFD291",
        }

        if driver == "broadlink_ir":
            bl_host = self.config.get("broadlink", {}).get("host", "")
            slot_map = {
                "off": "light_off",
                "on": "light_on",
                "brightness_up": "light_bright",
                "brightness_down": "light_dim",
                "set_brightness": "light_bright" if l_state.get("brightness", 80) >= 50 else "light_dim",
            }
            if action == "set_color":
                slot = f"light_{l_state.get('color', 'warm')}"
                if slot not in (self.ir_client.codes or {}):
                    slot = "light_on"
            else:
                slot = slot_map.get(action, "light_on")
            if not self.ir_client.send_slot(slot, host=bl_host):
                raise BroadlinkError(f"Light IR code '{slot}' abhi learn nahi hua hai. Setup -> Room Light me Learn karein.")
            l_state["online"] = True
            return {"target": "broadlink_ir", "slot": slot}

        if driver == "home_assistant":
            br = self.config.get("bridges", {})
            ha_url, ha_tok, entity = br.get("ha_url", ""), br.get("ha_token", ""), br.get("ha_light_entity", "")
            if not (ha_url and ha_tok and entity):
                raise LightBridgeError("Home Assistant URL, Token, ya Light Entity missing hai.")
            domain = entity.split(".")[0] if "." in entity else "light"
            if domain == "switch" or action == "off":
                srv = "turn_off" if action == "off" else "turn_on"
                res = dispatch_home_assistant(ha_url, ha_tok, entity, domain, srv)
            else:
                payload: Dict[str, Any] = {"brightness_pct": int(l_state.get("brightness", 80))}
                if action == "set_color":
                    col = l_state.get("color", "warm")
                    if col in rgb_map:
                        payload["rgb_color"] = rgb_map[col]
                res = dispatch_home_assistant(ha_url, ha_tok, entity, "light", "turn_on", payload)
            l_state["online"] = True
            return res

        if driver == "tasmota":
            base = (self.config.get("light_driver", {}).get("tasmota_url") or "").rstrip("/")
            if not base:
                raise LightBridgeError("Tasmota / Smart Bulb Wi-Fi URL missing hai.")
            if action == "off":
                cmnd = "Power Off"
            elif action in ("set_brightness", "brightness_up", "brightness_down"):
                cmnd = f"Dimmer {int(l_state.get('brightness', 80))}"
            elif action == "set_color":
                col = l_state.get("color", "warm")
                cmnd = f"Color #{hex_map.get(col, 'FFD291')}"
            else:
                cmnd = "Power On"
            r = requests.get(f"{base}/cm", params={"cmnd": cmnd}, timeout=5)
            r.raise_for_status()
            l_state["online"] = True
            return {"target": "tasmota_http", "cmnd": cmnd}

        if driver == "webhook":
            url = (self.config.get("light_driver", {}).get("light_webhook_url") or "").strip()
            if not url:
                raise LightBridgeError("Room Light Webhook URL missing hai.")
            r = requests.post(url, json={"device": "light", "action": action, "params": params, **l_state}, timeout=5)
            r.raise_for_status()
            l_state["online"] = True
            return {"target": "webhook", "status_code": r.status_code}

        return {"target": "simulator"}

    def _get_active_plug_driver(self) -> str:
        pd = self.config.get("plug_driver", {})
        chosen = pd.get("driver", "auto")
        if chosen and chosen != "auto":
            return chosen
        br = self.config.get("bridges", {})
        if br.get("ha_url") and br.get("ha_token") and br.get("ha_plug_entity"):
            return "home_assistant"
        if pd.get("tasmota_url"):
            return "tasmota"
        if pd.get("plug_webhook_url"):
            return "webhook"
        return "simulator"

    def configure_plug_driver(self, data: Dict[str, Any]) -> Dict[str, Any]:
        pd = self.config.setdefault("plug_driver", {})
        if "driver" in data:
            pd["driver"] = str(data["driver"] or "auto").strip()
        if "name" in data and str(data["name"]).strip():
            pd["name"] = str(data["name"]).strip()
            self.state.setdefault("plug", {})["name"] = pd["name"]
        if "tasmota_url" in data:
            pd["tasmota_url"] = str(data["tasmota_url"] or "").strip()
        if "plug_webhook_url" in data:
            pd["plug_webhook_url"] = str(data["plug_webhook_url"] or "").strip()
        if "ha_plug_entity" in data:
            self.config.setdefault("bridges", {})["ha_plug_entity"] = str(data["ha_plug_entity"] or "").strip()

        active = self._get_active_plug_driver()
        self.state.setdefault("plug", {})["online"] = True
        self._sync_all_room_modes()
        self._save_config()
        self._save_state()
        return {"driver": active, "plug_driver": pd}

    def _dispatch_plug(self, action: str, params: Dict[str, Any]) -> Dict[str, Any]:
        driver = self._get_active_plug_driver()
        p_state = self.state.setdefault("plug", {})
        if driver == "home_assistant":
            br = self.config.get("bridges", {})
            ha_url, ha_tok, entity = br.get("ha_url", ""), br.get("ha_token", ""), br.get("ha_plug_entity", "")
            if not (ha_url and ha_tok and entity):
                raise PlugBridgeError("Home Assistant URL, Token, ya Smart Plug Entity missing hai.")
            domain = entity.split(".")[0] if "." in entity else "switch"
            srv = "turn_off" if action == "off" else "turn_on"
            res = dispatch_home_assistant(ha_url, ha_tok, entity, domain, srv)
            p_state["online"] = True
            return res
        if driver == "tasmota":
            base = (self.config.get("plug_driver", {}).get("tasmota_url") or "").rstrip("/")
            if not base:
                raise PlugBridgeError("Tasmota Smart Plug Wi-Fi URL missing hai.")
            cmnd = "Power Off" if action == "off" else "Power On"
            r = requests.get(f"{base}/cm", params={"cmnd": cmnd}, timeout=5)
            r.raise_for_status()
            p_state["online"] = True
            return {"target": "tasmota_http", "cmnd": cmnd}
        if driver == "webhook":
            url = (self.config.get("plug_driver", {}).get("plug_webhook_url") or "").strip()
            if not url:
                raise PlugBridgeError("Smart Plug Webhook URL missing hai.")
            r = requests.post(url, json={"device": "plug", "action": action, "params": params, **p_state}, timeout=5)
            r.raise_for_status()
            p_state["online"] = True
            return {"target": "webhook", "status_code": r.status_code}
        return {"target": "simulator"}

    def _dispatch_tv(self, action: str, params: Dict[str, Any]) -> Dict[str, Any]:
        tv_cfg = self.config.get("android_tv", {})
        if tv_cfg.get("enabled") and self.android_tv.is_configured():
            res = self.android_tv.execute(action, params)
            self.state["tv"]["online"] = True
            return res

        bridges = self.config.get("bridges", {})
        if bridges.get("ha_url") and bridges.get("ha_token") and bridges.get("ha_tv_entity"):
            ha_map = {
                "on": ("turn_on", {}),
                "off": ("turn_off", {}),
                "mute": ("volume_mute", {"is_volume_muted": True}),
                "unmute": ("volume_mute", {"is_volume_muted": False}),
                "volume_up": ("volume_up", {}),
                "volume_down": ("volume_down", {}),
                "play_pause": ("media_play_pause", {}),
            }
            if action in ha_map:
                srv, extra = ha_map[action]
                res = dispatch_home_assistant(
                    bridges["ha_url"], bridges["ha_token"], bridges["ha_tv_entity"], "media_player", srv, extra
                )
                self.state["tv"]["online"] = True
                return res

        bl_cfg = self.config.get("broadlink", {})
        tv_ir_slots = [k for k in (self.ir_client.codes or {}) if k.startswith("tv_")]
        if bl_cfg.get("enabled") and tv_ir_slots:
            if action == "set_channel":
                digits = str(params.get("channel", self.state["tv"].get("channel", 1)))
                codes = self.ir_client.codes or {}
                if digits and all(f"tv_{d}" in codes for d in digits):
                    for d in digits:
                        self.ir_client.send_slot(f"tv_{d}", host=bl_cfg.get("host", ""))
                    if "tv_enter" in codes:
                        self.ir_client.send_slot("tv_enter", host=bl_cfg.get("host", ""))
                    self.state["tv"]["online"] = True
                    return {"target": "broadlink_ir", "channel": digits}
            tv_slot_map = {
                "on": "tv_on",
                "off": "tv_off",
                "volume_up": "tv_vol_up",
                "volume_down": "tv_vol_down",
                "mute": "tv_mute",
                "unmute": "tv_mute",
                "channel_up": "tv_ch_up",
                "channel_down": "tv_ch_down",
            }
            slot = tv_slot_map.get(action, "")
            if slot and self.ir_client.send_slot(slot, host=bl_cfg.get("host", "")):
                self.state["tv"]["online"] = True
                return {"target": "broadlink_ir", "slot": slot}

        webhook_url = (bridges.get("tv_webhook_url") or "").strip()
        if webhook_url:
            r = requests.post(webhook_url, json={"device": "tv", "action": action, **self.state["tv"]}, timeout=5)
            r.raise_for_status()
            self.state["tv"]["online"] = True
            return {"target": "webhook", "status_code": r.status_code}
        return {"target": "simulator"}

    def _resolve_ac_ir_slot(self, action: str, temp: int) -> str:
        codes = self.ir_client.codes or {}
        if action == "off":
            return "ac_off"
        if action in ("swing_on", "swing_off"):
            return "ac_swing" if "ac_swing" in codes else "ac_on"
        if action == "set_timer":
            return "ac_timer" if "ac_timer" in codes else "ac_on"
        exact = f"ac_{temp}"
        if exact in codes:
            return exact
        # Nearest learned temperature slot (e.g. ac_24 for 23°C) before falling back to ac_on
        temp_slots = []
        for k in codes:
            if k.startswith("ac_") and k[3:].isdigit():
                temp_slots.append((abs(int(k[3:]) - temp), k))
        if temp_slots and action in ("set_temp", "temp_up", "temp_down"):
            temp_slots.sort()
            return temp_slots[0][1]
        if "ac_on" in codes:
            return "ac_on"
        return exact if action in ("set_temp", "temp_up", "temp_down") else "ac_on"

    def _dispatch_ac(self, action: str, ac_state: Dict[str, Any]) -> Dict[str, Any]:
        bl_cfg = self.config.get("broadlink", {})
        if bl_cfg.get("enabled"):
            temp = int(ac_state.get("temperature", 24))
            slot = self._resolve_ac_ir_slot(action, temp)
            if not self.ir_client.send_slot(slot, host=bl_cfg.get("host", "")):
                raise BroadlinkError(
                    f"IR code '{slot}' abhi learn nahi hua hai. Setup -> 3. AC/Bridges me jaakar remote button learn karein."
                )
            self.state["ac"]["online"] = True
            return {"target": "broadlink_ir", "slot": slot}

        bridges = self.config.get("bridges", {})
        if bridges.get("ha_url") and bridges.get("ha_token") and bridges.get("ha_ac_entity"):
            if action == "off":
                res = dispatch_home_assistant(bridges["ha_url"], bridges["ha_token"], bridges["ha_ac_entity"], "climate", "turn_off")
            elif action == "on":
                res = dispatch_home_assistant(bridges["ha_url"], bridges["ha_token"], bridges["ha_ac_entity"], "climate", "turn_on")
            elif action in ("set_temp", "temp_up", "temp_down"):
                res = dispatch_home_assistant(
                    bridges["ha_url"], bridges["ha_token"], bridges["ha_ac_entity"],
                    "climate", "set_temperature", {"temperature": ac_state.get("temperature", 24)}
                )
            elif action == "set_mode":
                res = dispatch_home_assistant(
                    bridges["ha_url"], bridges["ha_token"], bridges["ha_ac_entity"],
                    "climate", "set_hvac_mode", {"hvac_mode": ac_state.get("mode", "cool")}
                )
            elif action in ("swing_on", "swing_off"):
                res = dispatch_home_assistant(
                    bridges["ha_url"], bridges["ha_token"], bridges["ha_ac_entity"],
                    "climate", "set_swing_mode", {"swing_mode": "on" if action == "swing_on" else "off"}
                )
            else:
                res = {"target": "home_assistant"}
            self.state["ac"]["online"] = True
            return res

        webhook_url = (bridges.get("ac_webhook_url") or "").strip()
        if webhook_url:
            r = requests.post(webhook_url, json={"device": "ac", "action": action, **ac_state}, timeout=5)
            r.raise_for_status()
            self.state["ac"]["online"] = True
            return {"target": "webhook", "status_code": r.status_code}
        return {"target": "simulator"}

    def test_device(self, device: str) -> Dict[str, Any]:
        """Run live hardware connectivity check for Fan, TV, or AC."""
        if device == "fan":
            driver = self._get_active_fan_driver()
            if driver == "simulator":
                return {"ok": True, "mode": "simulator", "message": "Fan Simulator ready (configure Atomberg, IR, Home Assistant, Tasmota, or Webhook)."}
            if driver == "atomberg":
                at = self.config.get("atomberg", {})
                info = self.atomberg.test_connection(at.get("device_id", ""))
                self.state["fan"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "atomberg_live", "message": f"Atomberg Fan ONLINE ({info.get('selected_device_id')})!", "info": info}
            if driver == "broadlink_ir":
                bl_host = self.config.get("broadlink", {}).get("host", "")
                devs = self.ir_client.discover_devices(timeout=3)
                if not devs and not bl_host:
                    raise BroadlinkError("Broadlink IR blaster Wi-Fi par nahi mila.")
                fan_slots = [k for k in self.ir_client.list_learned_keys() if k.startswith("fan_")]
                if not fan_slots:
                    raise BroadlinkError("Broadlink mila par koi Fan IR slot learn nahi hua (Learn Fan ON/OFF dabao).")
                self.state["fan"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "broadlink_ir", "message": f"IR Fan ready! Learned: {', '.join(fan_slots)}"}
            if driver == "home_assistant":
                br = self.config.get("bridges", {})
                r = requests.get(
                    f"{br.get('ha_url', '').rstrip('/')}/api/states/{br.get('ha_fan_entity', '')}",
                    headers={"Authorization": f"Bearer {br.get('ha_token', '')}"},
                    timeout=5,
                )
                r.raise_for_status()
                self.state["fan"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "home_assistant", "message": f"Home Assistant Fan ONLINE ({br.get('ha_fan_entity')})!"}
            if driver == "tasmota":
                base = (self.config.get("fan_driver", {}).get("tasmota_url") or "").rstrip("/")
                r = requests.get(f"{base}/cm", params={"cmnd": "Status 0"}, timeout=5)
                r.raise_for_status()
                self.state["fan"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "tasmota", "message": f"Tasmota/ESP Fan ONLINE ({base})!"}
            if driver == "webhook":
                url = (self.config.get("fan_driver", {}).get("fan_webhook_url") or "").strip()
                if not url:
                    raise FanBridgeError("Fan Webhook URL blank hai.")
                return {"ok": True, "mode": "webhook", "message": f"Fan Webhook configured ({url})."}

        if device == "tv":
            tv_cfg = self.config.get("android_tv", {})
            if tv_cfg.get("enabled") and self.android_tv.is_configured():
                info = self.android_tv.test_connection()
                if info.get("mac_address"):
                    tv_cfg["mac_address"] = info["mac_address"]
                    self._save_config()
                self.state["tv"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "android_tv_adb", "message": f"Android TV ONLINE ({info.get('model')}, MAC: {info.get('mac_address') or 'N/A'})!", "info": info}
            bridges = self.config.get("bridges", {})
            if bridges.get("ha_url") and bridges.get("ha_token") and bridges.get("ha_tv_entity"):
                return {"ok": True, "mode": "home_assistant", "message": "Home Assistant TV entity configured."}
            return {"ok": True, "mode": "simulator", "message": "TV Simulator ready (Android TV IP not enabled yet)."}

        if device == "ac":
            bl_cfg = self.config.get("broadlink", {})
            if bl_cfg.get("enabled"):
                devs = self.ir_client.discover_devices(timeout=3)
                if not devs and not bl_cfg.get("host"):
                    raise BroadlinkError("Broadlink IR blaster Wi-Fi par nahi mila.")
                slots = self.ir_client.list_learned_keys()
                if not slots:
                    raise BroadlinkError("Broadlink mila par koi AC IR slot learn nahi hua hai (Learn AC ON/OFF dabao).")
                self.state["ac"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "broadlink_ir", "message": f"Broadlink IR ready! Learned slots: {', '.join(slots)}"}
            bridges = self.config.get("bridges", {})
            if bridges.get("ha_url") and bridges.get("ha_token") and bridges.get("ha_ac_entity"):
                r = requests.get(
                    f"{bridges['ha_url'].rstrip('/')}/api/states/{bridges['ha_ac_entity']}",
                    headers={"Authorization": f"Bearer {bridges['ha_token']}"},
                    timeout=5,
                )
                r.raise_for_status()
                return {"ok": True, "mode": "home_assistant", "message": f"Home Assistant AC ONLINE ({bridges['ha_ac_entity']})!"}
            return {"ok": True, "mode": "simulator", "message": "AC Simulator ready (Broadlink IR / Home Assistant not enabled yet)."}

        if device == "light":
            driver = self._get_active_light_driver()
            if driver == "simulator":
                return {"ok": True, "mode": "simulator", "message": "Room Light Simulator ready (Home Assistant, Tasmota, Broadlink IR, or Webhook supported)."}
            if driver == "broadlink_ir":
                bl_host = self.config.get("broadlink", {}).get("host", "")
                devs = self.ir_client.discover_devices(timeout=3)
                if not devs and not bl_host:
                    raise BroadlinkError("Broadlink IR blaster Wi-Fi par nahi mila.")
                slots = [k for k in self.ir_client.list_learned_keys() if k.startswith("light_")]
                if not slots:
                    raise BroadlinkError("Broadlink mila par koi Light IR slot learn nahi hua (Learn Light ON/OFF dabao).")
                self.state["light"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "broadlink_ir", "message": f"IR Light ready! Learned: {', '.join(slots)}"}
            if driver == "home_assistant":
                br = self.config.get("bridges", {})
                r = requests.get(
                    f"{br.get('ha_url', '').rstrip('/')}/api/states/{br.get('ha_light_entity', '')}",
                    headers={"Authorization": f"Bearer {br.get('ha_token', '')}"},
                    timeout=5,
                )
                r.raise_for_status()
                self.state["light"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "home_assistant", "message": f"Home Assistant Light ONLINE ({br.get('ha_light_entity')})!"}
            if driver == "tasmota":
                base = (self.config.get("light_driver", {}).get("tasmota_url") or "").rstrip("/")
                r = requests.get(f"{base}/cm", params={"cmnd": "Status 0"}, timeout=5)
                r.raise_for_status()
                self.state["light"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "tasmota", "message": f"Tasmota/ESP Light ONLINE ({base})!"}
            if driver == "webhook":
                url = (self.config.get("light_driver", {}).get("light_webhook_url") or "").strip()
                if not url:
                    raise LightBridgeError("Light Webhook URL blank hai.")
                return {"ok": True, "mode": "webhook", "message": f"Light Webhook configured ({url})."}

        if device == "plug":
            driver = self._get_active_plug_driver()
            if driver == "simulator":
                return {"ok": True, "mode": "simulator", "message": "Smart Plug / Geyser Simulator ready (Home Assistant, Tasmota, or Webhook supported)."}
            if driver == "home_assistant":
                br = self.config.get("bridges", {})
                r = requests.get(
                    f"{br.get('ha_url', '').rstrip('/')}/api/states/{br.get('ha_plug_entity', '')}",
                    headers={"Authorization": f"Bearer {br.get('ha_token', '')}"},
                    timeout=5,
                )
                r.raise_for_status()
                self.state["plug"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "home_assistant", "message": f"Home Assistant Plug ONLINE ({br.get('ha_plug_entity')})!"}
            if driver == "tasmota":
                base = (self.config.get("plug_driver", {}).get("tasmota_url") or "").rstrip("/")
                r = requests.get(f"{base}/cm", params={"cmnd": "Status 0"}, timeout=5)
                r.raise_for_status()
                self.state["plug"]["online"] = True
                self._save_state()
                return {"ok": True, "mode": "tasmota", "message": f"Tasmota Smart Plug ONLINE ({base})!"}
            if driver == "webhook":
                url = (self.config.get("plug_driver", {}).get("plug_webhook_url") or "").strip()
                if not url:
                    raise PlugBridgeError("Smart Plug Webhook URL blank hai.")
                return {"ok": True, "mode": "webhook", "message": f"Smart Plug Webhook configured ({url})."}

        return {"ok": False, "message": f"Unknown device: {device}"}

    def execute_intent(self, intent: Dict[str, Any], _depth: int = 0) -> Dict[str, Any]:
        dev = intent.get("device")
        act = intent.get("action")
        raw_params = intent.get("params", {})
        params: Dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
        execution: Dict[str, Any] = {"ok": True, "offline_error": False}
        if _depth > 2:
            execution["ok"] = False
            execution["error"] = "Scene recursion limit exceeded"
            return execution

        orig_active_room = self.state.get("active_room", "bedroom")
        req_room = str(intent.get("room") or params.get("room") or "").strip().lower()
        target_room = req_room if req_room in self.state.get("rooms", {}) else orig_active_room
        execution["room"] = target_room

        if dev == "room" and act == "select":
            chosen = self.set_active_room(req_room or orig_active_room)
            execution["room"] = chosen
            return execution

        if target_room != orig_active_room:
            self._sync_room_to_top(target_room)

        prev_fan = dict(self.state.get("fan", {}))
        prev_ac = dict(self.state.get("ac", {}))
        prev_tv = dict(self.state.get("tv", {}))
        prev_light = dict(self.state.get("light", {}))
        prev_plug = dict(self.state.get("plug", {}))

        try:
            if _depth == 0 and dev in ("fan", "light", "plug", "ac", "tv") and act in ("on", "off"):
                cur_dev = self.state.get(dev, {})
                cur_power = bool(cur_dev.get("power"))
                if act == "on" and cur_power and not (dev == "tv" and cur_dev.get("kids_lock")):
                    execution["already_on"] = True
                    execution[dev] = {"target": "already_on"}
                elif act == "off" and not cur_power:
                    execution["already_off"] = True
                    execution[dev] = {"target": "already_off"}

            if execution.get("already_on") or execution.get("already_off"):
                pass
            elif dev == "scene":
                scene_plans = {
                    "movie": [
                        {"device": "light", "action": "set_color", "params": {"color": "warm"}},
                        {"device": "light", "action": "set_brightness", "params": {"brightness": 20}},
                        {"device": "tv", "action": "on", "params": {}},
                        {"device": "ac", "action": "set_temp", "params": {"temperature": 23}},
                    ],
                    "good_night": [
                        {"device": "light", "action": "off", "params": {}},
                        {"device": "tv", "action": "off", "params": {}},
                        {"device": "fan", "action": "set_speed", "params": {"speed": 2}},
                        {"device": "fan", "action": "sleep_on", "params": {}},
                        {"device": "ac", "action": "set_temp", "params": {"temperature": 25}},
                    ],
                    "good_morning": [
                        {"device": "light", "action": "set_color", "params": {"color": "daylight"}},
                        {"device": "light", "action": "set_brightness", "params": {"brightness": 100}},
                        {"device": "fan", "action": "off", "params": {}},
                        {"device": "ac", "action": "off", "params": {}},
                        {"device": "tv", "action": "on", "params": {}},
                    ],
                    "party": [
                        {"device": "light", "action": "set_color", "params": {"color": "purple"}},
                        {"device": "light", "action": "set_brightness", "params": {"brightness": 100}},
                        {"device": "tv", "action": "set_volume", "params": {"volume": 55}},
                        {"device": "ac", "action": "set_temp", "params": {"temperature": 21}},
                    ],
                }
                steps = scene_plans.get(act)
                if steps is None:
                    custom = next((s for s in self.config.get("custom_scenes", []) if s.get("id") == act), None)
                    steps = (custom or {}).get("steps", [])
                execution["scene"] = act
                execution["steps"] = []
                for step in steps:
                    if not isinstance(step, dict) or step.get("device") == "scene":
                        continue
                    step_with_room = dict(step)
                    if not step_with_room.get("room"):
                        step_with_room["room"] = target_room
                    sub = self.execute_intent(step_with_room, _depth=_depth + 1)
                    execution["steps"].append({"step": step_with_room, "result": sub})
                    if sub.get("tv_locked"):
                        execution["tv_locked"] = True
                    if not sub.get("ok"):
                        execution["ok"] = False

            elif dev == "all" and act in ("on", "off"):
                power_val = act == "on"
                tv_locked = bool(power_val and self.state["tv"].get("kids_lock"))
                self.state["fan"]["power"] = power_val
                self.state["light"]["power"] = power_val
                self.state["ac"]["power"] = power_val
                if not tv_locked:
                    self.state["tv"]["power"] = power_val
                if act == "off":
                    self.state["plug"]["power"] = False
                try:
                    execution["fan"] = self._dispatch_fan(act, params, {"power": power_val})
                except (AtombergError, BroadlinkError, FanBridgeError, requests.RequestException) as exc:
                    self.state["fan"] = prev_fan
                    if getattr(exc, "offline", False):
                        self.state["fan"]["online"] = False
                    elif not isinstance(exc, AtombergError):
                        self.state["fan"]["online"] = False
                    execution["ok"] = False
                    execution["offline_error"] = bool(getattr(exc, "offline", False))
                    execution["fan_error"] = getattr(exc, "message", str(exc))
                try:
                    execution["light"] = self._dispatch_light(act, params)
                except (BroadlinkError, LightBridgeError, requests.RequestException) as exc:
                    self.state["light"] = prev_light
                    self.state["light"]["online"] = False
                    execution["ok"] = False
                    execution["light_error"] = getattr(exc, "message", str(exc))
                if tv_locked:
                    execution["tv_locked"] = True
                    execution["tv"] = {"skipped": "kids_lock"}
                else:
                    try:
                        execution["tv"] = self._dispatch_tv(act, {})
                    except (AndroidTVError, requests.RequestException) as exc:
                        self.state["tv"] = prev_tv
                        self.state["tv"]["online"] = False
                        execution["ok"] = False
                        execution["tv_error"] = getattr(exc, "message", str(exc))
                try:
                    execution["ac"] = self._dispatch_ac(act, self.state["ac"])
                except (BroadlinkError, requests.RequestException) as exc:
                    self.state["ac"] = prev_ac
                    self.state["ac"]["online"] = False
                    execution["ok"] = False
                    execution["ac_error"] = getattr(exc, "message", str(exc))
                if act == "off":
                    try:
                        execution["plug"] = self._dispatch_plug("off", {})
                    except (PlugBridgeError, requests.RequestException) as exc:
                        self.state["plug"] = prev_plug
                        self.state["plug"]["online"] = False
                        execution["ok"] = False
                        execution["plug_error"] = getattr(exc, "message", str(exc))

            elif dev == "plug":
                plug = self.state.setdefault("plug", {})
                if act == "on":
                    plug["power"] = True
                elif act == "off":
                    plug["power"] = False
                if act != "status":
                    execution["plug"] = self._dispatch_plug(act, params)

            elif dev == "light":
                light = self.state.setdefault("light", {})
                if act == "on":
                    light["power"] = True
                elif act == "off":
                    light["power"] = False
                elif act == "set_brightness":
                    light["power"] = True
                    light["brightness"] = max(10, min(100, int(params.get("brightness", 80))))
                elif act == "brightness_up":
                    light["power"] = True
                    light["brightness"] = min(100, int(light.get("brightness", 80)) + 20)
                elif act == "brightness_down":
                    light["power"] = True
                    light["brightness"] = max(10, int(light.get("brightness", 80)) - 20)
                elif act == "set_color":
                    light["power"] = True
                    light["color"] = str(params.get("color", "warm"))
                if act != "status":
                    execution["light"] = self._dispatch_light(act, params)

            elif dev == "fan":
                fan = self.state["fan"]
                cmd: Dict[str, Any] = {}
                if act == "on":
                    fan["power"] = True
                    cmd = {"power": True}
                elif act == "off":
                    fan["power"] = False
                    cmd = {"power": False}
                elif act == "set_speed":
                    spd = max(1, min(6, int(params.get("speed", 3))))
                    fan["power"] = True
                    fan["speed"] = spd
                    cmd = {"power": True, "speed": spd}
                elif act == "speed_up":
                    fan["power"] = True
                    fan["speed"] = min(6, int(fan.get("speed", 3)) + 1)
                    cmd = {"power": True, "speedDelta": 1}
                elif act == "speed_down":
                    fan["power"] = True
                    fan["speed"] = max(1, int(fan.get("speed", 3)) - 1)
                    cmd = {"power": True, "speedDelta": -1}
                elif act == "sleep_on":
                    fan["power"] = True
                    fan["sleep"] = True
                    cmd = {"sleep": True}
                elif act == "sleep_off":
                    fan["sleep"] = False
                    cmd = {"sleep": False}
                elif act == "set_timer":
                    tcode = int(params.get("timer", 0))
                    fan["timer"] = tcode
                    cmd = {"timer": tcode}
                elif act == "led_on":
                    fan["led"] = True
                    cmd = {"led": True}
                elif act == "led_off":
                    fan["led"] = False
                    cmd = {"led": False}
                elif act == "led_brightness":
                    br = max(10, min(100, int(params.get("brightness", 80))))
                    fan["led"] = True
                    fan["brightness"] = br
                    cmd = {"led": True, "brightness": br}
                elif act in ("swing_on", "swing_off"):
                    fan["power"] = True
                    fan["swing"] = (act == "swing_on")
                elif act in ("reverse_on", "reverse_off"):
                    fan["power"] = True
                    fan["reverse"] = (act == "reverse_on")
                    cmd = {"rev_mode": (act == "reverse_on")}
                elif act == "status":
                    self.sync_atomberg_state()

                if act != "status":
                    execution["fan"] = self._dispatch_fan(act, params, cmd)

            elif dev == "ac":
                ac = self.state["ac"]
                if act == "on":
                    ac["power"] = True
                elif act == "off":
                    ac["power"] = False
                elif act == "set_temp":
                    ac["power"] = True
                    ac["temperature"] = max(16, min(30, int(params.get("temperature", 24))))
                elif act == "temp_up":
                    ac["power"] = True
                    ac["temperature"] = min(30, int(ac.get("temperature", 24)) + 1)
                elif act == "temp_down":
                    ac["power"] = True
                    ac["temperature"] = max(16, int(ac.get("temperature", 24)) - 1)
                elif act == "set_mode":
                    ac["power"] = True
                    ac["mode"] = params.get("mode", "cool")
                elif act in ("swing_on", "swing_off"):
                    ac["power"] = True
                    ac["swing"] = (act == "swing_on")
                elif act == "set_timer":
                    ac["timer"] = int(params.get("hours", 0))
                if act != "status":
                    execution["ac"] = self._dispatch_ac(act, ac)

            elif dev == "tv":
                tv = self.state["tv"]
                if tv.get("kids_lock") and act not in ("unlock", "lock", "off", "status"):
                    execution["ok"] = False
                    execution["tv_locked"] = True
                else:
                    if act == "lock":
                        tv["kids_lock"] = True
                        tv["power"] = False
                        execution["tv"] = self._dispatch_tv("off", params)
                    elif act == "unlock":
                        tv["kids_lock"] = False
                        execution["tv"] = {"target": tv.get("mode_source", "simulator"), "unlocked": True}
                    elif act == "on":
                        tv["power"] = True
                    elif act == "off":
                        tv["power"] = False
                    elif act == "mute":
                        tv["muted"] = True
                    elif act == "unmute":
                        tv["muted"] = False
                    elif act == "volume_up":
                        tv["power"] = True
                        tv["muted"] = False
                        tv["volume"] = min(100, int(tv.get("volume", 25)) + 5)
                    elif act == "volume_down":
                        tv["power"] = True
                        tv["volume"] = max(0, int(tv.get("volume", 25)) - 5)
                    elif act == "set_volume":
                        tv["power"] = True
                        tv["muted"] = False
                        tv["volume"] = max(0, min(100, int(params.get("volume", 25))))
                    elif act == "channel_up":
                        tv["power"] = True
                        tv["channel"] = int(tv.get("channel", 101)) + 1
                        tv["channel_name"] = ""
                    elif act == "channel_down":
                        tv["power"] = True
                        tv["channel"] = max(1, int(tv.get("channel", 101)) - 1)
                        tv["channel_name"] = ""
                    elif act == "set_channel":
                        tv["power"] = True
                        tv["channel"] = max(1, int(params.get("channel", 101)))
                        tv["channel_name"] = str(params.get("channel_name", ""))
                    elif act == "open_app":
                        tv["power"] = True
                        tv["app"] = params.get("app", "YouTube")
                    elif act == "play_media":
                        tv["power"] = True
                        tv["app"] = str(params.get("app", "YouTube"))
                        tv["media_query"] = str(params.get("query", ""))
                    elif act == "type_text":
                        tv["power"] = True
                        tv["last_typed_text"] = str(params.get("text", ""))
                    elif act in ("play_pause", "home", "back", "ok", "dpad_up", "dpad_down", "dpad_left", "dpad_right"):
                        tv["power"] = True

                    if act not in ("status", "lock", "unlock"):
                        execution["tv"] = self._dispatch_tv(act, params)

        except AtombergError as exc:
            self.state["fan"] = prev_fan
            if exc.offline:
                self.state["fan"]["online"] = False
            execution["ok"] = False
            execution["offline_error"] = exc.offline
            execution["error"] = exc.message
        except FanBridgeError as exc:
            self.state["fan"] = prev_fan
            self.state["fan"]["online"] = False
            execution["ok"] = False
            execution["fan_error"] = exc.message
            execution["error"] = exc.message
        except LightBridgeError as exc:
            self.state["light"] = prev_light
            self.state["light"]["online"] = False
            execution["ok"] = False
            execution["light_error"] = exc.message
            execution["error"] = exc.message
        except PlugBridgeError as exc:
            self.state["plug"] = prev_plug
            self.state["plug"]["online"] = False
            execution["ok"] = False
            execution["plug_error"] = exc.message
            execution["error"] = exc.message
        except AndroidTVError as exc:
            self.state["tv"] = prev_tv
            if act == "lock":
                self.state["tv"]["kids_lock"] = True
            self.state["tv"]["online"] = False
            execution["ok"] = False
            execution["tv_error"] = exc.message
            execution["error"] = exc.message
        except BroadlinkError as exc:
            if dev == "fan":
                self.state["fan"] = prev_fan
                self.state["fan"]["online"] = False
                execution["fan_error"] = exc.message
            elif dev == "light":
                self.state["light"] = prev_light
                self.state["light"]["online"] = False
                execution["light_error"] = exc.message
            else:
                self.state["ac"] = prev_ac
                self.state["ac"]["online"] = False
                execution["ac_error"] = exc.message
            execution["ok"] = False
            execution["error"] = exc.message
        except requests.RequestException as exc:
            if dev == "fan":
                self.state["fan"] = prev_fan
                self.state["fan"]["online"] = False
                execution["fan_error"] = str(exc)
            elif dev == "light":
                self.state["light"] = prev_light
                self.state["light"]["online"] = False
                execution["light_error"] = str(exc)
            elif dev == "plug":
                self.state["plug"] = prev_plug
                self.state["plug"]["online"] = False
                execution["plug_error"] = str(exc)
            elif dev == "tv":
                self.state["tv"] = prev_tv
                self.state["tv"]["online"] = False
                execution["tv_error"] = str(exc)
            elif dev == "ac":
                self.state["ac"] = prev_ac
                self.state["ac"]["online"] = False
                execution["ac_error"] = str(exc)
            execution["ok"] = False
            execution["error"] = str(exc)
        except (ValueError, TypeError) as exc:
            execution["ok"] = False
            execution["error"] = f"Invalid parameter value: {exc}"

        room_slot = self.state.setdefault("rooms", {}).setdefault(target_room, {})
        for dev_k in ("fan", "ac", "tv", "light", "plug"):
            room_slot[dev_k] = self.state[dev_k]

        if target_room != orig_active_room:
            execution["target_states"] = {
                k: dict(self.state.get(k, {})) for k in ("fan", "ac", "tv", "light", "plug")
            }
            self._sync_room_to_top(orig_active_room)

        self._save_state()
        return execution

    def append_history(self, user_text: str, reply_text: str, intent: Dict[str, Any]) -> None:
        entry = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "user": user_text,
            "reply": reply_text,
            "language": intent.get("language"),
            "device": intent.get("device"),
            "action": intent.get("action"),
        }
        hist = self.state.setdefault("history", [])
        hist.insert(0, entry)
        self.state["history"] = hist[:25]
        self._save_state()
