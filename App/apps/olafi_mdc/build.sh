#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export APP_VER=0.3
exec bash ../build_olafi_overlay.sh "olafi_mdc.c" "OlafiMDC" "MDC1200" "mdc"
