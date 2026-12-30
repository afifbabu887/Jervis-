"""Thin JSON-line IPC client for the on-device server (127.0.0.1:8765)."""
from __future__ import annotations
import json, socket
from typing import Any, Optional

class IpcClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 8765, timeout: float = 5.0):
        self.host, self.port, self.timeout = host, port, timeout

    def call(self, payload: dict, timeout: Optional[float] = None) -> dict:
        t = timeout or self.timeout
        with socket.create_connection((self.host, self.port), timeout=t) as s:
            s.sendall((json.dumps(payload) + "\n").encode())
            data = s.makefile("r").readline()
            if not data:
                raise ConnectionError("empty response from IPC server")
            return json.loads(data)

    def ping(self) -> bool:
        try:
            return bool(self.call({"cmd": "ping"}, timeout=2.0).get("ok"))
        except Exception:
            return False

    def dump_tree(self) -> dict:
        return self.call({"cmd": "dumpTree"})

    def tap(self, x: float, y: float) -> dict:
        return self.call({"cmd": "tap", "x": x, "y": y})

    def swipe(self, x1: float, y1: float, x2: float, y2: float) -> dict:
        return self.call({"cmd": "swipe", "x1": x1, "y1": y1, "x2": x2, "y2": y2})

    def back(self) -> dict: return self.call({"cmd": "back"})
    def home(self) -> dict: return self.call({"cmd": "home"})
    def stop(self) -> dict: return self.call({"cmd": "stop"})
