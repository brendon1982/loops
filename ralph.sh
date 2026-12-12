#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
python -c "import tree_sitter" 2>/dev/null || { echo "Tree-sitter is required. Run: pip install -r requirements.txt" >&2; exit 1; }
exec python -u -m ralph "$@"
