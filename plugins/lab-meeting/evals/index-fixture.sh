#!/usr/bin/env bash
# Best-effort local indexing, with the same pin/runtime as both MCP frontends.
set -euo pipefail
launcher="$(cd "$(dirname "${BASH_SOURCE[0]}")/../scripts" && pwd)/code-graph.py"
repo_root="$(git rev-parse --show-toplevel)"
if ! index_output="$(python3 "$launcher" cli index_repository --repo-path "$repo_root" 2>&1)"; then
  echo "scaffold: shared graph launcher could not index fixture; graph will be unavailable:" >&2
  echo "$index_output" >&2
fi
