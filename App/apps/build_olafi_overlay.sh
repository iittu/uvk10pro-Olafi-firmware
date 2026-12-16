#!/usr/bin/env bash
# Invoked from the application directory by the application build script.
set -euo pipefail
source_name=$1
output_name=$2
app_name=$3
shortcut=$4
vma=${APP_VMA:-0x20000280}
options=()
if [[ ${APP_USB:-} == 1 ]]; then options+=(--require serial); fi
if [[ "$shortcut" != none ]]; then
    options+=(--shortcut "$shortcut")
fi
if [[ $# -gt 4 ]]; then
    options+=(--assets "$5")
fi
flags=()
if [[ ${APP_ZH:-} == 1 ]]; then flags+=(-fexec-charset=GB2312); fi
arm-none-eabi-gcc ${flags[@]+"${flags[@]}"} -mcpu=cortex-m0plus -mthumb -Oz -Wall -Wextra -Werror -std=c11 \
    -DAPP_K10 -ffreestanding -fno-builtin -ffunction-sections -fdata-sections \
    -nostdlib -T ../olafi_app.ld -Wl,--defsym,APP_VMA="$vma",--gc-sections,--build-id=none,--no-warn-rwx-segments \
    "$source_name" ../olafi_runtime.c -lgcc -o "$output_name.elf"
arm-none-eabi-objcopy -O binary "$output_name.elf" "$output_name.bin"
python3 ../pack_app.py "$output_name.bin" "$output_name.app" \
    --name "$app_name" --ver "${APP_VER:-0.2}" --vma "$vma" --api-min 4 --exit-main ${options[@]+"${options[@]}"}
