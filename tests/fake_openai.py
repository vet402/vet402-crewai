"""Tiny OpenAI-compatible HTTP server for CrewAI e2e (no network)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


class FakeOpenAIServer:
    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []

        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                with parent.lock:
                    parent.requests.append(body)
                    if not parent.script:
                        message = {"role": "assistant", "content": "done"}
                        finish = "stop"
                    else:
                        step = parent.script.pop(0)
                        if callable(step):
                            step = step(body)
                        message = step["message"]
                        finish = step.get("finish_reason", "tool_calls")
                payload = {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                }
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._httpd = HTTPServer(("127.0.0.1", 0), Handler)
        host, port = self._httpd.server_address
        self.url = f"http://{host}:{port}/v1"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=3)
