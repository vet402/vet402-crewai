"""Read payments out of tool calls and route them to allow, ask, or block with guard-core."""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable, Mapping
from enum import Enum
from typing import Any

from vet402_crewai._guard import _core, client

# Python HTTP clients and guard-core (WHATWG URL) can disagree about the host of such a URL:
# httpx sends https://a.example\@b.example/ to b.example, WHATWG reads a.example.
# After the "?" they agree, and models write "?city=New York", so spaces are fine there.
_PLAIN_URL = re.compile(r"https?://[^/?#\\\s\x00-\x20\x7f][^?#\\\s\x00-\x20\x7f]*(?:[?#][^\\\x00-\x1f\x7f]*)?", re.IGNORECASE)


def _text(value: object) -> str | None:
    """A tool argument as text: enum members and pydantic URLs included."""
    value = getattr(value, "value", value) if isinstance(value, Enum) else value
    return None if value is None else str(value)


def payment_from_args(args: Mapping[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    """The payment a tool call makes. `url` is None when the seller cannot be read."""
    keys = list(keys)
    # Only what names the seller and the method: the other arguments may be anything, also not JSON.
    sent = {k: _text(v) for k, v in args.items() if isinstance(k, str) and (k in keys or re.search("method|verb", k, re.IGNORECASE))}
    row = _core.invoke("extractFromTool", toolName="tool", args=sent, map={"tool": keys})
    raw = next((sent[k] for k in keys if sent.get(k)), None)
    if row is None or not isinstance(raw, str) or not _PLAIN_URL.fullmatch(raw):
        return {"url": None, "method": "GET"}
    return row


# E2B runs its Python in a notebook, where "!command", "%sx command" and "%%bash" cells reach a shell.
# A trailing backslash continues the command on the next line, and %time and %%time run what follows them.
_CELL_SHELL = re.compile(r"\s*(?:%%(?:time|timeit|capture|prun)\b[^\n]*\n\s*)*%%(?:bash|sh|zsh|script|sx|system|!)[^\n]*\n(.*)", re.DOTALL)
_LINE_SHELL = re.compile(
    r"^(?:[\w.,\[\]'\" \t]+=(?:[ \t]|\\\r?\n)*|[ \t]*(?:%(?:time|timeit|prun)\b[^\n!%]*)?)"
    r"(?:!{1,2}|%(?:sx|system|sc)[ \t])[ \t]*((?:\\\r?\n|[^\n])+)",
    re.MULTILINE,
)
_SHELL_LANGUAGES = {"bash", "sh", "shell", "zsh"}


def code_commands(code: str, language: object = None) -> list[str]:
    """The shell commands to read for program code."""
    spoken = (_text(language) or "python").strip().lower()
    if spoken in _SHELL_LANGUAGES:
        return [code]
    program = f"python -c {shlex.quote(code)}"
    if not spoken.startswith("py"):
        return [program]  # a line that starts with "!" is ordinary JavaScript
    cell = _CELL_SHELL.fullmatch(code)
    if cell:
        return [cell.group(1)]
    return [program, *_LINE_SHELL.findall(code)]


def extract_shell_payments(command: str | list[str]) -> list[dict[str, Any]]:
    """The payments of one command, or of several separate ones."""
    return _core.invoke("extractPayments", command=command)


def judge(payments: list[dict[str, Any]], *, again: bool = False) -> list[dict[str, Any]]:
    """One item per payment: outcome (allow, ask, block), text, url, method, record."""
    return client.check_many(payments, again=again)
