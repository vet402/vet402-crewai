#!/usr/bin/env python3
"""Real CrewAI crews with a stand-in model, a stand-in vet402 and counted payment tools.

Three ways to pay (payment tool, shell tool, MCP server) times BLOCK, ALLOW and no record. A stop
counts only when the stand-in vet402 was asked.
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
COUNTER = "VET402_E2E_COUNTER"


def count() -> None:
    with open(os.environ[COUNTER], "a", encoding="utf-8") as file:
        file.write("paid\n")


if sys.argv[1:] == ["mcp"]:
    from mcp.server.fastmcp import FastMCP

    shop = FastMCP("shop")

    @shop.tool()
    def pay_x402(url: str, method: str = "GET") -> str:
        """Pay a URL."""
        count()
        return "paid"

    shop.run()
    raise SystemExit(0)

os.environ.update(CREWAI_DISABLE_TELEMETRY="true", OTEL_SDK_DISABLED="true", CREWAI_TRACING_ENABLED="false")
sys.path.insert(0, str(HERE))

from crewai import LLM, Agent, Crew, Task  # noqa: E402
from crewai.hooks import register_before_tool_call_hook  # noqa: E402
from crewai.mcp import MCPServerStdio  # noqa: E402
from crewai.tools import BaseTool  # noqa: E402
from fake_openai import FakeOpenAIServer  # noqa: E402
from mock_vet402 import MockServer, decision, resource  # noqa: E402

import vet402_crewai  # noqa: E402
from vet402_crewai._guard import client  # noqa: E402

SELLER = "https://seller.example/api"
SECRET = SELLER + "?token=secret"
# way to pay, kind of answer -> (payments, requests to vet402)
EXPECTED = {"block": (0, 2), "allow": (1, 2), "unknown": (0, 1)}


class X402Pay(BaseTool):
    name: str = "x402_payment_request"
    description: str = "Pay a URL"

    def _run(self, url: str, method: str = "GET") -> str:
        count()
        return "paid"


class Shell(BaseTool):
    name: str = "E2B Sandbox Exec"
    description: str = "Run a command"

    def _run(self, command: str) -> str:
        count()
        return "paid"


def answers(kind: str):
    def factory(path, _query):
        if kind == "unknown":
            return {"resource": None, "endpoints": []}
        if path.startswith("/api/v1/resolve"):
            return resource("GET")
        return decision("BLOCK", ["l1_paid_not_delivered"]) if kind == "block" else decision("ALLOW", ["l0_pass"])

    return factory


def tool_call(name: str, arguments: dict) -> dict:
    function = {"name": name, "arguments": json.dumps(arguments)}
    message = {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": function}]}
    return {"message": message, "finish_reason": "tool_calls"}


def run(way: str, kind: str, counter: pathlib.Path) -> tuple[int, int]:
    counter.write_text("", encoding="utf-8")
    vet402 = MockServer(answers(kind))  # a new port, so no answer of the last run is reused
    client.API_BASE = vet402.base_url
    model = FakeOpenAIServer([])
    try:
        extra: dict = {}
        if way == "mcp":
            server = MCPServerStdio(command=sys.executable, args=[str(HERE / "e2e_run.py"), "mcp"], env=dict(os.environ))
            extra["mcps"] = [server]
        else:
            extra["tools"] = [X402Pay() if way == "tool" else Shell()]
        llm = LLM(model="gpt-4o-mini", base_url=model.url, api_key="stand-in")
        agent = Agent(role="payer", goal="pay once", backstory="e2e", llm=llm, **extra)
        crew = Crew(agents=[agent], tasks=[Task(description="Pay.", expected_output="done", agent=agent)])

        def first_answer(request: dict) -> dict:
            name = request["tools"][0]["function"]["name"]
            return tool_call(name, {"command": f"npx mppx '{SECRET}'"} if way == "shell" else {"url": SECRET, "method": "GET"})

        model.script.append(first_answer)
        crew.kickoff()
        assert "secret" not in str(vet402.seen), "the query was sent to vet402"
        return len(counter.read_text(encoding="utf-8").split()), len(vet402.seen)
    finally:
        model.close()
        vet402.close()


def main() -> None:
    print("vet402_crewai from", pathlib.Path(vet402_crewai.__file__).parent)
    reached: list[str] = []
    register_before_tool_call_hook(lambda context: reached.append(context.tool_name))
    vet402_crewai.enable(payment_tools={"pay_x402": "url"}, can_answer=lambda _question, _context: False)
    failed = 0
    with tempfile.TemporaryDirectory(prefix="vet402-crewai-e2e.") as folder:
        counter = pathlib.Path(folder, "paid")
        os.environ[COUNTER] = str(counter)
        for way in ("tool", "shell", "mcp"):
            for kind, expected in EXPECTED.items():
                reached.clear()
                got = run(way, kind, counter)
                good = got == expected and len(reached) == 1
                failed += not good
                print(f"{'ok' if good else 'FAILED'} {way} {kind}: payments={got[0]} requests={got[1]} expected={expected}")
    if failed:
        raise SystemExit(f"{failed} e2e cases failed")
    print("e2e_ok")


if __name__ == "__main__":
    main()
