# vet402-crewai

Your CrewAI agent stops before it pays an x402 or MPP seller that vet402 marks BLOCK, for example because it took a payment and delivered nothing. vet402 buys from sellers itself and keeps the results. This package reads that record before a payment tool runs. It is free, needs no key, and never touches your wallet.

## Install

You need Python 3.10 to 3.13, CrewAI 1.14.1 or newer, and [Node.js](https://nodejs.org) 20 or newer on your `PATH`. `enable()` raises an error when Node.js is missing.

```bash
pip install git+https://github.com/vet402/vet402-crewai
```

Installing is not enough. Turn the guard on in the program that runs your crew, before `kickoff()`:

```python
import vet402_crewai

vet402_crewai.enable()
```

`vet402_crewai.is_enabled()` returns `True` when the guard is active in that process.

See what vet402 knows about one seller:

```bash
python -c "from vet402_crewai import Vet402CheckTool as T; print(T().run(url='https://api.exa.ai/search', method='POST'))"
```

## What happens to a payment

| vet402 says | A person is at the terminal | Nobody to ask (cron, CI, server) |
| --- | --- | --- |
| ALLOW | runs | runs |
| WARN, only because vet402 has not bought there yet | runs | runs |
| Other WARN, no record, no answer, unreadable URL | asks | stopped |
| BLOCK | stopped | stopped |

An approval covers one URL (without its query) and method, for the same crew, until the program ends. An agent that runs without a crew counts as its own crew. After a yes, vet402 is asked once more, so a seller that turned BLOCK meanwhile is stopped if that answer arrives. If the arguments changed during the check, the payment is stopped too. The reason for a stop goes to the Python log. If the check itself fails, the payment is stopped.

To ask somewhere other than the terminal, pass `enable(can_answer=my_function)`. It gets the question and CrewAI's hook context. One function serves every crew in the program, so use `context.crew` to reach the right person. It can be called from several threads at once. Only `True` pays, and an `async` function never does.

## What is checked

- `X402Tool` from `crewai-x402`, and `crewai-call402` tools that have a payment signer
- Payment commands such as `tempo request`, `link-cli mpp pay`, or `npx mppx` in the E2B, Daytona and Bedrock shell and Python tools of `crewai-tools`. Inside Python code such as `os.system(...)`, their URL counts as unreadable

These tools stay guarded when you rename them. Add any other payment tool, MCP tools included, with its name and the argument that holds the URL. The HTTP method comes from the tool's `method` argument, or GET when it has none. The tool's `args_schema` runs again for the check, so its validators must accept the same input repeatedly:

```python
vet402_crewai.enable(
    payment_tools={"pay_x402": "url"},
    shell_tools={"my_shell": "command"},
)
```

## Tools for your agent

`Vet402CheckTool()` looks up one seller. `Vet402FindSellersTool()` finds sellers that delivered to vet402 in the last 30 days, for example for "weather".

## Data sent

A check sends the URL without user name, query or fragment, and the HTTP method. The find tool sends its search words. The User-Agent is `vet402-crewai/<version>`. Answers are kept in memory for five minutes, so a new BLOCK can take that long to arrive.

## Settings

| Variable | Use |
| --- | --- |
| `VET402_CREWAI_API_KEY` | Free key from https://vet402.com/signup, for when the daily limit without a key stops your payments |
| `VET402_CREWAI_TIMEOUT_MS` | Time per request, 1 to 10000 (default 6000) |
| `VET402_CREWAI_NODE` | Path to Node.js |

## Limits

These payments are **not** checked:

- Payment tools from other packages, until you add them.
- Tools that run outside a CrewAI agent: `tool.run()` in your code or a Flow step, `LLM.call()` with functions, and agents run through the LangGraph or OpenAI Agents adapters.
- Script files that pay, code that pays through an x402 library, and `curl` with a payment header.

The check runs before the tool and holds up async crews while it waits. A hook registered after `enable()` can still change the URL.

`crewai run` loads your project's `.env`, over what you set in the shell. An agent that can write that file can turn this check off, for example with `VET402_CREWAI_NODE`, just as it could by editing your code. Keep both out of its reach.

## Changes (0.1.2)

- The `VET402_CREWAI_API` setting is gone. In 0.1.1, a line in the project's `.env` could send lookups to a server that calls every seller fine.

## Changes (0.1.1)

- Shell guards now spot Stripe Link payment commands such as `link-cli mpp pay` and `link-cli ucp checkout complete`, including common `npx` and `pnpm` forms.
- Payments inside `package.json` scripts or your own wrapper scripts are still not seen.
- Bundled `@vet402/guard-core` is updated (see `CORE_VERSION`).

MIT license. Includes `@vet402/guard-core` (see `CORE_VERSION`). Tested with CrewAI 1.14.1 and 1.15.54.
