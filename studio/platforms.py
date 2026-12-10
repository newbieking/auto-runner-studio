"""Runtime platform sessions and their registry."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

import numpy as np

from studio.cdp import CDPClient


@dataclass(frozen=True)
class Platform:
    id: str
    label: str
    description: str


class PlatformSession(Protocol):
    platform: str

    def connect(self) -> dict[str, Any]: ...
    def close(self) -> None: ...
    def capture_screenshot(self, save_path: str | Path | None = None) -> np.ndarray: ...
    def get_page_url(self) -> str: ...
    def set_viewport(self, width: int, height: int) -> None: ...
    def click(self, x: int, y: int) -> None: ...
    def drag(self, x1: int, y1: int, x2: int, y2: int) -> None: ...


class CDPSession:
    platform = "cdp"

    def __init__(self, port: int = 9222, url_contains: str | None = None) -> None:
        self.client = CDPClient(port=port, url_contains=url_contains)

    def connect(self) -> dict[str, Any]:
        return self.client.connect()

    def close(self) -> None:
        self.client.close()

    def capture_screenshot(self, save_path: str | Path | None = None) -> np.ndarray:
        return self.client.capture_screenshot(save_path)

    def get_page_url(self) -> str:
        return self.client.get_page_url()

    def set_viewport(self, width: int, height: int) -> None:
        self.client.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": width,
                "height": height,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        )

    def click(self, x: int, y: int) -> None:
        self.client.click(x, y)

    def drag(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.client.drag(x1, y1, x2, y2)


PLATFORMS: dict[str, Platform] = {
    "cdp": Platform("cdp", "CDP 浏览器", "通过 Chrome DevTools Protocol 截图并发送鼠标输入。"),
}
_FACTORIES: dict[str, Callable[..., PlatformSession]] = {"cdp": CDPSession}


def platform_available(identity: str) -> bool:
    return identity in PLATFORMS and identity in _FACTORIES


def platform_descriptors() -> list[dict[str, Any]]:
    return [
        {
            "id": platform.id,
            "label": platform.label,
            "description": platform.description,
            "available": platform_available(platform.id),
        }
        for platform in PLATFORMS.values()
    ]


def create_session(
    platform: str, *, port: int = 9222, url_contains: str | None = None
) -> PlatformSession:
    factory = _FACTORIES.get(platform)
    if factory is None:
        raise ValueError(f"Unsupported platform: {platform}")
    return factory(port=port, url_contains=url_contains)
