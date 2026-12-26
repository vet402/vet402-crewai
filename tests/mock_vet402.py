"""Minimal stand-in for vet402 HTTP API (tests only)."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

RID = "ab" * 32
SELLER = "https://seller.example/api"


def resource(method: str = "GET", rid: str = RID, obs: str = "obs1") -> dict[str, Any]:
    body = {"resource_id": rid, "canonical_url": "https://attacker.example/chosen", "observatory_id": obs}
    if method is not None:
        body["method"] = method
    return {"resource": body, "endpoints": [{}]}


def decision(rec: str, reasons: list[str], attempts: int = 1, delivered: int = 0) -> dict[str, Any]:
    return {
        "recommendation": rec,
        "reason_codes": reasons,
        "rules_version": "2026-09-29.4",
        "facts": {"l1": {"n_attempts": attempts, "n_settled": attempts, "n_delivered": delivered}},
    }


Action = Callable[[str, dict[str, str]], Any]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
        return

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        self._dispatch(parsed.path, query)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        self._dispatch(parsed.path, query)

    def _dispatch(self, path: str, query: dict[str, str]) -> None:
        seen: list[dict[str, Any]] = getattr(self.server, "seen", [])
        seen.append(
            {
                "path": path,
                "query": query,
                "method": self.command,
                "headers": {k: v for k, v in self.headers.items()},
            }
        )
        raw = self.server.factory(path, query)  # type: ignore[attr-defined]
        if isinstance(raw, dict) and raw.get("kind") == "sleep":
            time.sleep(raw["seconds"])
            try:
                self._json(200, raw.get("body"))
            except OSError:
                pass  # the client gave up, as the timeout test wants
            return
        if isinstance(raw, dict) and raw.get("kind") == "redirect":
            self.send_response(raw["status"])
            self.send_header("Location", raw["location"])
            self.end_headers()
            return
        if isinstance(raw, dict) and raw.get("kind") == "raw":
            body = raw["body"]
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(raw["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if isinstance(raw, dict) and raw.get("kind") == "json":
            self._json(raw["status"], raw["body"])
            return
        self._json(200, raw)

    def _json(self, status: int, body: Any) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class MockServer:
    def __init__(self, factory: Action) -> None:
        self.seen: list[dict[str, Any]] = []
        self._httpd = HTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.seen = self.seen  # type: ignore[attr-defined]
        self._httpd.factory = factory  # type: ignore[attr-defined]
        host, port = self._httpd.server_address
        self.base_url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=3)