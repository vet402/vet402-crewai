"""Tools guarded by default. SOURCES.md names the package, version and lines behind each entry."""

from __future__ import annotations

# Hook tool name -> argument keys that hold the paid URL, most important first.
PAYMENT_TOOLS: dict[str, tuple[str, ...]] = {
    "x402_payment_request": ("url",),
}

# Hook tool name -> argument that holds a shell command.
SHELL_TOOLS: dict[str, str] = {
    "e2b_sandbox_exec": "command",
    "daytona_sandbox_exec": "command",
    "execute_command": "command",
    "start_command_execution": "command",
}

# Hook tool name -> argument that holds program code.
CODE_TOOLS: dict[str, str] = {
    "e2b_sandbox_python": "code",
    "daytona_sandbox_python": "code",
    "execute_code": "code",
}
