"""Exercise the release key dispatcher, preempted watch and service policy on synthetic NOR."""
import struct
import sys
from pathlib import Path
from k10_panel_elf import layout, REGS
from olafi_boot_upload import BootRadio


def check(build):
    tx, dual, screen, vfo, size, lock, ab, menu, exit_key, category, item, off, full = layout(build, [
        *["offsetof(__typeof__(gEeprom), " + f + ")" for f in ("TX_VFO", "DUAL_WATCH", "ScreenChannel", "VfoInfo")],
        "sizeof(VFO_Info_t)", "offsetof(VFO_Info_t, TX_LOCK)", "KEY_K10_AB", "KEY_MENU", "KEY_EXIT",
        "CAT_SERVICE", "MENU_F_LOCK", "F_LOCK_ALL", "F_LOCK_NONE"])
    regs = {}
    def cold(nor):
        radio = BootRadio(build / "f4hwn.k10.elf")
        radio.nor = nor
        for name in ("SYSTICK_DelayUs", "SYSTEM_DelayMs", "GUI_DisplayScreen", "UI_DisplayMenu", "AUDIO_PlayBeep"):
            radio.hook(name, lambda *_: None)
        radio.hook("BK4819_WriteRegister", lambda reg, value, *_: regs.update({reg: value}))
        radio.hook("BK4819_ReadRegister", lambda reg, *_: radio.cpu.reg_write(REGS[0], regs.get(reg, 0)))
        radio.call("SETTINGS_InitEEPROM")
        radio.call("RADIO_SelectVfos")
        radio.cpu.mem_write(radio.sym["gBatteryDisplayLevel"], b"\x04")
        return radio

    def put(name, value):
        r.cpu.mem_write(r.sym[name], bytes([value]))

    def tap(key):
        for down in (1, 0):
            r.call("ProcessKey", key, down, 0)

    r = cold(bytearray(b"\xff"*0x200000))
    ee = r.sym["gEeprom"]
    pair = (43850000, 43880000)
    r.cpu.mem_write(ee+screen, struct.pack("<HH", 0, 1))
    for i, freq in enumerate(pair):
        addr = ee+vfo+i*size
        r.call("RADIO_InitInfo", addr, i, freq)
        r.call("SETTINGS_SaveChannel", i, i, addr, 2)
    for first in (0, 1):
        r.cpu.mem_write(ee+tx, bytes([first]))
        r.cpu.mem_write(ee+dual, bytes([first+1]))
        r.call("RADIO_SelectVfos")
        r.call("RADIO_SetupRegisters", 1)
        put("gRxVfoIsActive", 0)
        r.call("RADIO_PrepareTX")
        assert r.byte("gCurrentFunction") == 1
        r.call("GENERIC_Key_PTT", 0)
        put("gScheduleDualWatch", 1)
        tap(ab)
        assert not r.byte("gRxVfoIsActive") and not r.byte("gScheduleDualWatch")
        assert r.cpu.mem_read(ee+tx,1)[0] == 1-first
        r.call("RADIO_PrepareTX")
        assert r.byte("gCurrentFunction") == 1 and regs[0x30] & 4
        assert regs[0x39] << 16 | regs[0x38] == pair[1-first]
        r.call("GENERIC_Key_PTT", 0)
        put("gPttOnB", 1)
        r.call("RADIO_PrepareTX")
        assert r.byte("gCurrentFunction") == 1 and regs[0x30] & 4
        assert regs[0x39] << 16 | regs[0x38] == pair[first]
        r.call("GENERIC_Key_PTT", 0)
        put("gPttOnB", 0)
        assert r.cpu.mem_read(ee+tx,1)[0] == 1-first
    print("A/B swap both ways: primary and lower-row PTT passed")
    for choice in (off, full, off):
        put("gF_LOCK", 1)
        put("gScreenToDisplay", 1)
        put("gMenuLevel", 1)
        put("gMenuCategory", category)
        r.call("UI_MENU_BuildView")
        put("gMenuCursor", r.call("UI_MENU_GetViewPos", item))
        assert r.call("UI_MENU_GetCurrentMenuId") == item
        before = r.byte("gSetting_F_LOCK")
        channels = bytes(r.nor[0xc0000:0xc4000])
        for commit in (False, True):
            put("gIsInSubMenu", 1)
            r.cpu.mem_write(r.sym["gSubMenuSelection"], struct.pack("<I", choice))
            tap(menu)
            assert r.byte("gAskForConfirmation") == 1 and r.byte("gSetting_F_LOCK") == before
            tap(menu if commit else exit_key)
            assert r.byte("gSetting_F_LOCK") == (choice if commit else before)
        assert r.nor[0xc0000:0xc4000] == channels
        r = cold(r.nor)
        assert r.byte("gSetting_F_LOCK") == choice
        assert (r.call("TX_freq_check", 15000000) == 0) == (choice == full)
        for i in range(2):
            r.call("RADIO_InitInfo", ee+vfo+i*size, i, pair[i])
            r.cpu.mem_write(ee+vfo+i*size+lock, b"\0")
        r.call("RADIO_SelectVfos")
        r.call("RADIO_PrepareTX")
        assert (r.byte("gCurrentFunction") == 1) == (choice == full)
        if choice == full:
            r.call("GENERIC_Key_PTT", 0)
    print("Service confirm, cancel, cold reload, channel preservation and global veto passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
