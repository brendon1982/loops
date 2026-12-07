#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
exec python ralph_feeder.py "$@"
