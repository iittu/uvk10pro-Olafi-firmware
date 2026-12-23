"""Run a KISS host frame through the real ARM overlay, RF path and LCD."""
from pathlib import Path
import itertools
import struct
import sys

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR
from k10_panel_elf import REGS, RETURN, layout
from olafi_geo import setup, sample_battery
from olafi_lcd import png


def check(build, rx, tx, ctcss):
    r, cpu, word, stub, _ = setup(build, ("kisstnc",), radio=True)
    sample_battery(r)
    cpu.mem_map(0x48000000, 0x3000)
    cpu.mem_write(0x40013008, b"\x03")
    cpu.mem_write(0xe000e014, struct.pack("<I", 479999))
    cycle = itertools.count(0, 5000)

    def tick(cpu, access, addr, *args):
        cpu.mem_write(addr, struct.pack("<I", 479999 - next(cycle) % 480000))
    cpu.hook_add(UC_HOOK_MEM_READ, tick, begin=0xe000e018, end=0xe000e018)
    stub("SYSTICK_DelayUs")
    stub("app_rand32")
    stub("app_serial_ctl", lambda: 3)
    regs, tones, lines, frames = {}, [], [], []
    def write(a, v, *_):
        regs[a] = v
        if a == 0x71:
            tones.append((freq(), regs.get(0x51, 0), regs.get(7, 0)))
    def freq():
        return regs.get(0x38, 0) | (regs.get(0x39, 0) << 16)
    r.hook("BK4819_WriteRegister", write)
    r.hook("BK4819_ReadRegister", lambda a, *_: cpu.reg_write(REGS[0], regs.get(a, 0)))

    # Let one receiver slot elapse before submitting the host data.
    host = bytearray(b"\xc0\x00" + bytes(x << 1 for x in b"APZK10") + b"\x60"
                     + bytes(x << 1 for x in b"N0CALL") + b"\x61\x03\xf0>TEST\xc0")
    keys = iter([19, 19, 13])
    def serial(port, dest, limit, _):
        n = min(len(host), limit) if frames else 0
        if n:
            cpu.mem_write(dest, bytes(host[:n]))
            del host[:n]
        cpu.reg_write(REGS[0], n)
    r.hook("app_serial_read", serial)
    stub("key", lambda: next(keys))
    def observe(name, fn):
        a = r.sym[name] & ~1
        cpu.hook_add(UC_HOOK_CODE, fn, begin=a, end=a)
    def line(cpu, *_):
        if cpu.reg_read(REGS[3]) == 4:
            lines.append(bytes(cpu.mem_read(cpu.reg_read(REGS[0]), 20)).split(b"\0")[0])
    observe("UI_PrintStringSmallNormal", line)
    observe("ST7565_BlitFullScreen", lambda *_: frames.append(r.frame()))

    vfo = word(r.sym["gTxVfo"])
    r.call("RADIO_InitInfo", vfo, 1000, rx)
    channel, kind, code = layout(build, ["offsetof(VFO_Info_t, freq_config_TX)",
                                         "offsetof(FREQ_Config_t, CodeType)",
                                         "offsetof(FREQ_Config_t, Code)"])
    cpu.mem_write(vfo+channel, struct.pack("<I", tx))
    cpu.mem_write(vfo+channel+kind, bytes([int(ctcss is not None)]))
    cpu.mem_write(vfo+channel+code, bytes([ctcss or 0]))
    cpu.reg_write(REGS[0], 0)
    cpu.reg_write(UC_ARM_REG_SP, 0x20004000-768)
    cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
    cpu.emu_start(r.sym["APP_LaunchOverlay"] | 1, RETURN, count=10000000)
    assert cpu.reg_read(UC_ARM_REG_PC) == RETURN and not cpu.reg_read(REGS[0])
    print("KISS", rx, tx, ctcss, "RF", set(tones), "LCD", lines, len(frames), "restore", freq())
    assert len(tones) > 50 and {f for f, _, _ in tones} == {tx}
    assert all(bool(mode & 0x8000) == (ctcss is not None) for _, mode, _ in tones)
    assert not host and freq() == rx
    if ctcss is not None:
        # 82.5 Hz and 107.2 Hz, respectively, in the BK4819 control word.
        assert {w for _, _, w in tones} == {{6: 1704, 14: 2214}[ctcss]}
    def label(direction, f):
        return f"{direction} {f // 100000}.{f % 100000:05d} MHz".encode()
    assert lines == [label("RX", rx), label("TX", tx), label("RX", rx)]
    assert len(frames) == 3 and frames[0][640:768] == frames[2][640:768]
    assert frames[1][640:768] != frames[0][640:768]
    out = build / "screens"
    out.mkdir(exist_ok=True)
    for i, frame in enumerate(frames[:3]):
        png(out / f"kiss-{tx}-{i}.png", frame)


if __name__ == "__main__":
    for case in [(43905000, 43405000, 6), (43881250, 43381250, 14),
                 (14464000, 14464000, None), (14512500, 14572500, 6)]:
        check(Path(sys.argv[1]), *case)
