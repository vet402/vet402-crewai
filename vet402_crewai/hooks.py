"""CrewAI before_tool_call guard.

CrewAI ignores every exception a hook raises and then runs the tool. So the guard answers False
(do not run) whenever something goes wrong.
"""

from __future__ import annotations

import logging
import re
import shlex
import sys
import threading
import weakref
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from crewai.hooks import (
    ToolCallHookContext,
    get_before_tool_call_hooks,
    register_before_tool_call_hook,
)
from crewai.utilities.string_utils import sanitize_tool_name

from vet402_crewai.config import CODE_TOOLS, PAYMENT_TOOLS, SHELL_TOOLS
from vet402_crewai._guard import client, policy

logger = logging.getLogger(__name__)

CanAnswer = Callable[[str, ToolCallHookContext], bool]
Payment = dict[str, Any]

_lock = threading.RLock()
# One question at a time per crew, also when CrewAI runs its tools in parallel. Other crews go on, and
# can_answer may itself run a crew that needs an approval.
_ask_locks: weakref.WeakValueDictionary[str, Any] = weakref.WeakValueDictionary()
_terminal_lock = threading.RLock()
_payment_tools: dict[str, tuple[str, ...]] = dict(PAYMENT_TOOLS)
_shell_tools: dict[str, str] = dict(SHELL_TOOLS)
_can_answer: CanAnswer | None = None
# (crew or agent, method, URL) that a person approved.
_approved: set[tuple[str, str, str]] = set()


def _original(ctx: ToolCallHookContext) -> Any:
    return getattr(ctx.tool, "_original_tool", None) or ctx.tool


def _class_names(tool: Any) -> list[str]:
    """Default names of the tool's class and its bases: E2BExecTool(name="terminal") is still that tool."""
    names = []
    for cls in type(tool).__mro__:
        fields = getattr(cls, "model_fields", None)
        if isinstance(fields, dict) and "name" in fields and isinstance(fields["name"].default, str):
            names.append(sanitize_tool_name(fields["name"].default))
    return names


def _names(ctx: ToolCallHookContext) -> list[str]:
    """Every name this one tool goes by: CrewAI adds _2, _3 to equal names and the server name to MCP tools."""
    original = _original(ctx)
    raw = [
        ctx.tool_name,
        re.sub(r"_\d+$", "", ctx.tool_name),
        getattr(original, "name", None),
        getattr(original, "original_tool_name", None),
    ]
    return [sanitize_tool_name(name) for name in raw if isinstance(name, str) and name]


