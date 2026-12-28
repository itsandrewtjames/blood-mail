#!/bin/bash
set -euo pipefail
exec "$(dirname "$0")/package-mac.sh" "${1:?Supply a Blood checkout}" demo
