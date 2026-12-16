#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export APP_VER=1.0 APP_ZH=1
exec bash ../build_olafi_overlay.sh aprslog.c APRSLog "APRS Log" none
