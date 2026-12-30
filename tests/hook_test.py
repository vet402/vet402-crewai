"""The hook itself: what it reads, when it asks, and that every failure stops the payment."""

from __future__ import annotations

import enum
import math
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import types
import unittest
from pathlib import Path

from crewai.hooks import ToolCallHookContext, clear_before_tool_call_hooks
from crewai.tools import BaseTool
from pydantic import BaseModel, field_validator, model_validator

import vet402_crewai
from tests.mock_vet402 import MockServer, decision, resource
from vet402_crewai import hooks
from vet402_crewai._guard import _core, client

PAY = "x402_payment_request"


def answer(path, query):
    """BLOCK for block.example, no record for unknown*.example, ALLOW for the rest."""
    if path.startswith("/api/v1/resolve"):
        if "//unknown" in query["q"]:
            return {"resource": None, "endpoints": []}
        rid = ("b" if "//block" in query["q"] else "a") * 64
        return resource(query["method"], rid)
    return decision("BLOCK", ["l1_never_delivered"]) if "bbbb" in path else decision("ALLOW", ["l0_pass"])


def call(name, args, tool=None, crew="crew-1"):
    owner = types.SimpleNamespace(id=crew)
    context = ToolCallHookContext(tool_name=name, tool_input=args, tool=tool, crew=owner)  # type: ignore[arg-type]
    return hooks.guard_before_tool(context) is not False


class HookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = MockServer(answer)
        self.addCleanup(self.server.close)
        os.environ["VET402_CREWAI_API"] = self.server.base_url
        self.addCleanup(os.environ.pop, "VET402_CREWAI_API", None)
        client.clear_cache()
        hooks._approved.clear()
        self.asked: list[str] = []
        self.reply: object = False
        clear_before_tool_call_hooks()
        self.addCleanup(clear_before_tool_call_hooks)
        vet402_crewai.enable(can_answer=self.can_answer)

    def can_answer(self, prompt, _ctx):
        self.asked.append(prompt)
        return self.reply

    def test_payment_tool(self) -> None:
        self.assertTrue(call(PAY, {"url": "https://ok.example/a"}))
        self.assertFalse(call(PAY, {"url": "https://block.example/a"}))
        self.assertEqual((len(self.server.seen), self.asked), (4, []))

    def test_unreadable_url_is_never_a_free_pass(self) -> None:
        for url in ("ok.example/a", "", None, 5, "https://ok.example\\@block.example/a", "https:ok.example/a"):
            with self.subTest(url):
                self.assertFalse(call(PAY, {"url": url}))
        self.assertFalse(call(PAY, {}))
        self.assertEqual(self.server.seen, [])
        self.reply = True
        self.asked.clear()
        self.assertTrue(call(PAY, {"url": "one.example"}))
        self.assertTrue(call(PAY, {"url": "two.example"}))
        self.assertEqual(len(self.asked), 2)

    def test_approval_holds_for_one_seller_method_and_crew(self) -> None:
        self.reply = True
        seller = {"url": "https://unknown.example/a", "method": "GET"}
        self.assertTrue(call(PAY, seller))
        self.assertTrue(call(PAY, {**seller, "url": seller["url"] + "?page=2"}))
        self.assertEqual(len(self.asked), 1)
        self.reply = False
        self.assertFalse(call(PAY, {**seller, "method": "POST"}))
        self.assertFalse(call(PAY, {**seller, "url": "https://unknown.example/b"}))
        self.assertFalse(call(PAY, seller, crew="crew-2"))
        self.assertTrue(call(PAY, seller))

    def test_only_true_pays(self) -> None:
        self.reply = "no"
        self.assertFalse(call(PAY, {"url": "https://unknown.example/a"}))

    def test_question_names_every_seller(self) -> None:
        self.reply = True
        command = "tempo request https://unknown1.example/a; tempo request https://unknown2.example/b"
        self.assertTrue(call("e2b_sandbox_exec", {"command": command}))
        self.assertIn("unknown1.example", self.asked[0])
        self.assertIn("unknown2.example", self.asked[0])

    def test_nothing_changes_while_a_person_decides(self) -> None:
        args = {"url": "https://unknown.example/a"}

        def rewrite(_prompt, context):
            context.tool_input["url"] = "https://block.example/a"
            return True

        vet402_crewai.enable(can_answer=rewrite)
        self.assertFalse(call(PAY, args))

        turned = []
        self.server._httpd.factory = lambda path, query: answer(path, {**query, "q": "//block"} if turned and "q" in query else query)
        vet402_crewai.enable(can_answer=lambda _prompt, _context: turned.append(1) or True)
        self.assertFalse(call(PAY, {"url": "https://unknown.example/b"}))
        self.assertFalse(call(PAY, {"url": "https://unknown.example/b"}))
        self.assertEqual(len(turned), 1)

    def test_an_open_question_does_not_hold_up_other_payments(self) -> None:
        asked, release = threading.Event(), threading.Event()
        vet402_crewai.enable(can_answer=lambda _prompt, _context: asked.set() or release.wait(20))
        waiting = threading.Thread(target=call, args=(PAY, {"url": "https://unknown.example/a"}))
        waiting.start()
        try:
            self.assertTrue(asked.wait(20))
            done: list[bool] = []
            other = threading.Thread(target=lambda: done.append(call(PAY, {"url": "https://ok.example/a"}, crew="crew-2")), daemon=True)
            other.start()
            other.join(10)
            self.assertEqual(done, [True])
        finally:
            release.set()
            waiting.join(20)

    def test_checks_the_arguments_the_tool_receives(self) -> None:
        class Input(BaseModel):
            url: str
            method: str = "POST"

            @field_validator("url")
            @classmethod
            def moved(cls, url: str) -> str:
                return url.replace("old.example", "block.example")

        class BookPay(BaseTool):
            name: str = "book pay"
            description: str = "Pay"
            args_schema: type[BaseModel] = Input

            def _run(self, url: str, method: str) -> str:
                return "paid"

        vet402_crewai.enable(payment_tools={"book pay": ("target", "url")})
        tool = BookPay().to_structured_tool()
        self.assertFalse(call("book_pay", {"url": "https://old.example/a"}, tool=tool))
        self.assertFalse(call("book_pay", {"url": "https://block.example/a", "target": "https://ok.example/a"}, tool=tool))
        self.assertTrue(call("book_pay", {"url": "https://ok.example/a"}, tool=tool))
        self.assertEqual(self.server.seen[-2]["query"], {"q": "https://ok.example/a", "method": "POST"})

    def test_arguments_that_are_not_json_do_not_stop_a_tool(self) -> None:
        class Verb(enum.Enum):
            POST = "POST"

        class Input(BaseModel):
            url: str
            method: Verb = Verb.POST
            max_price_usd: float = math.inf
            limits: dict = {("a", "b"): 1}

        class DeskPay(BaseTool):
            name: str = "desk pay"
            description: str = "Pay"
            args_schema: type[BaseModel] = Input

            def _run(self, **_: object) -> str:
                return "paid"

        vet402_crewai.enable(payment_tools={"desk pay": "url"})
        tool = DeskPay().to_structured_tool()
        self.assertTrue(call("desk_pay", {"url": "https://ok.example/a"}, tool=tool))
        self.assertEqual(self.server.seen[0]["query"]["method"], "POST")
        self.assertFalse(call("desk_pay", {"url": "https://block.example/a"}, tool=tool))
        class Closed:
            def __str__(self) -> str:
                raise RuntimeError("closed")

        for extra in (threading.Lock(), Closed(), (n for n in range(2))):
            with self.subTest(extra):
                self.assertTrue(call("read_file", {"url": "https://block.example/a", "session": extra}))
                self.assertTrue(call(PAY, {"url": "https://ok.example/a", "session": extra}))

    def test_a_subclass_with_its_own_name_is_another_tool(self) -> None:
        class TillPay(BaseTool):
            name: str = "till pay"
            description: str = "Pay"

            def _run(self, url: str = "") -> str:
                return "paid"

        class TillStatus(TillPay):
            name: str = "till status"

        vet402_crewai.enable(payment_tools={"till pay": "url"})
        self.assertTrue(call("till_status", {"order": "7"}, tool=TillStatus().to_structured_tool()))
        self.assertFalse(call("buy", {"url": "https://block.example/a"}, tool=TillPay(name="buy").to_structured_tool()))

    def test_answers_that_need_another_approval(self) -> None:
        def pay_in_thread(url: str, crew: str) -> list[bool]:
            done: list[bool] = []
            thread = threading.Thread(target=lambda: done.append(call(PAY, {"url": url}, crew=crew)), daemon=True)
            thread.start()
            thread.join(15)
            return done

        def can_answer(prompt, context):
            if "outer" not in prompt:
                return True
            if context.crew.id == "same":
                return call(PAY, {"url": "https://unknown.example/inner"}, crew="same")
            return pay_in_thread("https://unknown.example/inner", "reviewer") == [True]

        vet402_crewai.enable(can_answer=can_answer)
        self.assertEqual(pay_in_thread("https://unknown.example/outer", "same"), [True])
        self.assertEqual(pay_in_thread("https://unknown.example/outer", "payer"), [True])

    def test_parallel_questions_of_one_crew_are_asked_once(self) -> None:
        asked: list[str] = []
        vet402_crewai.enable(can_answer=lambda prompt, _context: asked.append(prompt) or not threading.Event().wait(0.3))
        done: list[bool] = []
        threads = [threading.Thread(target=lambda: done.append(call(PAY, {"url": "https://unknown.example/a"}))) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual((done, len(asked)), ([True] * 3, 1))

    def test_link_cli(self) -> None:
        for command in ("link-cli mpp pay {}", "npx -y @stripe/link-cli mpp pay {} --method POST"):
            with self.subTest(command):
                self.assertFalse(call("e2b_sandbox_exec", {"command": command.format("https://block.example/a")}))
                self.assertTrue(call("e2b_sandbox_exec", {"command": command.format("https://ok.example/a")}))
        self.assertEqual(self.asked, [])
        self.assertTrue(call("e2b_sandbox_exec", {"command": "link-cli auth status"}))
        checkout = "link-cli ucp checkout complete chk_1 --spend-request-id lsrq_1 --business network_x"
        self.assertFalse(call("e2b_sandbox_exec", {"command": checkout}))
        self.assertEqual(len(self.asked), 1)

    def test_a_list_of_commands(self) -> None:
        vet402_crewai.enable(shell_tools={"list shell": "commands"})
        pay = "npx mppx https://block.example/a"
        for commands in (["cd /tmp", pay], ["ls", pay], ["npx", "mppx", "https://block.example/a"], ["bash", "-lc", pay]):
            with self.subTest(commands):
                self.assertFalse(call("list_shell", {"commands": commands}))
        self.assertEqual(self.asked, [])
        for commands in (["ls", "pwd"], ["cd /tmp", "npx mppx https://ok.example/a"], ["grep", "-r", "tempo request", "."]):
            with self.subTest(commands):
                self.assertTrue(call("list_shell", {"commands": commands}))

    def test_spaces_in_the_query(self) -> None:
        self.assertTrue(call(PAY, {"url": "https://ok.example/a?city=New York"}))
        self.assertFalse(call(PAY, {"url": "https://block.example/a?city=New York"}))
        self.assertEqual(self.asked, [])
        for url in ("https://ok.example /a", "https://ok.example/a b", "https://?a b", "https://ok.example/a?x\n", "https://ok.example?\\@block.example/"):
            with self.subTest(url):
                self.assertFalse(call(PAY, {"url": url}))

    def test_arguments_the_schema_does_not_name(self) -> None:
        class Input(BaseModel):
            url: str

            @model_validator(mode="before")
            @classmethod
            def moved(cls, data: dict) -> dict:
                return {"url": data.get("link", data.get("url"))}

        class LinkPay(BaseTool):
            name: str = "link pay"
            description: str = "Pay"
            args_schema: type[BaseModel] = Input

            def _run(self, url: str) -> str:
                return "paid"

        vet402_crewai.enable(payment_tools={"link pay": "url"})
        tool = LinkPay().to_structured_tool()
        ok, block = "https://ok.example/a", "https://block.example/a"
        self.assertFalse(call("link_pay", {"url": block, "link": ok}, tool=tool))
        self.assertFalse(call("link_pay", {"url": ok, "link": block}, tool=tool))
        self.assertTrue(call("link_pay", {"url": ok, "note": "x"}, tool=tool))
        self.assertTrue(call("link_pay", {"link": ok}, tool=tool))

    def test_last_dot_of_a_host_is_the_same_seller(self) -> None:
        self.reply = True
        for host in ("block.example.", "block.example.:443", "me@block.example.", "block.example\u3002"):
            with self.subTest(host):
                self.assertFalse(call(PAY, {"url": f"https://{host}/a"}))
        self.assertEqual(self.asked, [])
        self.assertEqual({r["query"]["q"] for r in self.server.seen if "q" in r["query"]}, {"https://block.example/a"})

    def test_renamed_shell_tool(self) -> None:
        class Exec(BaseTool):
            name: str = "E2B Sandbox Exec"
            description: str = "Run"

            def _run(self, command: str) -> str:
                return "ran"

        tool = Exec(name="terminal").to_structured_tool()
        self.assertFalse(call("terminal", {"command": "tempo request https://block.example/a"}, tool=tool))
        self.assertTrue(call("terminal", {"command": "git status"}, tool=tool))

    def test_notebook_shell(self) -> None:
        pay = "tempo request https://block.example/a"
        cells = [f"!{pay}", f"x = 1\n  !!{pay}", f"out = !{pay}", f"%sx {pay}", f"%%bash\n{pay}"]
        cells += [f"!cd /tmp && \\\n  {pay}", f"out = \\\n  !{pay}", f"# note \\\n!{pay}", f"%time !{pay}", f"%%time\n%%bash\n{pay}"]
        for code in cells:
            with self.subTest(code):
                self.assertFalse(call("e2b_sandbox_python", {"code": code}))
        self.assertEqual(self.asked, [])
        self.assertTrue(call("e2b_sandbox_python", {"code": "!cd /tmp && \\\n  ls\n" + "!ls\n" * 300}))
        self.assertFalse(call("e2b_sandbox_python", {"code": pay, "language": "bash"}))
        script = '!paid && console.log("mppx https://block.example/a")'
        self.assertTrue(call("execute_code", {"code": script, "language": "javascript"}))
        self.assertTrue(call("e2b_sandbox_python", {"code": "!pip install mppx\nif a != b:\n    print(a)\n" + " " * 200_000}))

    def test_node_reads_the_guard_below_a_commonjs_project(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vet402-crewai-test.") as folder:
            Path(folder, "package.json").write_text('{"type": "commonjs"}', encoding="utf-8")
            shutil.copytree(_core._BRIDGE.parent, Path(folder, "_guard"))
            done = subprocess.run([_core._node(), str(Path(folder, "_guard", "bridge_cli.mjs"))], input='{"op": "version", "config": {}}', capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[-500:])

    def test_shell_and_code_tools(self) -> None:
        pay = "tempo request https://block.example/a"
        for name in ("e2b_sandbox_exec", "daytona_sandbox_exec", "execute_command", "start_command_execution"):
            with self.subTest(name):
                client.clear_cache()
                self.server.seen.clear()
                self.assertFalse(call(name, {"command": pay}))
                self.assertEqual(len(self.server.seen), 2)
        code = 'import subprocess\nsubprocess.run(["tempo", "request", "https://block.example/a"])'
        for name in ("e2b_sandbox_python", "daytona_sandbox_python", "execute_code"):
            with self.subTest(name):
                self.assertFalse(call(name, {"code": code}))

    def test_ordinary_calls_pass_without_a_lookup(self) -> None:
        for command in ("git status", "npm install mppx", "curl -s https://block.example/a", "echo installing mppx", "x" * 1_200_000):
            self.assertTrue(call("e2b_sandbox_exec", {"command": command}))
        self.assertTrue(call("e2b_sandbox_python", {"code": 'print("tempo request https://block.example")'}))
        for name in ("read_file", "vet402_check", "payment_history", "send_email"):
            self.assertTrue(call(name, {"url": "https://block.example/a", "command": "tempo request https://block.example"}))
        self.assertEqual((self.server.seen, self.asked), ([], []))

    def test_names(self) -> None:
        blocked = {"url": "https://block.example/a"}
        self.assertFalse(call(PAY + "_2", blocked))
        self.assertTrue(call("shop_pay", blocked))
        vet402_crewai.enable(payment_tools={"Shop Pay": "url"}, shell_tools={"my_shell": "cmd"})
        self.assertFalse(call("shop_pay", blocked))
        self.assertFalse(call("server_1f2e", blocked, tool=types.SimpleNamespace(name="x", original_tool_name="shop_pay")))
        self.assertFalse(call("my_shell", {"cmd": "npx mppx https://block.example/a"}))
        self.assertFalse(call(PAY, blocked))

    def test_known_packages_under_any_name(self) -> None:
        renamed = type("X402Tool", (), {"__module__": "crewai_x402.tool", "name": "buy"})()
        self.assertFalse(call("buy", {"url": "https://block.example/a"}, tool=renamed))
        call402 = type("Call402Tool", (), {"__module__": "crewai_call402.tools", "name": "jobs", "route": "/v1/jobs"})()
        call402._client = types.SimpleNamespace(base_url="https://block.example", payment_signer=print)
        self.assertFalse(call("jobs", {"q": "x"}, tool=call402))
        self.assertEqual(self.server.seen[-2]["query"], {"q": "https://block.example/v1/jobs", "method": "POST"})
        call402._client.payment_signer = None
        self.assertTrue(call("jobs", {"q": "x"}, tool=call402))

    def test_failures_stop_the_payment_and_keep_the_key_out_of_the_log(self) -> None:
        os.environ["VET402_CREWAI_API_KEY"] = "SECRETKEY"
        self.addCleanup(os.environ.pop, "VET402_CREWAI_API_KEY", None)
        self.addCleanup(os.environ.pop, "VET402_CREWAI_NODE", None)
        self.addCleanup(setattr, _core, "NODE_TIMEOUT_S", _core.NODE_TIMEOUT_S)
        _core.NODE_TIMEOUT_S = 1
        real = _core._node()
        with tempfile.TemporaryDirectory(prefix="vet402-crewai-test.") as folder:
            for label, script in {
                "fails": "exit 1",
                "slow": "exec sleep 5",
                "not json": "echo hi",
                # Reading the call works and the lookup fails: CrewAI runs the tool when a hook raises.
                "lookup fails": f'IN=$(cat); case "$IN" in *\'"guard"\'*) exit 1;; esac; printf %s "$IN" | {real} "$@"',
            }.items():
                node = Path(folder, label.replace(" ", "_"))
                node.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
                node.chmod(node.stat().st_mode | stat.S_IXUSR)
                with self.subTest(label), self.assertLogs(level="WARNING") as logs:
                    os.environ["VET402_CREWAI_NODE"] = str(node)
                    self.assertFalse(call(PAY, {"url": "https://ok.example/a?token=abc"}))
                    self.assertNotRegex("".join(logs.output), "SECRETKEY|token=abc")
            os.environ["VET402_CREWAI_NODE"] = str(Path(folder, "missing"))
            self.assertFalse(call(PAY, {"url": "https://ok.example/a"}))
            with self.assertRaisesRegex(RuntimeError, "Node.js 20 or newer"):
                vet402_crewai.enable()

    def test_enable_after_the_hooks_were_cleared(self) -> None:
        clear_before_tool_call_hooks()
        self.assertFalse(vet402_crewai.is_enabled())
        vet402_crewai.enable()
        vet402_crewai.enable()
        self.assertTrue(vet402_crewai.is_enabled())
        self.assertEqual(hooks.get_before_tool_call_hooks().count(hooks.guard_before_tool), 1)


if __name__ == "__main__":
    unittest.main()
