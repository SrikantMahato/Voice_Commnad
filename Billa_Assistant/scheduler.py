"""
Automation Scheduler for Billa:
1. Delayed Device Actions ("10 second baad fan band kar da", "15 min baad geyser off")
2. Daily Recurring Schedules ("23:00 -> AC 25C", "06:30 -> Good Morning")
"""
from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List


class BillaScheduler:
    """Thread-safe background automation loop for delayed actions & daily HH:MM routines."""

    def __init__(
        self,
        execute_callback: Callable[[Dict[str, Any]], Dict[str, Any]],
        schedules_provider: Callable[[], List[Dict[str, Any]]] | None = None,
    ):
        self.execute_callback = execute_callback
        self.schedules_provider = schedules_provider
        self._lock = threading.Lock()
        self.delayed_tasks: List[Dict[str, Any]] = []
        self._last_cron_minute: str = ""
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="BillaScheduler")
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    def add_delayed_task(
        self,
        seconds: int,
        device: str,
        action: str,
        params: Dict[str, Any] | None = None,
        room: str = "",
        label: str = "",
    ) -> Dict[str, Any]:
        secs = max(1, int(seconds))
        now = time.time()
        task = {
            "id": uuid.uuid4().hex[:8],
            "execute_at": now + secs,
            "seconds_total": secs,
            "device": device,
            "action": action,
            "params": params or {},
            "room": room,
            "label": label or f"{device}:{action}",
        }
        with self._lock:
            self.delayed_tasks.append(task)
        return self._serialize_task(task, now)

    def cancel_delayed_task(self, task_id: str = "") -> int:
        with self._lock:
            if not task_id:
                cnt = len(self.delayed_tasks)
                self.delayed_tasks.clear()
                return cnt
            before = len(self.delayed_tasks)
            self.delayed_tasks = [t for t in self.delayed_tasks if t["id"] != task_id]
            return before - len(self.delayed_tasks)

    @staticmethod
    def _serialize_task(task: Dict[str, Any], now: float) -> Dict[str, Any]:
        rem = max(0, int(round(task["execute_at"] - now)))
        return {
            "id": task["id"],
            "device": task["device"],
            "action": task["action"],
            "room": task["room"],
            "label": task["label"],
            "remaining_seconds": rem,
        }

    def list_delayed_tasks(self) -> List[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            return [self._serialize_task(t, now) for t in self.delayed_tasks]

    def tick(self, schedules: List[Dict[str, Any]] | None = None) -> List[Dict[str, Any]]:
        """Process any due delayed tasks and matching HH:MM daily schedules."""
        now = time.time()
        due: List[Dict[str, Any]] = []
        with self._lock:
            still_waiting = []
            for t in self.delayed_tasks:
                if now >= t["execute_at"]:
                    due.append(t)
                else:
                    still_waiting.append(t)
            self.delayed_tasks = still_waiting

        results: List[Dict[str, Any]] = []
        for task in due:
            res = self.execute_callback({
                "device": task["device"],
                "action": task["action"],
                "params": task["params"],
                "room": task["room"],
                "raw_text": f"[Delayed Timer] {task['label']}",
            })
            results.append({"type": "delayed", "task": task, "result": res})

        if schedules:
            today_str = datetime.now().strftime("%Y-%m-%d")
            hhmm = datetime.now().strftime("%H:%M")
            for sch in schedules:
                if not sch.get("enabled", True):
                    continue
                if sch.get("time") != hhmm:
                    continue
                if sch.get("last_run_date") == today_str:
                    continue
                sch["last_run_date"] = today_str
                lbl = str(sch.get("label") or sch.get("name") or f"{sch.get('device')}:{sch.get('action')}").strip()
                res = self.execute_callback({
                    "device": sch.get("device", "scene"),
                    "action": sch.get("action", "good_night"),
                    "params": sch.get("params") or {},
                    "room": sch.get("room", ""),
                    "raw_text": f"[Schedule {hhmm}] {lbl}".strip(),
                })
                results.append({"type": "schedule", "schedule": sch, "result": res})
        return results

    def _loop(self) -> None:
        while self._running:
            try:
                scheds = self.schedules_provider() if self.schedules_provider else None
                self.tick(schedules=scheds)
            except Exception:
                pass
            time.sleep(1.0)