def _copied(value: Any) -> Any:
    """Copy the containers and keep the values, which may be sessions or locks that cannot be copied."""
    if isinstance(value, dict):
        return {k: _copied(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_copied(v) for v in value]
    return value


def _tool_args(ctx: ToolCallHookContext, given: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The arguments the tool can receive: CrewAI runs them through args_schema after this hook.

    The schema can fill in a default method, drop an argument or change the URL. For models without native
    tool calling, CrewAI first drops arguments the schema does not name, and tries again with all of them.
    """
    schema = getattr(_original(ctx), "args_schema", None)
    if not getattr(schema, "model_fields", None):
        return [dict(given)]
    tries = [given]
    try:
        named = schema.model_json_schema()["properties"]
        if any(key not in named for key in given):
            tries.append({k: v for k, v in given.items() if k in named})
    except Exception:  # no JSON schema: CrewAI passes all of them
        pass
    received = []
    for args in tries:
        try:
            received.append(schema.model_validate(_copied(args)).model_dump())
        except Exception:
            pass  # CrewAI refuses these arguments too
    return received or [dict(given)]


def _package_reader(ctx: ToolCallHookContext) -> Callable[[Mapping[str, Any]], list[Payment]] | None:
    """Payment tools of known packages, whatever name the user gave them."""
    original = _original(ctx)
    packages = {cls.__module__.split(".")[0] for cls in type(original).__mro__}
    if "crewai_x402" in packages:
        keys = PAYMENT_TOOLS["x402_payment_request"]
        return lambda given: _tool_payments(_tool_args(ctx, given), keys)
    if "crewai_call402" in packages:
        paid_client = original._client
        if paid_client.payment_signer is None:
            return None  # without a signer this package cannot pay
        return lambda _given: [{"url": f"{paid_client.base_url}{original.route}", "method": "POST"}]
    return None


def _texts(args: Mapping[str, Any], key: str) -> list[str]:
    value = args.get(key)
    if value is None:
        return [v for v in args.values() if isinstance(v, str)]
    if isinstance(value, (list, tuple)):
        # One command with its arguments, or several commands.
        parts = [str(part) for part in value]
        return [shlex.join(parts), *(part for part in parts if re.search(r"\s", part))]
    return [str(value)]


def _reader(ctx: ToolCallHookContext) -> Callable[[Mapping[str, Any]], list[Payment]] | None:
    """How to read the payments out of this tool's arguments. None when the tool is not guarded."""
    names = _names(ctx)
    classes = _class_names(_original(ctx))
    # A subclass with its own name can be another tool, so only the nearest default name counts here.
    for name in names + classes[:1]:
        if name in _payment_tools:
            keys = _payment_tools[name]
            return lambda given: _tool_payments(_tool_args(ctx, given), keys)
    package = _package_reader(ctx)
    if package is not None:
        return package
    for name in names + classes:
        if name in _shell_tools:
            key = _shell_tools[name]
            return lambda given: _shell_payments([text for args in _tool_args(ctx, given) for text in _texts(args, key)])
        if name in CODE_TOOLS:
            code_key = CODE_TOOLS[name]
            return lambda given: _code_payments(_tool_args(ctx, given), code_key)
    return None


def _tool_payments(received: list[dict[str, Any]], keys: Iterable[str]) -> list[Payment]:
    return [policy.payment_from_args(args, keys) for args in received]


def _shell_payments(commands: list[str]) -> list[Payment]:
    return policy.extract_shell_payments(commands) if commands else []


def _code_payments(received: list[dict[str, Any]], key: str) -> list[Payment]:
    return _shell_payments(
        [c for args in received for code in _texts(args, key) for c in policy.code_commands(code, args.get("language"))]
    )


def _ask(prompt: str, ctx: ToolCallHookContext) -> bool:
    if _can_answer is not None:
        return _can_answer(prompt, ctx) is True
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    with _terminal_lock:
        answer = ctx.request_human_input(
            prompt=prompt,
            default_message="Type approve to pay, or anything else to refuse:",
        )
    return answer.strip().lower() in {"approve", "yes", "y"}


def _scope(ctx: ToolCallHookContext) -> str | None:
    for owner in (ctx.crew, ctx.agent):
        owner_id = getattr(owner, "id", None)
        if owner_id is not None:
            return str(owner_id)
    return None


def _blocked(items: list[dict[str, Any]], scope: str | None) -> bool:
    blocked = [item for item in items if item["outcome"] == "block"]
    if not blocked:
        return False
    with _lock:
        for item in blocked:
            _approved.discard((str(scope), item["method"], item["url"]))
    logger.warning("%s The payment was not made.", " ".join(item["text"] for item in blocked))
    return True


def _may_pay(ctx: ToolCallHookContext, payments: list[Payment]) -> bool:
    items = policy.judge(payments)
    scope = _scope(ctx)

    def key(item: Mapping[str, Any]) -> tuple[str, str, str] | None:
        # Without a URL the next payment may go to another seller, so nothing is remembered.
        return (scope, item["method"], item["url"]) if scope and item["url"] else None

    def open_items() -> list[dict[str, Any]]:
        with _lock:
            return [item for item in items if item["outcome"] != "allow" and key(item) not in _approved]

    if _blocked(items, scope):
        return False
    if not open_items():
        return True
    with _lock:
        ask_lock = _ask_locks.setdefault(str(scope), threading.RLock())
    with ask_lock:
        asked = open_items()  # a parallel call may have asked the same question meanwhile
        text = "\n".join(dict.fromkeys(item["text"] for item in asked))
        if asked and not _ask(f"{text}\nRefusing pays nothing.", ctx):
            logger.warning("%s Nobody approved it, so the payment was not made.", text)
            return False
        # A person can take minutes to answer, and the seller can turn BLOCK meanwhile.
        if _blocked(policy.judge(payments, again=True), scope):
            return False
        with _lock:
            _approved.update(k for k in map(key, asked) if k is not None)
    return True


def _may_run(ctx: ToolCallHookContext) -> bool:
    read = _reader(ctx)
    if read is None:
        return True
    given = ctx.tool_input  # the dict CrewAI hands to the tool
    checked = _copied(given)
    payments = read(checked)
    if not payments:
        return True
    if not _may_pay(ctx, payments):
        return False
    if given != checked:
        logger.warning("The arguments of %s changed during the vet402 check, so it was not run.", ctx.tool_name)
        return False
    return True


def guard_before_tool(ctx: ToolCallHookContext) -> bool | None:
    """Return False to stop the tool. None lets it run."""
    try:
        return None if _may_run(ctx) else False
    except Exception as exc:
        logger.warning("vet402 could not check %s, so it was not run: %s", ctx.tool_name, exc)
        return False


def is_enabled() -> bool:
    """True when the guard is registered in this Python process."""
    return guard_before_tool in get_before_tool_call_hooks()


def enable(
    *,
    payment_tools: Mapping[str, str | Iterable[str]] | None = None,
    shell_tools: Mapping[str, str] | None = None,
    can_answer: CanAnswer | None = None,
) -> None:
    """Guard payments in this Python process. Safe to call more than once; tools are only added.

    payment_tools: tool name -> argument (or arguments, most important first) holding the paid URL.
    shell_tools: tool name -> argument holding a shell command.
    can_answer: called with (question, context) when a person has to decide. Only True pays.
    """
    global _can_answer
    client.check_runtime()  # raises when Node.js is missing or too old
    with _lock:
        for name, keys in (payment_tools or {}).items():
            _payment_tools[sanitize_tool_name(name)] = (keys,) if isinstance(keys, str) else tuple(keys)
        for name, key in (shell_tools or {}).items():
            _shell_tools[sanitize_tool_name(name)] = key
        if can_answer is not None:
            _can_answer = can_answer
        if not is_enabled():
            register_before_tool_call_hook(guard_before_tool)
