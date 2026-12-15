#!/usr/bin/env bash
# Mirality Core dev helper (run inside WSL2 Ubuntu).
#   ./run.sh serve   start the backend (default)
#   ./run.sh test    run the test suite
#   ./run.sh sync    install/update dependencies
# The virtualenv lives on the Linux filesystem: a venv on /mnt/c is ~10x slower.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/mirality-core}"
export PYTHONPYCACHEPREFIX="${PYTHONPYCACHEPREFIX:-$HOME/.cache/mirality-core/pycache}"

case "${1:-serve}" in
  serve) exec uv run --no-dev python -m app ;;
  test) shift; exec uv run pytest "$@" ;;
  sync) exec uv sync ;;
  *) echo "usage: $0 [serve|test|sync]" >&2; exit 2 ;;
esac
