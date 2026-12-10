"""Chrome DevTools Protocol client: page selection, screenshots, mouse input."""

from __future__ import annotations

import base64
import json
import time
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from websocket import create_connection


class CDPClient:
    """Minimal synchronous CDP client bound to one Chrome page target."""

    def __init__(
        self, port: int = 9222, timeout_sec: float = 10.0, *, url_contains: str | None = None
    ) -> None:
        self.port = port
        self.timeout_sec = timeout_sec
        self.url_contains = url_contains.strip() if url_contains is not None else None
        if self.url_contains == "":
            raise ValueError("url_contains must not be empty")
        self._ws = None
        self._msg_id = 0

    def list_targets(self) -> list[dict[str, Any]]:
        url = f"http://127.0.0.1:{self.port}/json/list"
        with urllib.request.urlopen(url, timeout=self.timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def connect(self) -> dict[str, Any]:
        """Connect to the selected page target, or the only inspectable page."""
        targets = self.list_targets()
        pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        if not pages:
            raise RuntimeError(
                f"No inspectable Chrome page found on port {self.port}. "
                "Start Chrome with remote debugging enabled first."
            )
        if self.url_contains is not None:
            matches = [p for p in pages if self.url_contains.lower() in p.get("url", "").lower()]
            if not matches:
                raise RuntimeError(f"No Chrome page URL contains {self.url_contains!r}; refusing fallback")
            if len(matches) != 1:
                raise RuntimeError(
                    f"{len(matches)} Chrome pages match {self.url_contains!r}; "
                    "use a more specific url filter or close duplicate tabs"
                )
            target = matches[0]
        elif len(pages) == 1:
            target = pages[0]
        else:
            raise RuntimeError(
                f"{len(pages)} inspectable Chrome pages on port {self.port}; "
                "select one with a URL filter instead of guessing"
            )
        self.close()
        self._ws = create_connection(target["webSocketDebuggerUrl"], timeout=self.timeout_sec)
        return target

    def close(self) -> None:
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._ws is None:
            self.connect()
        assert self._ws is not None
        self._msg_id += 1
        req_id = self._msg_id
        self._ws.send(json.dumps({"id": req_id, "method": method, "params": params or {}}))
        while True:
            raw = self._ws.recv()
            msg = json.loads(raw)
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})

    def get_page_url(self) -> str:
        res = self.call("Runtime.evaluate", {"expression": "window.location.href", "returnByValue": True})
        return str(res.get("result", {}).get("value", ""))

    def capture_screenshot(self, save_path: str | Path | None = None) -> np.ndarray:
        """Capture current viewport as a BGR OpenCV image."""
        res = self.call("Page.captureScreenshot", {"format": "png"})
        png_bytes = base64.b64decode(res["data"])
        if save_path is not None:
            p = Path(save_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(png_bytes)
        arr = np.frombuffer(png_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("Failed to decode CDP screenshot PNG")
        return img

    def click(self, x: int, y: int, hold_ms: int = 80) -> None:
        """Simulate a human-like left click at viewport coordinates (x, y)."""
        self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none"})
        self.call(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
        )
        time.sleep(hold_ms / 1000.0)
        self.call(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
        )

    def drag(self, x1: int, y1: int, x2: int, y2: int, steps: int = 16, step_ms: int = 30) -> None:
        """Interpolated drag for canvas input systems (card swaps, list scrolling)."""
        self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x1, "y": y1, "button": "none"})
        self.call(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": x1, "y": y1, "button": "left", "clickCount": 1},
        )
        for i in range(1, steps + 1):
            cx = round(x1 + (x2 - x1) * i / steps)
            cy = round(y1 + (y2 - y1) * i / steps)
            self.call(
                "Input.dispatchMouseEvent",
                {"type": "mouseMoved", "x": cx, "y": cy, "button": "left", "buttons": 1},
            )
            time.sleep(step_ms / 1000.0)
        time.sleep(0.12)
        self.call(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": x2, "y": y2, "button": "left", "clickCount": 1},
        )
