#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec bash ../pager/build_overlay.sh PagerRX "BB Pager RX"
