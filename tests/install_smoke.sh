#!/bin/sh
# Build the wheel and the sdist, check their contents, install the wheel in a new environment and run
# the e2e there. Needs uv. CREWAI_SPEC picks another CrewAI, for example "crewai==1.14.1".
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
D="$(mktemp -d "${TMPDIR:-/tmp}/vet402-crewai-e2e.XXXXXX")"
trap 'rm -rf "$D"' EXIT
trap 'exit 130' INT TERM HUP
export UV_CACHE_DIR="${UV_CACHE_DIR:-$D/uv}"
export HOME="$D/home"
mkdir -p "$HOME" "$D/src"
(cd "$ROOT" && cp -R README.md LICENSE pyproject.toml vet402_crewai "$D/src/")
uv build -q --out-dir "$D/dist" "$D/src"
tar -tzf "$D"/dist/*.tar.gz | sed 's/^/sdist /' > "$D/files"
python3 -m zipfile -l "$D"/dist/*.whl | awk 'NR > 1 { print "wheel " $1 }' >> "$D/files"
for needed in "wheel vet402_crewai/_guard/bridge_cli.mjs" "wheel vet402_crewai/_guard/package.json" "wheel vet402_crewai/_guard/vendor/guard-core/index.js" "wheel vet402_crewai/_guard/vendor/guard-core/shell.js"; do
  grep -qx "$needed" "$D/files" || { echo "missing: $needed"; exit 1; }
done
if grep -E 'tests/|/cjs/|\.d\.ts$|__pycache__|\.sqlite|\.pem$|\.env$' "$D/files"; then echo "unwanted files"; exit 1; fi
uv venv -q --python "${PYTHON_VERSION:-3.12}" "$D/venv"
uv pip install -q --python "$D/venv/bin/python" "$D"/dist/*.whl "${CREWAI_SPEC:-crewai}" "mcp<2"
unset PYTHONPATH
cd "$D"
echo '{ "type": "commonjs" }' > package.json  # what "npm init" writes; the environment sits below it
"$D/venv/bin/python" "$ROOT/tests/e2e_run.py"
"$D/venv/bin/python" -c "import crewai; print('install_smoke_ok crewai', crewai.__version__)"
