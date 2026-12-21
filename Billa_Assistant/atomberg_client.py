"""
Official Atomberg Home Public Developer API client (v2 with v1 fallback).
Base URL: https://api.developer.atomberg-iot.com
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

import requests


BASE_URL = "https://api.developer.atomberg-iot.com"


class AtombergError(Exception):
    """Structured error from Atomberg Cloud API."""

    def __init__(self, message: str, status_code: Optional[int] = None, offline: bool = False):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.offline = offline


class AtombergClient:
    """Manages auth tokens, device discovery, state sync, and commands for Atomberg fans."""

    def __init__(self, api_key: str = "", refresh_token: str = "", timeout: int = 10):
        self.api_key = (api_key or "").strip()
        self.refresh_token = (refresh_token or "").strip()
        self.timeout = timeout
        self._access_token: str = ""
        self._token_fetched_at: float = 0.0
        self._api_version: str = "v2"

    def is_configured(self) -> bool:
        return bool(self.api_key and self.refresh_token)

    def update_credentials(self, api_key: str, refresh_token: str) -> None:
        self.api_key = (api_key or "").strip()
        self.refresh_token = (refresh_token or "").strip()
        self._access_token = ""
        self._token_fetched_at = 0.0

    def _token_valid(self) -> bool:
        # Atomberg access tokens last 24h; refresh proactively after 23h
        return bool(self._access_token) and (time.time() - self._token_fetched_at < 23 * 3600)

    def get_access_token(self, force_refresh: bool = False) -> str:
        if not self.is_configured():
            raise AtombergError("Atomberg API Key and Refresh Token are not configured.")
        if not force_refresh and self._token_valid():
            return self._access_token

        headers = {
            "x-api-key": self.api_key,
            "Authorization": f"Bearer {self.refresh_token}",
        }
        last_err = None
        for ver in (self._api_version, "v1" if self._api_version == "v2" else "v2"):
            url = f"{BASE_URL}/{ver}/get_access_token"
            try:
                resp = requests.get(url, headers=headers, timeout=self.timeout)
            except requests.RequestException as exc:
                raise AtombergError(f"Network error contacting Atomberg: {exc}") from exc

            if resp.status_code == 404:
                last_err = AtombergError(f"Endpoint not found on {ver}", status_code=404)
                continue
            if resp.status_code in (401, 403):
                raise AtombergError("Invalid Atomberg API Key or Refresh Token.", status_code=resp.status_code)
            if resp.status_code >= 400:
                raise AtombergError(f"Atomberg token error ({resp.status_code}): {resp.text}", status_code=resp.status_code)

            payload = resp.json()
            token = (payload.get("message") or {}).get("access_token") or payload.get("access_token")
            if not token:
                raise AtombergError(f"Unexpected token response: {payload}")
            self._api_version = ver
            self._access_token = token
            self._token_fetched_at = time.time()
            return token

        raise last_err or AtombergError("Could not obtain Atomberg access token.")

    def _request(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        token = self.get_access_token()
        for attempt in range(2):
            headers = {
                "x-api-key": self.api_key,
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
            url = f"{BASE_URL}/{self._api_version}/{endpoint.lstrip('/')}"
            try:
                resp = requests.request(method, url, headers=headers, timeout=self.timeout, **kwargs)
            except requests.RequestException as exc:
                raise AtombergError(f"Network error contacting Atomberg: {exc}") from exc

            if resp.status_code == 401 and attempt == 0:
                token = self.get_access_token(force_refresh=True)
                continue
            if resp.status_code == 503:
                raise AtombergError(
                    "Atomberg fan is offline / disconnected from Wi-Fi (503).",
                    status_code=503,
                    offline=True,
                )
            if resp.status_code >= 400:
                raise AtombergError(
                    f"Atomberg API error ({resp.status_code}): {resp.text}",
                    status_code=resp.status_code,
                )
            try:
                parsed = resp.json()
            except ValueError:
                return {"status": "success", "raw": resp.text}
            if isinstance(parsed, dict) and str(parsed.get("status", "")).lower() in ("error", "fail", "failed"):
                msg = parsed.get("message") or parsed
                raise AtombergError(f"Atomberg rejected command: {msg}", status_code=resp.status_code)
            return parsed

        raise AtombergError("Atomberg authorization failed after token refresh.", status_code=401)

    def get_list_of_devices(self) -> List[Dict[str, Any]]:
        data = self._request("GET", "get_list_of_devices")
        msg = data.get("message") or {}
        if isinstance(msg, list):
            return msg
        return msg.get("devices_list") or msg.get("device_list") or []

    def get_device_state(self, device_id: str = "all") -> List[Dict[str, Any]]:
        data = self._request("GET", "get_device_state", params={"device_id": device_id or "all"})
        msg = data.get("message") or {}
        if isinstance(msg, list):
            return msg
        return msg.get("device_state") or []

    def send_command(self, device_id: str, command: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        if not device_id:
            raise AtombergError("No Atomberg device_id selected.")
        body = {"device_id": device_id, "command": command}
        data = self._request("POST", "send_command", json=body)
        return True, data

    def test_connection(self, device_id: str = "") -> Dict[str, Any]:
        devices = self.get_list_of_devices()
        target_id = device_id or (devices[0].get("device_id", "") if devices else "")
        state_list = self.get_device_state(target_id or "all") if target_id else []
        state = state_list[0] if state_list else {}
        is_online = state.get("is_online", state.get("online", True))
        if is_online is False:
            raise AtombergError(
                "Atomberg fan found, but it is currently OFFLINE on Wi-Fi (check wall switch & router).",
                status_code=503,
                offline=True,
            )
        return {
            "device_count": len(devices),
            "selected_device_id": target_id,
            "online": bool(is_online),
            "state": state,
        }
