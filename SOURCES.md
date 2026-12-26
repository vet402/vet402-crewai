# Tools guarded by default

Names and arguments were read in the published packages on 2026-12-26. The payment packages were not run.

| Package | Version | Tool name in the hook | Argument | Source |
| --- | --- | --- | --- | --- |
| `crewai-x402` | 0.2.1 | `x402_payment_request`, or any name you give `X402Tool` | `url`, `method` | `crewai_x402/tool.py`: `X402ToolInput`, `X402Tool` |
| `crewai-call402` | 0.1.6 | every `Call402Tool` created with a `payment_signer` | none; the client's `base_url` plus the tool's `route`, always POST | `crewai_call402/tools.py`: `Call402Tool`; `_client.py`: `Call402Client.call` |
| `crewai-tools` | 1.15.54 | `e2b_sandbox_exec`, `daytona_sandbox_exec` | `command` | `tools/e2b_sandbox_tool/e2b_exec_tool.py`, `tools/daytona_sandbox_tool/daytona_exec_tool.py` |
| `crewai-tools` | 1.15.54 | `e2b_sandbox_python`, `daytona_sandbox_python` | `code` | `e2b_python_tool.py`, `daytona_python_tool.py` in the same folders |
| `crewai-tools` | 1.15.54 | `execute_command`, `start_command_execution` | `command` | `aws/bedrock/code_interpreter/code_interpreter_toolkit.py` |
| `crewai-tools` | 1.15.54 | `execute_code` | `code` | same file |

A tool keeps its guard under a new name: the default name of its class is read too. `e2b_sandbox_python` runs a notebook, so `!command`, `%sx`, `%%bash` and `language="bash"` are read as shell commands.

CrewAI 1.15.54 runs `before_tool_call` hooks in `agents/agent_executor.py`, `utilities/agent_utils.py` and `utilities/tool_utils.py`, and nowhere else. `hooks/dispatch.py` ignores exceptions from a hook and then runs the tool.

Payment CLI names and options come from the vendored `@vet402/guard-core` (version and hash in `CORE_VERSION`).

vet402 API: `GET /api/v1/resolve` and `GET /api/v1/resources/{id}/decision` for a check, `GET /api/v1/find` to find sellers. All three are free and need no key.
