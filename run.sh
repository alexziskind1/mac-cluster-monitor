#!/usr/bin/env bash
# Start the Mac Studio Cluster Monitor dashboard.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -m server "$@"
