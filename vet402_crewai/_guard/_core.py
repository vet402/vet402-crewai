"""Call vendored guard-core through Node (no duplicated decision logic)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

_BRIDGE = Path(__file__).resolve().with_name("bridge_cli.mjs")
NODE_TIMEOUT_S = 30.0


def _node() -> str:
    wanted = os.environ.get("VET402_CREWAI_NODE") or "node"
    found = shutil.which(wanted)
    if found is None:
        raise RuntimeError(
            f"Node.js 20 or newer is required, and '{wanted}' was not found. "
            "Install Node.js or set VET402_CREWAI_NODE to its path."
        )
    return found


def invoke(op: str, **payload: Any) -> Any:
    from vet402_crewai._guard.client import runtime_config

    # The request goes through stdin: arguments are visible to other users (ps) and limited in size.
    body = json.dumps({"op": op, "config": runtime_config(), **payload})
    try:
        done = subprocess.run(
            [_node(), str(_BRIDGE)],
            input=body,
            capture_output=True,
            encoding="utf-8",
            timeout=NODE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Node.js did not answer within {NODE_TIMEOUT_S:g} seconds") from None
    if done.returncode != 0:
        try:
            detail = json.loads(done.stderr)["error"]
        except (ValueError, KeyError, TypeError):
            detail = f"Node.js exited with {done.returncode}"
        raise RuntimeError(detail)
    return json.loads(done.stdout)
