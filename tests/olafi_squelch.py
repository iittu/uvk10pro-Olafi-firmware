"""Exercise the real K10 squelch programming and event path with a model BK4829."""
from pathlib import Path
import struct
import sys

from k10_panel_elf import REGS, layout
from olafi_boot_upload import BootRadio


def check(build):
    r = BootRadio(build / "f4hwn.k10.elf")
    ee = r.sym["gEeprom"]
    vfo, size, rx, sql, dual = layout(build, [
        "offsetof(__typeof__(gEeprom), VfoInfo)", "sizeof(VFO_Info_t)",
        "offsetof(__typeof__(gEeprom), RX_VFO)", "offsetof(__typeof__(gEeprom), SQUELCH_LEVEL)",
        "offsetof(__typeof__(gEeprom), DUAL_WATCH)"])
    regs, events = {}, []
    status = 0

    def read(reg, *_):
        if reg == 0x0c:
            value = status | int(bool(events))
        elif reg == 2:
            value = events.pop(0) if events else 0
        elif reg == 0x67:
            value = 180
        else:
            value = regs.get(reg, 0)
        r.cpu.reg_write(REGS[0], value)

    def put(name, value):
        r.cpu.mem_write(r.sym[name], bytes([value]))

    def poll(level, *flags):
        nonlocal status
        status = level
        events.extend(flags)
        r.call("CheckRadioInterrupts")

    for name in ("SYSTICK_DelayUs", "SYSTEM_DelayMs", "ST7565_BlitFullScreen"):
        r.hook(name, lambda *_: None)
    r.hook("BK4819_WriteRegister", lambda reg, value, *_: regs.update({reg: value}))
    r.hook("BK4819_ReadRegister", read)
    # Synthetic slopes and distinct band records, no device-specific dump.
    for band in range(7):
        base = 0x20000 + band * 24
        r.nor[base:base+12] = bytes([80+band, 2, 77+band, 2, 51, 254, 54, 254, 40, 255, 44, 255])
    calibration = bytes(r.nor[0x20000:0x21000])
    r.call("RADIO_SelectVfos")

    def tune(v, band, level):
        addr = ee + vfo + v * size
        r.cpu.mem_write(ee + rx, bytes([v]))
        r.cpu.mem_write(ee + sql, bytes([level]))
        r.cpu.mem_write(r.sym["gRxVfo"], struct.pack("<I", addr))
        r.call("RADIO_InitInfo", addr, v, 14550000 if band == 2 else 43880000)
        r.call("RADIO_SetupRegisters", 1)

    tune(1, 5, 4)
    tune(0, 5, 4)
    print("SQL4:", [hex(regs[k]) for k in (0x78, 0x4f, 0x4d, 0x4e)])
    poll(2, 12)
    print("latched open + close, live open:", r.byte("g_SquelchLost"))
    assert r.byte("g_SquelchLost")
    poll(0, 12)
    assert not r.byte("g_SquelchLost")
    for v, band in enumerate((2, 5)):
        for level in range(10):
            tune(v, band, level)
            d = level - 1
            limits = (80+band+2*d, 77+band+2*d, 51-2*d, 54-2*d, 40-d, 44-d) if level else (0,0,127,127,255,255)
            assert regs[0x78] == limits[0]*256 + limits[1]
            assert regs[0x4f] == limits[3]*256 + limits[2]
            assert regs[0x4d] == 0xa000 | limits[4]
            assert regs[0x4e] == 0x6f00 | limits[5]
        for connected in (0, 1):
            put("gChargingWithTypeC", connected)
            put("gSerialConfigCountDown_500ms", 12 * connected)
            r.cpu.mem_write(ee + dual, bytes([connected]))
            for edge in (4, 12, None):
                tune(v, band, 4)
                if edge:
                    poll(2, edge)
                else:
                    poll(2)
                    poll(0)
                    assert not r.byte("g_SquelchLost")
                    for _ in range(3):
                        poll(2)
                assert r.byte("g_SquelchLost")
                poll(2, 8)  # stale close while carrier remains present
                r.call("CheckForIncoming")
                r.call("HandleIncoming")
                r.call("UI_DisplayMain")
                assert r.byte("gCurrentFunction") == 4 and r.byte("gEnableSpeaker")
                assert r.byte("k10_rgb_flags") & 1
                assert any(r.cpu.mem_read(r.sym["gFrameBuffer"] + 384 + 62, 65))
                if edge:
                    poll(0, 8)
                else:
                    for _ in range(3):
                        poll(0)
                r.call("HandleReceive")
                assert not r.byte("g_SquelchLost") and not r.byte("gEnableSpeaker")
                assert not r.byte("k10_rgb_flags") & 1

    tune(0, 2, 4)
    put("gCurrentCodeType", 1)
    poll(2, 12)
    r.call("CheckForIncoming")
    r.call("HandleIncoming")
    assert not r.byte("gEnableSpeaker") and not r.byte("k10_rgb_flags") & 1
    poll(2, 64)
    r.call("HandleIncoming")
    assert r.byte("gEnableSpeaker")
    poll(0, 8)
    r.call("HandleReceive")
    poll(2)
    poll(2)
    status = 0
    tune(1, 5, 4)
    poll(2)
    assert not r.byte("g_SquelchLost")
    poll(0xffff)
    poll(0, 0xffff)
    assert not r.byte("g_SquelchLost")
    poll(1)  # pending IRQ with no event word must return
    for _ in range(3):
        poll(3)
    assert r.byte("g_SquelchLost")
    poll(0, *([8] * 35))
    assert len(events) == 3 and not r.byte("g_SquelchLost")
    poll(0)
    assert not events
    status = 1  # stuck interrupt during a retune
    tune(0, 2, 4)
    poll(0)
    assert not r.byte("g_SquelchLost")
    assert bytes(r.nor[0x20000:0x21000]) == calibration and not r.writes
    print("ARM: SQL 0-9, A/B RX, coalesced/stale/missing edges, carrier release, CTCSS, retune and invalid reads passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
