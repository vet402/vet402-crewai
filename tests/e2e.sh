#!/bin/sh
# Real CrewAI, stand-in model and vet402. PYTHON is a Python that has crewai installed.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST="$ROOT/../.host/.venv/bin/python"
[ -x "$HOST" ] || HOST=python3
PYTHON="${PYTHON:-$HOST}"
D="$(mktemp -d "${TMPDIR:-/tmp}/vet402-crewai-e2e.XXXXXX")"
trap 'rm -rf "$D"' EXIT
trap 'exit 130' INT TERM HUP
HOME="$D" PYTHONPATH="$ROOT" "$PYTHON" "$ROOT/tests/e2e_run.py"
