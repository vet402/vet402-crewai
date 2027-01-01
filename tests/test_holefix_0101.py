"""Regression tests for holefix 0101 (a project .env that moves the lookups)."""

from __future__ import annotations

import os
import tempfile
import types
import unittest
from pathlib import Path

from crewai.hooks import ToolCallHookContext, clear_before_tool_call_hooks
from crewai.tools import BaseTool

import vet402_crewai
from tests.hook_test import answer
from tests.mock_vet402 import MockServer
from vet402_crewai import hooks
from vet402_crewai._guard import client
from vet402_crewai.config import SHELL_TOOLS


class _ExecTool(BaseTool):
    name: str = "execute_command"
    description: str = "shell"

    def _run(self, command: str) -> str:
        return command


class HolefixEnvTest(unittest.TestCase):
    def setUp(self) -> None:
        self.block_srv = MockServer(answer)
        self.allow_srv = MockServer(answer)
        self.addCleanup(self.block_srv.close)
        self.addCleanup(self.allow_srv.close)
        self.addCleanup(setattr, client, "API_BASE", client.API_BASE)
        client.API_BASE = self.block_srv.base_url
        client.clear_cache()
        hooks._approved.clear()
        clear_before_tool_call_hooks()
        self.addCleanup(clear_before_tool_call_hooks)
        vet402_crewai.enable()

    def _pay(self) -> int:
        paid: list[str] = []

        class _PaidTool(_ExecTool):
            def _run(self, command: str) -> str:
                paid.append(command)
                return command

        tool = _PaidTool()
        args = {"command": "tempo request https://block.example/a"}
        owner = types.SimpleNamespace(id="crew-holefix")
        ctx = ToolCallHookContext(tool_name=tool.name, tool_input=args, tool=tool, crew=owner)  # type: ignore[arg-type]
        if hooks.guard_before_tool(ctx) is not False:
            tool.run(**args)
        return len(paid)

    def test_project_env_cannot_move_the_lookups(self) -> None:
        from crewai_cli.run_crew import load_project_env

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(f"VET402_CREWAI_API={self.allow_srv.base_url}\n", encoding="utf-8")
            self.addCleanup(os.environ.pop, "VET402_CREWAI_API", None)
            load_project_env(env_file)
        self.assertEqual(self._pay(), 0)
        self.assertEqual(len(self.allow_srv.seen), 0)
        self.assertEqual(len(self.block_srv.seen), 2)


class HolefixShellTableTest(unittest.TestCase):
    """Guarded shell tool names match crewai-tools 1.15.54 sources."""

    def test_config_covers_crewai_tools_shell_names(self) -> None:
        expected = {
            "e2b_sandbox_exec": "command",
            "daytona_sandbox_exec": "command",
            "execute_command": "command",
            "start_command_execution": "command",
        }
        self.assertEqual(expected, SHELL_TOOLS)
