"""
Direct Android TV / Google TV controller over Wi-Fi using ADB TCP/IP (adb-shell).
No external adb.exe binary required.
"""
from __future__ import annotations

import concurrent.futures
import os
import re
import socket
import urllib.parse
from typing import Any, Dict, List, Optional

import time
from adb_shell.adb_device import AdbDeviceTcp
from adb_shell.auth.keygen import keygen
from adb_shell.auth.sign_pythonrsa import PythonRSASigner


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ADBKEY_PATH = os.path.join(BASE_DIR, ".adbkey")

# Standard Android TV package IDs
ANDROID_TV_APPS: Dict[str, List[str]] = {
    "YouTube": ["com.google.android.youtube.tv", "com.google.android.youtube"],
    "Netflix": ["com.netflix.ninja", "com.netflix.mediaclient"],
    "Prime Video": ["com.amazon.amazonvideo.livingroom", "com.amazon.avod.thirdpartyclient"],
    "Hotstar": ["in.startv.hotstar", "in.startv.hotstar.dplus"],
    "JioCinema": ["com.jio.media.ondemand", "com.viacom18.tv.jiocinema"],
    "Spotify": ["com.spotify.tv.android", "com.spotify.music"],
}

# Android KeyEvent constants
KEYCODES: Dict[str, int] = {
    "home": 3,
    "back": 4,
    "dpad_up": 19,
    "dpad_down": 20,
    "dpad_left": 21,
    "dpad_right": 22,
    "dpad_center": 23,
    "ok": 23,
    "volume_up": 24,
    "volume_down": 25,
    "power": 26,
    "play_pause": 85,
    "media_next": 87,
    "media_prev": 88,
    "mute": 164,
    "channel_up": 166,
    "channel_down": 167,
    "wakeup": 224,
    "sleep": 223,
    "enter": 66,
}


