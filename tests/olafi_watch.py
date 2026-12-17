"""Exercise the production key, NOR, scheduler and receiver paths without RF."""
import struct
import sys
from pathlib import Path

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC
from k10_panel_elf import REGS, layout
from olafi_boot_upload import BootRadio
from olafi_startup import Boot


def watch(build, elf):
    offsets = layout(build, ["offsetof(__typeof__(gEeprom), " + field + ")" for field in
                             ("DUAL_WATCH", "CROSS_BAND_RX_TX", "TX_VFO", "VfoInfo")]
                     + ["sizeof(VFO_Info_t)", "KEY_2"])
    dw, cb, tx, vfo, size, key = offsets
    menu, category = layout(build, ['MENU_TDR', 'CAT_RADIO'])

    def cold(nor):
        r = BootRadio(elf)
        r.nor = nor
        for name in ("SYSTICK_DelayUs", "SYSTEM_DelayMs", "BK4819_WriteRegister", "GUI_DisplayScreen"):
            r.hook(name, lambda *_: None)
        r.hook("BK4819_ReadRegister", lambda reg, *_: r.cpu.reg_write(REGS[0], 180 if reg == 0x67 else 0))
        r.call("SETTINGS_InitEEPROM")
        for i in range(2):
            r.call("RADIO_InitInfo", r.sym["gEeprom"] + vfo + size * i, i, 43850000 + 30000 * i)
        r.call("RADIO_SelectVfos")
        return r

    def mode(r):
        return tuple(r.cpu.mem_read(r.sym["gEeprom"] + off, 1)[0] for off in (dw, cb, tx))

    for selected in (0, 1):
        nor = bytearray(b"\xff" * 0x200000)
        nor[0xca004] = nor[0xca00a] = nor[0xca00c] = 0
        nor[0xca0c3] = selected
        r = cold(nor)
        assert mode(r) == (0, 0, selected), mode(r)
        for desired in (selected + 1, 0):
            r.call("ProcessKey", 15, 1, 0)
            r.call("ProcessKey", 15, 0, 0)
            for pressed, held in [(1, 0), (1, 1), (0, 1)]:
                r.call("ProcessKey", key, pressed, held)
            assert bool(mode(r)[0]) == bool(desired), mode(r)
            r = cold(nor)
            assert mode(r) == (desired, 0, selected), ("long 2 reboot", mode(r))
        for action, expected in [("ACTION_RxMode", (selected + 1, 0)),
                                 ("ACTION_RxMode", (selected + 1, selected + 1)),
                                 ("ACTION_MainOnly", (0, 0)),
                                 ("ACTION_MainOnly", (selected + 1, selected + 1))]:
            r.call(action)
            assert r.byte("gRequestSaveSettings")
            r.call("SETTINGS_SaveSettings")
            assert mode(cold(nor))[:2] == expected
        # A transient scanner/programmer override cannot leak into an unrelated save.
        r.cpu.mem_write(r.sym["gEeprom"] + cb, b"\0")
        r.call("SETTINGS_SaveSettings")
        assert mode(cold(nor)) == (selected + 1, selected + 1, selected)
        for value in range(4):
            r.cpu.mem_write(r.sym["gMenuLevel"], b"\x01")
            r.cpu.mem_write(r.sym["gMenuCategory"], bytes([category]))
            r.call("UI_MENU_BuildView")
            cursor = r.call("UI_MENU_GetViewPos", menu)
            r.cpu.mem_write(r.sym["gMenuCursor"], bytes([cursor]))
            assert r.call("UI_MENU_GetCurrentMenuId") == menu
            r.cpu.mem_write(r.sym["gSubMenuSelection"], struct.pack("<I", value))
            r.call("MENU_AcceptSetting")
            assert r.byte("gRequestSaveSettings")
            r.call("SETTINGS_SaveSettings")
            r = cold(nor)
            expected = (selected + 1 if value & 1 else 0, selected + 1 if value & 2 else 0, selected)
            assert mode(r) == expected, (mode(r), expected)
        print("A/B watch persistence passed", selected)


