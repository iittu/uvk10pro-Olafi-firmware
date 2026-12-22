"""Exercise the BLE deletion prompt through the linked keypad, LCD and NOR code."""
from pathlib import Path
import struct
import sys

from k10_panel_elf import REGS, layout
from olafi_boot_upload import BootRadio
from olafi_lcd import RESOURCE, OlafiDisplay, png


class Device(BootRadio):
    fail = False

    def erase(self, *args):
        if not self.fail:
            super().erase(*args)

    def program(self, *args):
        if not self.fail:
            super().program(*args)


def check(build):
    elf = build / "f4hwn.k10.elf"
    r = Device(elf)
    r.cpu.mem_map(0x48000000, 0x3000)
    r.cpu.mem_write(0x50000410, b"\xff"*4)
    for name in ("ST7565_BlitFullScreen", "ST7565_BlitStatusLine", "BACKLIGHT_TurnOn",
                 "SYSTICK_DelayUs", "SYSTEM_DelayMs", "BK4819_WriteRegister"):
        if name in r.sym:
            r.hook(name, lambda *_: None)
    r.hook("BK4819_ReadRegister", lambda *_: r.cpu.reg_write(REGS[0], 0))
    pack = (build / "OlafiLCD.bin").read_bytes()
    r.nor[RESOURCE:RESOURCE+len(pack)] = pack
    r.nor[0x16000:0x1a000] = bytes(range(256)) * 64
    r.nor[0xca004] = r.nor[0xca00a] = r.nor[0xca00c] = r.nor[0xca0c3] = 0
    r.nor[0xca17f] = 0x51
    r.call("SETTINGS_InitEEPROM")
    r.call("RADIO_SelectVfos")
    menu, back, idle, lock, tx, vfo, size = layout(build, [
        "KEY_MENU", "KEY_EXIT", "KEY_INVALID", "offsetof(EEPROM_Config_t, KEY_LOCK)",
        "FUNCTION_TRANSMIT", "offsetof(EEPROM_Config_t, VfoInfo)", "sizeof(VFO_Info_t)"])
    ee = r.sym["gEeprom"]
    for i in range(2):
        r.call("RADIO_InitInfo", ee + vfo + size*i, i, 43850000 + 30000*i)
    def put(name, value):
        r.cpu.mem_write(r.sym[name], bytes([value]))
    def pending():
        return int.from_bytes(r.cpu.mem_read(r.sym["gCpsDelete"], 2), "little")
    def key(code, held=False):
        r.call("ProcessKey", code, 1, 0)
        if held:
            r.call("ProcessKey", code, 1, 1)
        r.call("ProcessKey", code, 0, int(held))
    def show():
        r.call("UI_DisplayMain")
        return OlafiDisplay.frame(r)
    token = 0x12345678
    def hello():
        assert r.command(0x02bc, struct.pack("<II", token, 0))
    def request(addr, payload):
        return r.command(0x02c5, struct.pack("<IHHI", addr, len(payload), 1, token) + payload)
    def read(addr, n):
        return r.command(0x02c3, struct.pack("<IHHI", addr, n, 0, token))[12:]
    def ack(addr):
        return struct.pack("<HHI", 0x02c6, 4, addr)

    hello()
    for ch in (0, 1, 12, 13, 14, 1023):
        data = bytearray(64)
        struct.pack_into("<I", data, 0, 43850000 + 1250 * ch)
        data[14] = 3
        data[24:34] = "测试中继台".encode("gb2312")
        assert request(ch * 64, data) == ack(ch * 64)
    attrs = bytearray(read(0x11000, 128))
    attrs[13] = 255
    old = bytes(r.nor)
    def prompt():
        assert not request(0x11000, attrs)
        assert pending() == 14 and r.nor == old
    def unchanged():
        assert not pending() and not r.replies and r.nor == old
    def expire():
        for _ in range(1201):
            r.call("SysTick_Handler")
    def new_attempt():
        unchanged()
        assert not request(0x11000, attrs)
        unchanged()
        hello()
        expire()
    prompt()
    show()
    r.fail = True
    key(menu)
    r.fail = False
    assert r.byte("gCpsResult") == ord("!")
    new_attempt()
    # A previously held key or a release without a fresh press cannot consent.
    prompt()
    put("gKeyReading1", menu)
    show()
    r.call("ProcessKey", menu, 0, 0)
    put("gKeyReading1", idle)
    new_attempt()
    prompt()
    key(menu)  # no confirmation before anything is visible
    new_attempt()
    prompt()
    for english in (0, 1):
        put("gK10English", english)
        frame = show()
        screens = build / "screens"
        screens.mkdir(exist_ok=True)
        png(screens / f"olafi-ble-delete-{english}.png", frame)
        assert all(any(frame[n*128:(n+1)*128]) for n in (1, 3, 5, 7))
    key(back)
    unchanged()
    # Simulate two immediate retries after EXIT (#5).
    for _ in range(2):
        assert not request(0x11000, attrs)
        unchanged()
        assert r.byte("gCpsResult") == ord("X")
    # A new handshake, an intervening read or a different wire representation
    # for the same channel must not bypass the refusal or restart its timer.
    put("k10_ble_handshake", 0)  # simulate a fresh BLE session
    token += 1
    hello()
    assert not request(0x11000, attrs)
    unchanged()
    assert read(13*64,64) != bytes([255])*64
    for _ in range(1000):
        r.call("SysTick_Handler")
    assert not request(13*64, bytes(64))
    unchanged()
    for _ in range(201):
        r.call("SysTick_Handler")
    prompt()
    show()
    key(menu, True)
    new_attempt()
    prompt()
    show()
    put("gCpsDisplay_500ms", 1)
    prompt()
    assert r.byte("gCpsDisplay_500ms") == 1
    for _ in range(51):
        r.call("SysTick_Handler")
    key(menu)
    new_attempt()
    prompt()
    show()
    hello()
    assert not pending() and r.nor == old
    expire()
    for field, value in (("gScreenToDisplay", 1), ("gCurrentFunction", tx),
                         ("gLowBattery", 1), ("gK10ChannelProgramming", 0)):
        prompt()
        show()
        previous = r.byte(field)
        put(field, value)
        key(menu)
        put(field, previous)
        new_attempt()
    prompt()
    show()
    r.cpu.mem_write(ee + lock, b"\1")
    key(menu)
    r.cpu.mem_write(ee + lock, b"\0")
    new_attempt()
    prompt()
    show()
    a = 0xc4000 + 16*13
    r.nor[a] ^= 1
    key(menu)
    r.nor[a] ^= 1
    unchanged()
    expire()
    for conflict in (255, 4):
        page = attrs.copy()
        page[14] = conflict
        assert not request(0x11000, page)
        unchanged()
    assert not request(12*64, bytes(128))
    unchanged()
    assert not request(12*64, data + bytes(64))
    unchanged()
    prompt()
    show()
    assert not request(0x16000, bytes(128))
    assert r.byte("gCpsResult") == ord("S")
    unchanged()
    # The real A20527 conflict is byte 46 of the first protected page.
    scan = bytearray(old[0x16000:0x16080])
    scan[46] ^= 1
    assert not request(0x16000, scan)
    assert r.byte("gCpsResult") == ord("S")
    assert int.from_bytes(r.cpu.mem_read(r.sym["gCpsAddress"],4),"little") == 0x1602e
    unchanged()
    expire()
    # Deleting the currently selected channel must reload it, not leave a
    # dismissed entry available to the next PTT.
    r.cpu.mem_write(ee, struct.pack("<HH",13,1))
    prompt()
    show()
    prompt()
    key(menu)
    assert struct.unpack("<HH", r.cpu.mem_read(ee,4)) == (14,1)
    assert not pending() and r.replies == [ack(0x11000)]
    assert r.byte("gCpsResult") == ord("+")
    expected = bytearray(old)
    for start, width in ((0xc0000,16), (0xc4000,16), (0xc8000,2)):
        a = start + width * 13
        expected[a:a+width] = b"\xff" * width
    assert r.nor == expected
    assert request(0x11000, attrs) == ack(0x11000)
    assert not pending() and r.nor == expected
    assert read(13*64,64) == bytes([255])*64
    # Upper bound, an empty peer, and explicit all-FF or all-zero records.
    for addr, data, number in ((0x113ff,b"\xff",1024),
                               (12*64,bytes(128),13), (14*64,bytes([255])*64,15)):
        assert not request(addr,data) and pending() == number
        show()
        key(menu)
        assert r.replies == [ack(addr)]
        assert read((number-1)*64,64) == b"\xff"*64
    assert r.nor[:0xc0000] == old[:0xc0000]
    print("BLE deletion: explicit confirmation, expiry, cancellation, stale snapshots, page ACK and isolated NOR writes passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
