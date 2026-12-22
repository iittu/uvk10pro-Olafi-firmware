"""Exercise APRS TX manual and automatic sub-audio via the resident app API."""
from pathlib import Path
import itertools
import struct
import sys

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR
from k10_panel_elf import REGS, RETURN
from olafi_geo import idle_clock, sample_battery, setup


def check(build):
    r, cpu, _, stub, _ = setup(build, ("aprstx",))
    sample_battery(r)
    clock = idle_clock(cpu, (build/"apps/aprstx.app").read_bytes())
    stub("app_ticks_ms", lambda: clock[0])
    r.nor[0xa180:0xa1a4] = (b"\x03\x01TEST01\x003823.12N\x0010454.56W\0"
                             + struct.pack("<BBHI", 6, 1, 60, 14464000))
    cpu.mem_write(0xe000e014, struct.pack("<I", 479999))
    cycle = itertools.count(0, 40000)
    def tick(cpu, access, addr, *args):
        cpu.mem_write(addr, struct.pack("<I", 479999 - next(cycle) % 480000))
    cpu.hook_add(UC_HOOK_MEM_READ, tick, begin=0xe000e018, end=0xe000e018)
    packets = []
    selected = 0x904a
    def start():
        nonlocal tone
        tone = selected
        packets.append([])
    def write(reg, value, *_):
        nonlocal tone
        if reg == 0x51:
            tone = value
        if reg == 0x71:
            packets[-1].append(tone)
    tone = None
    stub("RADIO_SetTxParameters", start)
    r.hook("app_bk_write", write)
    stub("app_tx_tone")
    stub("app_tx_end")
    stub("app_tx_mute")
    # MENU, enable the three-second timer, advance time, then another manual TX.
    keys = iter([10, 19, 3, 19, 10, 19, 13])
    def key():
        k = next(keys)
        if k == 19 and len(packets) == 1:
            clock[0] += 3100
        return k
    stub("key", key)
    cpu.reg_write(REGS[0], 0)
    cpu.reg_write(UC_ARM_REG_SP, 0x20004000 - 768)
    cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
    cpu.emu_start(r.sym["APP_LaunchOverlay"] | 1, RETURN, count=8000000)
    assert cpu.reg_read(UC_ARM_REG_PC) == RETURN and not cpu.reg_read(REGS[0])
    assert [set(p) for p in packets] == [{selected}, {0}, {selected}]
    assert all(len(p) > 50 for p in packets)
    print("APRS TX on ARM: manual TX retains channel tone, timer clears it, next TX restores it")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
