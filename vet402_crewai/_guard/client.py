"""Settings and vet402 lookups via guard-core."""

from __future__ import annotations

import copy
import os
import re
import threading
import time
from typing import Any

from vet402_crewai._guard import _core

__version__ = "0.1.2"
USER_AGENT = f"vet402-crewai/{__version__}"
# Not a setting: "crewai run" loads the project's .env, and that could make every seller look fine.
API_BASE = "https://vet402.com"

CACHE_S = 300.0
_MAX_REMEMBERED = 1000
_ANSWERS = {"ALLOW", "WARN", "BLOCK", "unknown"}  # failed lookups are asked again

# "seller.example." and "seller.example" are the same host. vet402 records the second form.
_LAST_DOTS = re.compile(r"^(https?://[^/?#\\]*?[^/?#\\.:])[.\u3002\uff0e\uff61]+(?=(?::\d*)?(?:[/?#]|$))", re.IGNORECASE)

_lock = threading.Lock()
_remembered: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}


def _api_base() -> str:
    return API_BASE


def runtime_config() -> dict[str, Any]:
    raw = os.environ.get("VET402_CREWAI_TIMEOUT_MS") or "6000"
    if not raw.isdecimal() or not 1 <= int(raw) <= 10000:
        raise ValueError("VET402_CREWAI_TIMEOUT_MS must be a whole number from 1 to 10000")
    cfg: dict[str, Any] = {"api": _api_base(), "userAgent": USER_AGENT, "timeoutMs": int(raw)}
    key = os.environ.get("VET402_CREWAI_API_KEY")
    if key:
        cfg["apiKey"] = key
    return cfg


def check_runtime() -> None:
    """Raise when guard-core cannot run here."""
    major = int(_core.invoke("version")["node"].split(".")[0])
    if major < 20:
        raise RuntimeError(f"Node.js 20 or newer is required, found {major}")


def clear_cache() -> None:
    with _lock:
        _remembered.clear()


def check_many(payments: list[dict[str, Any]], *, again: bool = False) -> list[dict[str, Any]]:
    """Look up every payment and route it. Answers are remembered for five minutes.

    again: ask vet402 now, also when an answer is remembered.
    """
    payments = [{**p, "url": _LAST_DOTS.sub(r"\1", p["url"]) if p.get("url") else None} for p in payments]
    api, now = _api_base(), time.monotonic()
    with _lock:
        known = [
            {"method": method, "url": url, "record": record}
            for (base, method, url), (at, record) in _remembered.items()
            if base == api and now - at < CACHE_S
        ]
        wanted = {(p.get("method") or "GET").upper() for p in payments}
        known = [] if again else [k for k in known if k["method"] in wanted]
    items = _core.invoke("guard", payments=payments, known=known)
    if len(items) != len(payments):
        raise RuntimeError("guard-core did not answer for every payment")
    with _lock:
        for item in items:
            key = (api, item["method"], item["url"])
            if item["fresh"] and item["url"] and item["record"]["status"] in _ANSWERS:
                _remembered.pop(key, None)
                _remembered[key] = (now, copy.deepcopy(item["record"]))
        while len(_remembered) > _MAX_REMEMBERED:
            del _remembered[next(iter(_remembered))]
    return items


def check_sync(url: str, method: str | None = None) -> dict[str, Any]:
    return check_many([{"url": url, "method": method or "GET"}])[0]["record"]


def find_sync(query: str) -> dict[str, Any]:
    return _core.invoke("find", query=query)
