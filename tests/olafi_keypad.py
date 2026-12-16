"""Replay short, prefixed and held K10 keys with the production ARM dispatcher."""
import struct
import sys
from pathlib import Path

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC
from k10_panel_elf import layout, REGS
from olafi_boot_upload import BootRadio
from olafi_startup import Boot


def keypad(build):
    vfo, size, lock, menu, category, prefix, back = layout(build, [
        "offsetof(__typeof__(gEeprom), VfoInfo)", "sizeof(VFO_Info_t)",
        "offsetof(__typeof__(gEeprom), KEY_LOCK)", "MENU_OLAFI_KEYS", "CAT_KEYS", "KEY_F", "KEY_EXIT"])
    nor = bytearray(b"\xff" * 0x200000)
    nor[0xca004] = nor[0xca00a] = nor[0xca00c] = nor[0xca0c3] = 0
    actions = []

    def cold(channel=0):
        r = BootRadio(build / "f4hwn.k10.elf")
        r.nor = nor
        for name in ("SYSTICK_DelayUs", "SYSTEM_DelayMs", "BK4819_WriteRegister", "GUI_DisplayScreen"):
            r.hook(name, lambda *_: None)
        r.hook("BK4819_ReadRegister", lambda *_: r.cpu.reg_write(REGS[0], 0))
        r.hook("K10_APRS_Page", lambda *_: actions.append("APRS"))
        r.hook("APP_MenuOpen", lambda *_: actions.append("Apps"))
        r.call("SETTINGS_InitEEPROM")
        for i in range(2):
            r.call("RADIO_InitInfo", r.sym["gEeprom"] + vfo + size*i, channel+i, 43850000 + 30000*i)
        r.call("RADIO_SelectVfos")
        return r

    def key(code, hold=False):
        r.call("ProcessKey", code, 1, 0)
        if hold:
            r.call("ProcessKey", code, 1, 1)
        r.call("ProcessKey", code, 0, int(hold))

    def ticks():
        return int.from_bytes(r.cpu.mem_read(r.sym["gK10DialArmed"], 2), "little")

    def save(mode):
        r.cpu.mem_write(r.sym["gMenuLevel"], b"\x01")
        r.cpu.mem_write(r.sym["gMenuCategory"], bytes([category]))
        r.call("UI_MENU_BuildView")
        r.cpu.mem_write(r.sym["gMenuCursor"], bytes([r.call("UI_MENU_GetViewPos", menu)]))
        assert r.call("UI_MENU_GetCurrentMenuId") == menu
        r.cpu.mem_write(r.sym["gSubMenuSelection"], struct.pack("<I", mode))
        r.call("MENU_AcceptSetting")
        assert r.byte("gRequestSaveSettings")
        r.call("SETTINGS_SaveSettings")

    for channel, digits in [(0, [0, 2]), (1029, [4, 3, 8, 5])]:
        r = cold(channel)
        assert not r.byte("gSetting_function_first")
        for digit in digits:
            key(digit)
        assert r.byte("gInputBoxIndex") == len(digits)
        assert list(r.cpu.mem_read(r.sym["gInputBox"], len(digits))) == digits
    r = cold()
    key(prefix)
    assert ticks() == 300
    r.call("UI_DisplayStatus")
    assert r.cpu.mem_read(r.sym["gFontF"], 9) in r.cpu.mem_read(r.sym["gStatusLine"], 128)
    key(2)
    assert not ticks() and actions == ["APRS"]
    key(2, True)
    assert actions.pop()=="APRS"
    key(prefix)
    key(6, True)
    assert actions == ["APRS", "Apps"]
    for cancel in (prefix, back):
        key(prefix)
        key(cancel)
        assert not ticks()
    key(prefix, True)
    assert r.cpu.mem_read(r.sym["gEeprom"] + lock, 1)[0] and not ticks()
    key(prefix, True)
    assert not r.cpu.mem_read(r.sym["gEeprom"] + lock, 1)[0]
    r = cold()
    save(1)
    r = cold()
    assert r.byte("gSetting_function_first")
    key(6, True)
    assert actions.pop() == "Apps"
    key(2)
    assert actions == ["APRS", "Apps", "APRS"]
    key(prefix)
    key(2)
    key(3)
    assert r.byte("gInputBoxIndex") == 2 and not ticks()
    r = cold()
    save(0)
    assert not cold().byte("gSetting_function_first")
    print("Keypad: MR/VFO digits, Fn icon, one-shot, cancel, held keys and both cold modes passed")


def timeout(build):
    radio = Boot(build)
    c, sym = radio.cpu, radio.sym
    assert radio.home() == "home LCD"
    flag = sym["gNextTimeslice"]
    latch = sym["gK10DialArmed"]
    c.mem_write(latch, struct.pack("<H", 300))
    samples = []

    def advance(cpu, *_):
        samples.append(int.from_bytes(cpu.mem_read(latch, 2), "little"))
        if len(samples) == 301:
            cpu.emu_stop()
        cpu.mem_write(flag, b"\x01")
    c.hook_add(UC_HOOK_MEM_READ, advance, begin=flag, end=flag)
    radio.stop = lambda *_: None
    c.emu_start(c.reg_read(UC_ARM_REG_PC) | 1, 0, count=8_000_000)
    assert samples == list(range(300, -1, -1)), (samples[:6], samples[-6:])
    print("Fn expires after 300 real 10 ms scheduler ticks")


if __name__ == "__main__":
    keypad(Path(sys.argv[1]))
    timeout(Path(sys.argv[1]))
