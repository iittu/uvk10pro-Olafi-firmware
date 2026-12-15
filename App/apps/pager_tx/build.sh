#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec bash ../pager/build_overlay.sh PagerTX "Pager TX"
