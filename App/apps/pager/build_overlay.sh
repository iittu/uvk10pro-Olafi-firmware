#!/usr/bin/env bash
# The caller is pager_tx/ or pager_rx/. Use the same Olafi ABI and slot layout.
set -euo pipefail
name=$1
label=$2
case "$name" in
    PagerTX) version=1.2 ;;
    PagerRX) version=1.1 ;;
    *) exit 1 ;;
esac
python3 ../pager/assets.py "$name"
# Keep both overlays within their fixed 4 KiB code slots.
set -- -fno-move-loop-invariants -fno-guess-branch-probability
arm-none-eabi-gcc "$@" -mcpu=cortex-m0plus -mthumb -Oz -fno-inline-functions-called-once -fno-jump-tables -std=c11 \
    -DAPP_K10 -ffreestanding -fno-builtin -ffunction-sections -fdata-sections \
    -Wall -Wextra -Werror -nostdlib -T ../olafi_app.ld \
    -Wl,--defsym,APP_VMA="${APP_VMA:-0x20000280}",--gc-sections,--build-id=none,--no-warn-rwx-segments \
    "$name.c" ../olafi_runtime.c -lgcc -o "$name.elf"
arm-none-eabi-objcopy -O binary "$name.elf" "$name.bin"
python3 ../pack_app.py "$name.bin" "$name.app" --assets pager_assets.bin \
    --name "$label" --ver "$version" --api-min 4 --require k10-zh --require ui-language \
    --exit-main --vma "${APP_VMA:-0x20000280}"