def attributes(elf):
    start = 0xc8000
    count = 1024 + 7
    end = start + count * 2
    reads = []

    class ChannelRadio(BootRadio):
        def read(self, addr, dest, n, cmd):
            if start <= addr < end and n < 4096:
                reads.append((addr, n))
            super().read(addr, dest, n, cmd)

    r = ChannelRadio(elf)
    words = [(i * 35) & 0xff7f for i in range(count)]
    for pos in (0, 15, 16, 1023, 1024, 1030):
        words[pos] = 0xffff if pos % 2 else words[pos] | 0x80
    r.nor[start:end] = struct.pack(f"<{count}H", *words)
    r.nor[end:end + 4] = b"LIST"
    r.nor[0xca178] = 0x51  # native channels, stock import already complete
    r.call("SETTINGS_InitEEPROM")
    expected = [7 if w == 0xffff else w & ~0x80 for w in words]
    assert r.nor[start:end] == struct.pack(f"<{count}H", *expected)
    assert r.nor[end:end + 4] == b"LIST"
    print("channel initialization reads", len(reads))
    assert len(reads) == 65 and reads[-1] == (end - 14, 14)
    for i in (*range(20), 0, 1023, 1030, 5):
        addr = r.call("MR_GetChannelAttributes", i)
        assert r.cpu.mem_read(addr, 2) == struct.pack("<H", expected[i])
    assert not r.call("MR_GetChannelAttributes", count)
    r.cpu.mem_write(addr, b"\x03\x21")
    r.call("MR_SetChannelAttributes", 5, addr)
    assert r.nor[start + 10:start + 12] == b"\x03\x21"


def burst(build, elf):
    r = BootRadio(elf)
    ee = r.sym["gEeprom"]
    vfo, size, rx = layout(build, ["offsetof(__typeof__(gEeprom), VfoInfo)", "sizeof(VFO_Info_t)",
                                 "offsetof(__typeof__(gEeprom), RX_VFO)"])
    for name in ("SYSTICK_DelayUs", "SYSTEM_DelayMs", "BK4819_WriteRegister", "ST7565_BlitFullScreen"):
        r.hook(name, lambda *_: None)
    samples = []

    def read(reg, *_):
        if reg == 0x67:
            samples.append(reg)
        r.cpu.reg_write(REGS[0], 180 if reg == 0x67 else 0)
    r.hook("BK4819_ReadRegister", read)
    for v in range(2):
        r.call("RADIO_InitInfo", ee + vfo + size * v, v, 43850000 + 30000 * v)
    r.call("RADIO_SelectVfos")
    for v in (0, 1):
        r.cpu.mem_write(r.sym["gK10VfoRssi"], struct.pack("<hh", -200, -200))
        r.cpu.mem_write(ee + rx, bytes([v]))
        r.cpu.mem_write(r.sym["gRxVfo"], struct.pack("<I", ee + vfo + size * v))
        r.cpu.mem_write(r.sym["gCurrentFunction"], b"\x05")
        r.cpu.mem_write(r.sym["gRxIdleMode"], b"\x01")
        samples.clear()
        r.call("APP_StartListening", 4)
        assert struct.unpack("<I", r.cpu.mem_read(r.sym["gLastHeard"], 4))[0] == ((43850000+30000*v)<<1)|v
        r.call("UI_DisplayMain")
        levels = struct.unpack("<hh", r.cpu.mem_read(r.sym["gK10VfoRssi"], 4))
        assert levels[1 - v] == -200 and -100 < levels[v] < -50, levels
        assert samples == [0x67] and not r.byte("gRxIdleMode")
        assert any(r.cpu.mem_read(r.sym["gFrameBuffer"] + 768 + 62, 65))
        assert r.byte("k10_rgb_flags") & 3 == 1
        r.call("FUNCTION_Select", 0)
        assert r.byte("k10_rgb_flags") & 3 == 0
        print("first RX frame", v, levels)


def expiry(build):
    radio = Boot(build)
    radio.nor[0xca157] = 2
    radio.nor[0xca004] = 0
    c, sym = radio.cpu, radio.sym
    flag = sym["gNextTimeslice_500ms"]
    ticks = []

    def advance(cpu, *_):
        if not radio.outcome:
            return
        ticks.append(c.mem_read(sym["gDTMF_RX_live_timeout"], 1)[0])
        if len(ticks) == 14:
            c.emu_stop()
        c.mem_write(flag, b"\x01")
    c.hook_add(UC_HOOK_MEM_READ, advance, begin=flag, end=flag)
    assert radio.home() == "home LCD"
    c.mem_write(sym["gSetting_live_DTMF_decoder"], b"\x01")
    c.mem_write(sym["gDTMF_RX_live"], b"1#\0")
    c.mem_write(sym["gDTMF_RX_live_timeout"], b"\x0c")
    c.mem_write(sym["gUpdateDisplay"], b"\x01")
    # Continue through the real main loop, including the inlined 500 ms tick.
    radio.stop = lambda *_: None
    c.emu_start(c.reg_read(UC_ARM_REG_PC) | 1, 0, count=3_000_000)
    print("DTMF expiry", ticks)
    assert ticks[-13:] == list(range(12, -1, -1)), ticks
    assert not c.mem_read(sym["gDTMF_RX_live"], 1)[0]


if __name__ == "__main__":
    build = Path(sys.argv[1])
    elf = build / "f4hwn.k10.elf"
    expiry(build)
    attributes(elf)
    burst(build, elf)
    watch(build, elf)
