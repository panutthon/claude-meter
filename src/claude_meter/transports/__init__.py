"""Transports deliver rendered bytes to a physical display."""
from __future__ import annotations

from typing import Optional, Protocol

import requests


class Transport(Protocol):
    """Push rendered bytes somewhere visible."""

    def push(self, payload: bytes) -> int:
        """Send the payload. Return bytes-on-wire for logging."""


def get(name: str, **kwargs) -> Transport:
    if name == "geekmagic":
        # Auto-detect: the SmallTV-Ultra speaks a different HTTP API.
        return _AutoGeekmagic(**kwargs)
    if name == "geekmagic-classic":
        from claude_meter.transports.geekmagic import GeekmagicTransport
        return GeekmagicTransport(**kwargs)
    if name == "geekmagic-ultra":
        from claude_meter.transports.geekmagic_ultra import GeekmagicUltraTransport
        return GeekmagicUltraTransport(**kwargs)
    raise ValueError(f"unknown transport: {name!r}")


def detect_model(host: str) -> Optional[str]:
    """Return the device's model string from /v.json, or None if unknown."""
    base = host if host.startswith("http") else f"http://{host}"
    try:
        resp = requests.get(f"{base.rstrip('/')}/v.json", timeout=(5, 5))
        resp.raise_for_status()
        model = resp.json().get("m")
    except (requests.RequestException, ValueError, AttributeError):
        return None
    return model if isinstance(model, str) else None


class _AutoGeekmagic:
    """Pick the classic or Ultra transport on first push.

    Detection is deferred to push() so a device that is offline at
    startup is retried by the loop instead of crashing it.
    """

    def __init__(self, host: str, mode: str):
        self._host  = host
        self._mode  = mode
        self._inner: Optional[Transport] = None

    def push(self, payload: bytes) -> int:
        if self._inner is None:
            self._inner = self._resolve()
        return self._inner.push(payload)

    def _resolve(self) -> Transport:
        model = detect_model(self._host)
        if model is None:
            # /v.json missing on classic firmware; but a dead device also
            # lands here — raise so the loop retries detection later.
            _require_reachable(self._host)
            name = "geekmagic-classic"
        else:
            name = "geekmagic-ultra" if "ultra" in model.lower() else "geekmagic-classic"
        print(f"device model: {model or 'unknown'} -> transport {name}", flush=True)
        return get(name, host=self._host, mode=self._mode)


def _require_reachable(host: str) -> None:
    base = host if host.startswith("http") else f"http://{host}"
    requests.get(f"{base.rstrip('/')}/", timeout=(5, 5)).close()