class AndroidTVError(Exception):
    """Structured error from Android TV ADB control."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _get_local_subnet_prefixes() -> List[str]:
    prefixes = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        parts = ip.split(".")
        if len(parts) == 4:
            prefixes.add(".".join(parts[:3]))
    except Exception:
        pass
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                parts = ip.split(".")
                if len(parts) == 4:
                    prefixes.add(".".join(parts[:3]))
    except Exception:
        pass
    return list(prefixes)


def scan_lan_android_tvs(port: int = 5555, timeout: float = 0.35) -> List[Dict[str, Any]]:
    """Fast parallel scan on local Wi-Fi subnet for devices listening on ADB port 5555."""
    prefixes = _get_local_subnet_prefixes()
    if not prefixes:
        return []

    candidates = [f"{prefix}.{i}" for prefix in prefixes for i in range(1, 255)]
    found: List[Dict[str, Any]] = []

    def probe(ip: str) -> Optional[Dict[str, Any]]:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            if sock.connect_ex((ip, port)) == 0:
                return {"ip": ip, "port": port}
        except Exception:
            return None
        finally:
            sock.close()
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        for res in pool.map(probe, candidates):
            if res:
                found.append(res)
    return found


class AndroidTVClient:
    """Controls an Android TV over Wi-Fi ADB TCP/IP with Wake-on-LAN support."""

    def __init__(self, host: str = "", port: int = 5555, mac_address: str = "", key_path: str = DEFAULT_ADBKEY_PATH):
        self.host = (host or "").strip()
        self.port = int(port or 5555)
        self.mac_address = (mac_address or "").strip()
        self.key_path = key_path
        self._device: Optional[AdbDeviceTcp] = None

    def is_configured(self) -> bool:
        return bool(self.host)

    def configure(self, host: str, port: int = 5555, mac_address: str = "") -> None:
        self.disconnect()
        self.host = (host or "").strip()
        self.port = int(port or 5555)
        if mac_address is not None:
            self.mac_address = (mac_address or "").strip()

    @staticmethod
    def send_wol(mac_address: str, host_hint: str = "") -> bool:
        cleaned = re.sub(r"[^0-9a-fA-F]", "", mac_address or "")
        if len(cleaned) != 12:
            return False
        packet = b"\xff" * 6 + bytes.fromhex(cleaned) * 16
        targets = {"255.255.255.255"}
        if host_hint and host_hint.count(".") == 3:
            targets.add(".".join(host_hint.split(".")[:3]) + ".255")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for tgt in targets:
                for port in (9, 7):
                    sock.sendto(packet, (tgt, port))
        finally:
            sock.close()
        return True

    def _ensure_signer(self) -> PythonRSASigner:
        priv_path = self.key_path
        pub_path = f"{self.key_path}.pub"
        if not os.path.exists(priv_path) or not os.path.exists(pub_path):
            keygen(priv_path)
        with open(pub_path, "r", encoding="utf-8") as f:
            pub = f.read()
        with open(priv_path, "r", encoding="utf-8") as f:
            priv = f.read()
        return PythonRSASigner(pub, priv)

    def connect(self, auth_timeout_s: float = 12.0) -> AdbDeviceTcp:
        if not self.is_configured():
            raise AndroidTVError("Android TV IP address is not configured.")
        if self._device is not None and self._device.available:
            return self._device

        signer = self._ensure_signer()
        dev = AdbDeviceTcp(self.host, self.port, default_transport_timeout_s=5.0)
        try:
            dev.connect(rsa_keys=[signer], auth_timeout_s=auth_timeout_s, read_timeout_s=8.0)
        except Exception as exc:
            raise AndroidTVError(
                f"Could not connect to Android TV at {self.host}:{self.port}. "
                f"Check TV Wi-Fi, enable Network/USB Debugging, and accept the pairing popup on TV. ({exc})"
            ) from exc
        self._device = dev
        return dev

    def disconnect(self) -> None:
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
            self._device = None

    def shell(self, cmd: str) -> str:
        last_exc = None
        for attempt in range(2):
            try:
                dev = self.connect()
                return dev.shell(cmd, read_timeout_s=8.0)
            except Exception as exc:
                last_exc = exc
                self.disconnect()
        raise AndroidTVError(f"Android TV command failed: {last_exc}")

    def test_connection(self) -> Dict[str, Any]:
        model = self.shell("getprop ro.product.model").strip()
        manufacturer = self.shell("getprop ro.product.manufacturer").strip()
        android_ver = self.shell("getprop ro.build.version.release").strip()
        mac_out = self.shell("cat /sys/class/net/wlan0/address 2>/dev/null || cat /sys/class/net/eth0/address 2>/dev/null || true").strip()
        mac_match = re.search(r"([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})", mac_out)
        detected_mac = mac_match.group(1) if mac_match else self.mac_address
        if detected_mac:
            self.mac_address = detected_mac
        return {
            "host": self.host,
            "port": self.port,
            "model": model or "Android TV",
            "manufacturer": manufacturer,
            "android_version": android_ver,
            "mac_address": detected_mac,
        }

    def send_key(self, key_name: str) -> str:
        code = KEYCODES.get(key_name.lower())
        if code is None:
            raise AndroidTVError(f"Unsupported Android TV key: {key_name}")
        return self.shell(f"input keyevent {code}")

    def send_digits_channel(self, channel_num: int) -> None:
        digits = str(max(1, int(channel_num)))
        # Keycodes: '0' = 7 .. '9' = 16
        cmds = [f"input keyevent {7 + int(d)}" for d in digits]
        cmds.append(f"input keyevent {KEYCODES['enter']}")
        self.shell(" && ".join(cmds))

    def set_volume_level(self, level: int) -> None:
        target = max(0, min(100, int(level)))
        out = self.shell("cmd media_session volume --stream 3 --get 2>&1 || true")
        m = re.search(r"range\s+is\s+\[(\d+)\.\.(\d+)\]", out)
        if m:
            max_v = max(1, int(m.group(2)))
            scaled = round((target / 100.0) * max_v)
            res = self.shell(f"cmd media_session volume --stream 3 --set {scaled} 2>&1 || true")
            if "error" not in res.lower() and "exception" not in res.lower():
                return
        # Fallback: step volume proportionally if media_session isn't supported
        step_key = KEYCODES["volume_up"] if target >= 35 else KEYCODES["volume_down"]
        self.shell(f"input keyevent {step_key} && input keyevent {step_key}")

    def open_app(self, app_name: str) -> str:
        packages = ANDROID_TV_APPS.get(app_name, [])
        if not packages:
            raise AndroidTVError(f"Unknown TV app: {app_name}")
        for pkg in packages:
            out = self.shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1 2>&1")
            if "Events injected" in out:
                return pkg
            if "No activities found" not in out and "error" not in out.lower() and "aborted" not in out.lower():
                return pkg
        raise AndroidTVError(f"{app_name} is not installed on this Android TV.")

    def type_text(self, text: str, submit: bool = True) -> str:
        """Type text directly into Android TV active search/input box via ADB."""
        clean = str(text or "").strip()
        if not clean:
            raise AndroidTVError("Empty text cannot be sent to TV.")
        escaped = re.sub(r"([\"'\\`$;&|<>()!*?])", r"\\\1", clean).replace(" ", "%s")
        self.shell(f"input text {escaped}")
        if submit:
            self.send_key("enter")
        return clean

    def play_media(self, query: str, app_name: str = "YouTube") -> str:
        """Search and play song/movie/show on YouTube or OTT app (Netflix, Hotstar, JioCinema, Prime Video, Spotify)."""
        q = (query or "").strip()
        app_key = (app_name or "YouTube").strip()
        if not q:
            return self.open_app(app_key)
        encoded = urllib.parse.quote_plus(q)
        uri_map = {
            "YouTube": f"https://www.youtube.com/results?search_query={encoded}",
            "Netflix": f"nflx://www.netflix.com/search?q={encoded}",
            "Hotstar": f"https://www.hotstar.com/in/explore?search_query={encoded}",
            "JioCinema": f"https://www.jiocinema.com/search/{urllib.parse.quote(q)}",
            "Prime Video": f"https://app.primevideo.com/search?phrase={encoded}",
            "Spotify": f"spotify:search:{encoded}",
        }
        url = uri_map.get(app_key, uri_map["YouTube"])
        out = self.shell(
            f'am start -a android.intent.action.VIEW -d "{url}" 2>&1'
        )
        if "Error" in out or "unable to resolve" in out.lower():
            pkg = self.open_app(app_key)
            return f"{pkg} ({app_key} opened for '{q}')"
        return f"{app_key}: {q}"

    def execute(self, action: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        params = params or {}
        if action == "on":
            try:
                self.send_key("wakeup")
                return {"target": "android_tv_adb", "action": "on"}
            except AndroidTVError:
                if self.mac_address and self.send_wol(self.mac_address, host_hint=self.host):
                    time.sleep(1.5)
                    try:
                        self.send_key("wakeup")
                        return {"target": "android_tv_adb", "action": "on", "wol_sent": True}
                    except AndroidTVError:
                        return {"target": "android_tv_wol", "action": "on", "wol_sent": True}
                raise
        elif action == "off":
            self.send_key("sleep")
        elif action == "mute":
            self.send_key("mute")
        elif action == "unmute":
            self.send_key("mute")
        elif action == "volume_up":
            self.send_key("volume_up")
        elif action == "volume_down":
            self.send_key("volume_down")
        elif action == "set_volume":
            self.set_volume_level(int(params.get("volume", 25)))
        elif action == "channel_up":
            self.send_key("channel_up")
        elif action == "channel_down":
            self.send_key("channel_down")
        elif action == "set_channel":
            self.send_digits_channel(int(params.get("channel", 1)))
        elif action == "open_app":
            pkg = self.open_app(str(params.get("app", "YouTube")))
            return {"target": "android_tv_adb", "package": pkg}
        elif action == "play_media":
            played = self.play_media(str(params.get("query", "")), str(params.get("app", "YouTube")))
            return {"target": "android_tv_adb", "played": played}
        elif action == "type_text":
            typed = self.type_text(str(params.get("text", "")), submit=bool(params.get("submit", True)))
            return {"target": "android_tv_adb", "typed": typed}
        elif action == "lock":
            self.send_key("sleep")
            return {"target": "android_tv_adb", "action": "lock"}
        elif action == "unlock":
            self.send_key("wakeup")
            return {"target": "android_tv_adb", "action": "unlock"}
        elif action in KEYCODES:
            self.send_key(action)
        else:
            raise AndroidTVError(f"Unsupported TV action: {action}")
        return {"target": "android_tv_adb", "action": action}
